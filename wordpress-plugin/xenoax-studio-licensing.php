<?php
/**
 * Plugin Name: Xenoax Studio v2.0 Licensing & 30-Day Trial API
 * Description: Powers 6-digit email verification, 30-day cardless trials, login, password resets, version checks, and PayFast/WooCommerce subscription verification for Xenoax Studio Recorder v2.0.
 * Version: 2.0.0
 * Author: Xenoax
 * Author URI: https://xenoax.com
 */

if (!defined('ABSPATH')) {
    exit;
}

class Xenoax_Studio_Licensing_API {
    const NAMESPACE_V1 = 'xenoax/v1';
    const LATEST_VERSION = '2.0';
    const DEFAULT_TRIAL_DAYS = 30;
    const CODE_TTL_SECONDS = 900; // 15 minutes
    const MAX_DEVICES_PER_LICENSE = 2;

    public static function init() {
        add_action('rest_api_init', [__CLASS__, 'register_routes']);
        add_action('show_user_profile', [__CLASS__, 'render_user_license_fields']);
        add_action('edit_user_profile', [__CLASS__, 'render_user_license_fields']);
        add_action('personal_options_update', [__CLASS__, 'save_user_license_fields']);
        add_action('edit_user_profile_update', [__CLASS__, 'save_user_license_fields']);
        add_action('woocommerce_order_status_completed', [__CLASS__, 'activate_paid_from_wc_order']);
        add_action('woocommerce_subscription_status_updated', [__CLASS__, 'sync_wc_subscription_status'], 10, 3);
    }

    public static function register_routes() {
        register_rest_route(self::NAMESPACE_V1, '/version', [
            'methods'             => 'GET',
            'callback'            => [__CLASS__, 'handle_version_check'],
            'permission_callback' => '__return_true',
        ]);

        register_rest_route(self::NAMESPACE_V1, '/auth/request-code', [
            'methods'             => 'POST',
            'callback'            => [__CLASS__, 'handle_request_code'],
            'permission_callback' => '__return_true',
        ]);

        register_rest_route(self::NAMESPACE_V1, '/auth/verify-code', [
            'methods'             => 'POST',
            'callback'            => [__CLASS__, 'handle_verify_code'],
            'permission_callback' => '__return_true',
        ]);

        register_rest_route(self::NAMESPACE_V1, '/auth/login', [
            'methods'             => 'POST',
            'callback'            => [__CLASS__, 'handle_login'],
            'permission_callback' => '__return_true',
        ]);

        register_rest_route(self::NAMESPACE_V1, '/auth/forgot-password', [
            'methods'             => 'POST',
            'callback'            => [__CLASS__, 'handle_forgot_password'],
            'permission_callback' => '__return_true',
        ]);

        register_rest_route(self::NAMESPACE_V1, '/verify-subscription', [
            'methods'             => 'POST',
            'callback'            => [__CLASS__, 'handle_verify_subscription'],
            'permission_callback' => '__return_true',
        ]);
    }

    /**
     * GET /wp-json/xenoax/v1/version
     */
    public static function handle_version_check() {
        return new WP_REST_Response([
            'ok'             => true,
            'latest_version' => self::LATEST_VERSION,
            'download_url'   => home_url('/my-account/downloads/'),
            'notes'          => 'Xenoax Studio v2.0 WebView2 Edition with 30-day free trial, Phone QR remote, and AI captions.',
        ], 200);
    }

    /**
     * POST /wp-json/xenoax/v1/auth/request-code
     */
    public static function handle_request_code(WP_REST_Request $req) {
        $params   = $req->get_json_params() ?: [];
        $email    = sanitize_email(strtolower(trim($params['email'] ?? '')));
        $password = (string) ($params['password'] ?? '');
        $hwid     = sanitize_text_field(trim($params['hardware_id'] ?? ''));

        if (!is_email($email)) {
            return new WP_REST_Response(['ok' => false, 'message' => 'Please enter a valid email address.'], 400);
        }
        if (strlen($password) < 6) {
            return new WP_REST_Response(['ok' => false, 'message' => 'Password must be at least 6 characters.'], 400);
        }

        // Rate limit: max 1 code request per 45 seconds per email
        $rate_key = 'xenoax_rl_' . md5($email);
        if (get_transient($rate_key)) {
            return new WP_REST_Response(['ok' => false, 'message' => 'Please wait 45 seconds before requesting another code.'], 429);
        }

        $existing_user = get_user_by('email', $email);
        if ($existing_user) {
            $verified = get_user_meta($existing_user->ID, '_xenoax_email_verified', true);
            if ($verified) {
                return new WP_REST_Response([
                    'ok'      => false,
                    'message' => 'Account already exists. Switch to the "Sign In" tab to log in.',
                ], 409);
            }
        }

        $code = str_pad((string) wp_rand(100000, 999999), 6, '0', STR_PAD_LEFT);
        $pending_key = 'xenoax_otp_' . md5($email);

        set_transient($pending_key, [
            'email'         => $email,
            'password_hash' => wp_hash_password($password),
            'raw_password'  => $password,
            'hwid'          => $hwid,
            'code_hash'     => wp_hash_password($code),
            'attempts'      => 0,
        ], self::CODE_TTL_SECONDS);

        set_transient($rate_key, 1, 45);

        $subject = 'Your Xenoax Studio Verification Code: ' . $code;
        $body    = "Welcome to Xenoax Studio!\n\n"
                 . "Your 6-digit verification code is:\n\n"
                 . "    {$code}\n\n"
                 . "Enter this code in the Xenoax Studio desktop app within 15 minutes to activate your 30-day free trial.\n\n"
                 . "— Team Xenoax (https://xenoax.com)";

        $sent = wp_mail($email, $subject, $body);
        if (!$sent) {
            return new WP_REST_Response([
                'ok'      => false,
                'message' => 'WordPress could not send the verification email. Check SMTP settings on xenoax.com.',
            ], 500);
        }

        return new WP_REST_Response([
            'ok'      => true,
            'message' => 'Verification code sent to your email.',
        ], 200);
    }

    /**
     * POST /wp-json/xenoax/v1/auth/verify-code
     */
    public static function handle_verify_code(WP_REST_Request $req) {
        $params = $req->get_json_params() ?: [];
        $email  = sanitize_email(strtolower(trim($params['email'] ?? '')));
        $code   = preg_replace('/\D/', '', (string) ($params['code'] ?? ''));
        $hwid   = sanitize_text_field(trim($params['hardware_id'] ?? ''));

        $pending_key = 'xenoax_otp_' . md5($email);
        $pending     = get_transient($pending_key);

        if (!$pending || empty($code)) {
            return new WP_REST_Response([
                'ok'      => false,
                'valid'   => false,
                'message' => 'Verification code expired or not found. Please request a new code.',
            ], 400);
        }

        if ((int) $pending['attempts'] >= 5) {
            delete_transient($pending_key);
            return new WP_REST_Response([
                'ok'      => false,
                'valid'   => false,
                'message' => 'Too many incorrect attempts. Please request a new code.',
            ], 429);
        }

        if (!wp_check_password($code, $pending['code_hash'])) {
            $pending['attempts'] = (int) $pending['attempts'] + 1;
            set_transient($pending_key, $pending, self::CODE_TTL_SECONDS);
            return new WP_REST_Response([
                'ok'      => false,
                'valid'   => false,
                'message' => 'Incorrect 6-digit verification code.',
            ], 400);
        }

        delete_transient($pending_key);

        // Create or retrieve WP User (email = username)
        $user = get_user_by('email', $email);
        if (!$user) {
            $username = sanitize_user($email, true);
            if (username_exists($username)) {
                $username = $username . '_' . wp_rand(100, 999);
            }
            $user_id = wp_create_user($username, $pending['raw_password'], $email);
            if (is_wp_error($user_id)) {
                return new WP_REST_Response([
                    'ok'      => false,
                    'message' => $user_id->get_error_message(),
                ], 500);
            }
            $user = get_user_by('id', $user_id);
        } else {
            wp_set_password($pending['raw_password'], $user->ID);
        }

        update_user_meta($user->ID, '_xenoax_email_verified', 1);
        self::bind_device_hwid($user->ID, $hwid ?: ($pending['hwid'] ?? ''));

        // Prevent resetting trial by re-verifying or reusing the same PC HWID
        $now = time();
        $hwid_map = get_option('xenoax_hwid_trial_ledger', []);
        $clean_hw = $hwid ?: ($pending['hwid'] ?? '');

        $existing_trial_exp = (int) get_user_meta($user->ID, '_xenoax_trial_expires', true);
        if ($existing_trial_exp <= 0) {
            if ($clean_hw && isset($hwid_map[$clean_hw])) {
                $existing_trial_exp = (int) $hwid_map[$clean_hw];
            } else {
                $existing_trial_exp = $now + (self::DEFAULT_TRIAL_DAYS * DAY_IN_SECONDS);
                if ($clean_hw) {
                    $hwid_map[$clean_hw] = $existing_trial_exp;
                    update_option('xenoax_hwid_trial_ledger', $hwid_map, false);
                }
            }
            update_user_meta($user->ID, '_xenoax_trial_expires', $existing_trial_exp);
        }

        $lic_key = self::ensure_license_key($user->ID);
        $status  = self::compute_entitlement($user->ID);

        return new WP_REST_Response([
            'ok'                => $status['active'],
            'valid'             => $status['active'],
            'mode'              => $status['mode'],
            'status'            => $status['active'] ? 'active' : 'expired',
            'key'               => $lic_key,
            'expires_timestamp' => $status['expires_timestamp'],
            'message'           => $status['message'],
        ], 200);
    }

    /**
     * POST /wp-json/xenoax/v1/auth/login
     */
    public static function handle_login(WP_REST_Request $req) {
        $params   = $req->get_json_params() ?: [];
        $email    = sanitize_email(strtolower(trim($params['email'] ?? '')));
        $password = (string) ($params['password'] ?? '');
        $hwid     = sanitize_text_field(trim($params['hardware_id'] ?? ''));

        $user = get_user_by('email', $email);
        if (!$user || !wp_check_password($password, $user->data->user_pass, $user->ID)) {
            return new WP_REST_Response([
                'ok'      => false,
                'valid'   => false,
                'message' => 'Incorrect email or password.',
            ], 401);
        }

        if (!self::bind_device_hwid($user->ID, $hwid)) {
            return new WP_REST_Response([
                'ok'      => false,
                'valid'   => false,
                'message' => 'Device limit reached (max 2 PCs). Contact support on xenoax.com to reset devices.',
            ], 403);
        }

        $lic_key = self::ensure_license_key($user->ID);
        $status  = self::compute_entitlement($user->ID);

        if (!$status['active']) {
            return new WP_REST_Response([
                'ok'      => false,
                'valid'   => false,
                'mode'    => $status['mode'],
                'message' => $status['message'],
            ], 402);
        }

        return new WP_REST_Response([
            'ok'                => true,
            'valid'             => true,
            'mode'              => $status['mode'],
            'status'            => 'active',
            'key'               => $lic_key,
            'expires_timestamp' => $status['expires_timestamp'],
            'message'           => $status['message'],
        ], 200);
    }

    /**
     * POST /wp-json/xenoax/v1/auth/forgot-password
     */
    public static function handle_forgot_password(WP_REST_Request $req) {
        $params = $req->get_json_params() ?: [];
        $email  = sanitize_email(strtolower(trim($params['email'] ?? '')));

        if (!is_email($email)) {
            return new WP_REST_Response(['ok' => false, 'message' => 'Enter a valid email address.'], 400);
        }

        $user = get_user_by('email', $email);
        if ($user) {
            retrieve_password($user->user_login);
        }

        // Always return generic success to avoid email enumeration
        return new WP_REST_Response([
            'ok'      => true,
            'message' => 'If an account exists for that email, a password reset link has been sent.',
        ], 200);
    }

    /**
     * POST /wp-json/xenoax/v1/verify-subscription
     */
    public static function handle_verify_subscription(WP_REST_Request $req) {
        $params = $req->get_json_params() ?: [];
        $email  = sanitize_email(strtolower(trim($params['email'] ?? '')));
        $key    = sanitize_text_field(trim($params['license_key'] ?? ''));
        $hwid   = sanitize_text_field(trim($params['hardware_id'] ?? ''));

        $user = get_user_by('email', $email);
        if (!$user) {
            return new WP_REST_Response(['valid' => false, 'status' => 'not_found', 'message' => 'Account not found.'], 404);
        }

        $saved_key = self::ensure_license_key($user->ID);
        if ($key && !hash_equals($saved_key, $key)) {
            return new WP_REST_Response(['valid' => false, 'status' => 'invalid_key', 'message' => 'Invalid license key.'], 403);
        }

        if (!self::bind_device_hwid($user->ID, $hwid)) {
            return new WP_REST_Response(['valid' => false, 'status' => 'device_limit', 'message' => 'Device limit exceeded.'], 403);
        }

        $status = self::compute_entitlement($user->ID);
        return new WP_REST_Response([
            'valid'             => $status['active'],
            'status'            => $status['active'] ? 'active' : 'expired',
            'mode'              => $status['mode'],
            'expires_timestamp' => $status['expires_timestamp'],
            'message'           => $status['message'],
        ], 200);
    }

    // ------------------------------------------------------------------
    // ENTITLEMENT, WOOCOMMERCE / PAYFAST SYNC & HWID HELPERS
    // ------------------------------------------------------------------
    private static function ensure_license_key($user_id) {
        $key = get_user_meta($user_id, '_xenoax_license_key', true);
        if (!$key) {
            $key = 'XNX-' . strtoupper(wp_generate_password(4, false)) . '-'
                 . strtoupper(wp_generate_password(4, false)) . '-'
                 . strtoupper(wp_generate_password(4, false));
            update_user_meta($user_id, '_xenoax_license_key', $key);
        }
        return $key;
    }

    private static function bind_device_hwid($user_id, $hwid) {
        if (!$hwid) {
            return true;
        }
        $devices = get_user_meta($user_id, '_xenoax_hwids', true);
        if (!is_array($devices)) {
            $devices = [];
        }
        if (in_array($hwid, $devices, true)) {
            return true;
        }
        if (count($devices) >= self::MAX_DEVICES_PER_LICENSE) {
            return false;
        }
        $devices[] = $hwid;
        update_user_meta($user_id, '_xenoax_hwids', $devices);
        return true;
    }

    private static function compute_entitlement($user_id) {
        $now = time();

        // 1. Check WooCommerce Subscriptions if active on xenoax.com
        if (function_exists('wcs_get_users_subscriptions')) {
            $subs = wcs_get_users_subscriptions($user_id);
            foreach ($subs as $sub) {
                if ($sub->has_status(['active', 'pending-cancel'])) {
                    $next_payment = $sub->get_time('next_payment');
                    $end_time     = $sub->get_time('end');
                    $exp = max($next_payment, $end_time, $now + (32 * DAY_IN_SECONDS));
                    update_user_meta($user_id, '_xenoax_paid_expires', $exp);
                    return [
                        'active'            => true,
                        'mode'              => 'paid',
                        'expires_timestamp' => (int) $exp,
                        'message'           => 'Xenoax Pro Active',
                    ];
                }
            }
        }

        // 2. Check direct Paid Expiry meta (set via WooCommerce PayFast order or Admin panel)
        $paid_exp = (int) get_user_meta($user_id, '_xenoax_paid_expires', true);
        if ($paid_exp > $now) {
            return [
                'active'            => true,
                'mode'              => 'paid',
                'expires_timestamp' => $paid_exp,
                'message'           => 'Xenoax Pro Active',
            ];
        }

        // 3. Check 30-Day Cardless Free Trial
        $trial_exp = (int) get_user_meta($user_id, '_xenoax_trial_expires', true);
        if ($trial_exp > $now) {
            $days_left = max(1, (int) ceil(($trial_exp - $now) / DAY_IN_SECONDS));
            return [
                'active'            => true,
                'mode'              => 'trial',
                'expires_timestamp' => $trial_exp,
                'message'           => "Free Trial Active ({$days_left} days left)",
            ];
        }

        return [
            'active'            => false,
            'mode'              => $paid_exp > 0 ? 'paid' : 'trial',
            'expires_timestamp' => max($paid_exp, $trial_exp),
            'message'           => 'Your 30-day free trial has ended. Upgrade on xenoax.com ($5/mo or $40/yr) to continue.',
        ];
    }

    /**
     * Automatically grants 32 days (monthly) or 366 days (yearly) when a WooCommerce/PayFast order completes.
     */
    public static function activate_paid_from_wc_order($order_id) {
        if (!function_exists('wc_get_order')) {
            return;
        }
        $order = wc_get_order($order_id);
        if (!$order) {
            return;
        }
        $user_id = $order->get_user_id();
        if (!$user_id) {
            $user = get_user_by('email', $order->get_billing_email());
            if ($user) {
                $user_id = $user->ID;
            }
        }
        if (!$user_id) {
            return;
        }

        foreach ($order->get_items() as $item) {
            $name  = strtolower($item->get_name());
            $total = (float) $order->get_total();
            if (strpos($name, 'xenoax') !== false || strpos($name, 'studio') !== false) {
                $is_yearly = (strpos($name, 'year') !== false || strpos($name, 'annual') !== false || $total >= 35);
                $days      = $is_yearly ? 366 : 32;
                $base      = max(time(), (int) get_user_meta($user_id, '_xenoax_paid_expires', true));
                update_user_meta($user_id, '_xenoax_paid_expires', $base + ($days * DAY_IN_SECONDS));
                self::ensure_license_key($user_id);
            }
        }
    }

    public static function sync_wc_subscription_status($subscription, $new_status, $old_status) {
        $user_id = $subscription->get_user_id();
        if (!$user_id) {
            return;
        }
        if (in_array($new_status, ['cancelled', 'expired', 'on-hold'], true)) {
            $end = $subscription->get_time('end') ?: time();
            update_user_meta($user_id, '_xenoax_paid_expires', $end);
        }
    }

    // ------------------------------------------------------------------
    // WP-ADMIN USER PROFILE CONTROLS
    // ------------------------------------------------------------------
    public static function render_user_license_fields($user) {
        if (!current_user_can('edit_users')) {
            return;
        }
        $key       = self::ensure_license_key($user->ID);
        $trial_exp = (int) get_user_meta($user->ID, '_xenoax_trial_expires', true);
        $paid_exp  = (int) get_user_meta($user->ID, '_xenoax_paid_expires', true);
        $hwids     = get_user_meta($user->ID, '_xenoax_hwids', true);
        $hwid_str  = is_array($hwids) ? implode(', ', $hwids) : '';
        ?>
        <h2>Xenoax Studio v2.0 License</h2>
        <table class="form-table">
            <tr>
                <th><label>License Key</label></th>
                <td><code><?php echo esc_html($key); ?></code></td>
            </tr>
            <tr>
                <th><label for="xenoax_trial_days_add">Extend Trial (Days from now)</label></th>
                <td>
                    <input type="number" name="xenoax_trial_days_add" id="xenoax_trial_days_add" value="" class="small-text" placeholder="e.g. 30" />
                    <p class="description">Current Trial Expiry: <?php echo $trial_exp ? esc_html(gmdate('Y-m-d H:i', $trial_exp)) . ' UTC' : 'None'; ?></p>
                </td>
            </tr>
            <tr>
                <th><label for="xenoax_paid_days_add">Grant Pro Plan (Days from now)</label></th>
                <td>
                    <input type="number" name="xenoax_paid_days_add" id="xenoax_paid_days_add" value="" class="small-text" placeholder="e.g. 365" />
                    <p class="description">Current Pro Expiry: <?php echo $paid_exp ? esc_html(gmdate('Y-m-d H:i', $paid_exp)) . ' UTC' : 'None'; ?></p>
                </td>
            </tr>
            <tr>
                <th><label for="xenoax_reset_hwids">Bound PC Hardware IDs</label></th>
                <td>
                    <input type="checkbox" name="xenoax_reset_hwids" id="xenoax_reset_hwids" value="1" /> Reset bound PCs
                    <p class="description">Active HWIDs: <?php echo esc_html($hwid_str ?: 'None'); ?></p>
                </td>
            </tr>
        </table>
        <?php
    }

    public static function save_user_license_fields($user_id) {
        if (!current_user_can('edit_users')) {
            return;
        }
        if (!empty($_POST['xenoax_trial_days_add'])) {
            $days = (int) $_POST['xenoax_trial_days_add'];
            update_user_meta($user_id, '_xenoax_trial_expires', time() + ($days * DAY_IN_SECONDS));
        }
        if (!empty($_POST['xenoax_paid_days_add'])) {
            $days = (int) $_POST['xenoax_paid_days_add'];
            update_user_meta($user_id, '_xenoax_paid_expires', time() + ($days * DAY_IN_SECONDS));
        }
        if (!empty($_POST['xenoax_reset_hwids'])) {
            delete_user_meta($user_id, '_xenoax_hwids');
        }
    }
}

Xenoax_Studio_Licensing_API::init();