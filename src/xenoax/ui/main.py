"""Official Launch Entry Point for Xenoax Studio Recorder v2.0 (WebView2 Edition)."""
import ctypes
import os
import sys

ROOT_DIR = os.path.dirname(os.path.abspath(__file__))
SRC_DIR = os.path.join(ROOT_DIR, "src")
if SRC_DIR not in sys.path:
    sys.path.insert(0, SRC_DIR)


def enable_high_dpi() -> None:
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass


def main() -> None:
    enable_high_dpi()
    from xenoax.licensing import require_license_or_exit
    require_license_or_exit()

    from xenoax.ui.webview_studio import XenoaxWebViewStudio
    XenoaxWebViewStudio().launch()


if __name__ == "__main__":
    main()