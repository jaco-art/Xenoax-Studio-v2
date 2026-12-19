"""Run locally to generate your exact 64-character salted SHA-256 admin email digest."""
import os
import sys

ROOT_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(ROOT_DIR, "src"))

from xenoax.licensing.admin_oauth import hash_admin_email  # noqa: E402


def main():
    print("\n=== Xenoax Creator Admin SHA-256 Generator ===")
    email = input("Type your Google Admin Email and press Enter: ").strip()
    if not email or "@" not in email:
        print("[!] Invalid email entered.")
        return
    digest = hash_admin_email(email)
    print(f"\n[✓] Exact 64-char SHA-256 Hash (length={len(digest)}):")
    print(f'ADMIN_EMAIL_SHA256 = "{digest}"\n')
    print("Copy and paste that line into src/xenoax/licensing/admin_oauth.py (line 24)!")


if __name__ == "__main__":
    main()