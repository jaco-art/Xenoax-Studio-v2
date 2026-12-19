"""Build PayFast (.exe/.zip) and Microsoft Store (.msix) releases for Xenoax Studio v2.0."""
import glob
import os
import shutil
import subprocess
import sys
import zipfile
from PIL import Image, ImageDraw

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
ROOT_DIR = os.path.abspath(os.path.join(SCRIPT_DIR, ".."))
SRC_DIR = os.path.join(ROOT_DIR, "src")
ASSETS_DIR = os.path.join(ROOT_DIR, "assets")
DIST_DIR = os.path.join(ROOT_DIR, "dist")
FLAGS_FILE = os.path.join(SRC_DIR, "xenoax", "_build_flags.py")

if SRC_DIR not in sys.path:
    sys.path.insert(0, SRC_DIR)

from xenoax.version import (  # noqa: E402
    APP_VERSION,
    APP_VERSION_MSIX,
    PARTNER_DISPLAY_NAME,
    PARTNER_IDENTITY_NAME,
    PARTNER_PUBLISHER_CN,
)


def write_store_build_flag(is_store_build: bool) -> None:
    """Writes src/xenoax/_build_flags.py without mutating licensing code."""
    os.makedirs(os.path.dirname(FLAGS_FILE), exist_ok=True)
    content = (
        '"""Auto-managed build target flags. Toggled cleanly by scripts/build_releases.py."""\n'
        f"STORE_BUILD = {bool(is_store_build)}\n"
    )
    with open(FLAGS_FILE, "w", encoding="utf-8") as f:
        f.write(content)


def find_asset(filename: str) -> str | None:
    for candidate in (
        os.path.join(ASSETS_DIR, filename),
        os.path.join(ROOT_DIR, filename),
    ):
        if os.path.exists(candidate):
            return candidate
    return None


def create_msix_visual_assets(target_assets_dir: str) -> None:
    """Generates the PNG icon sizes required by Microsoft Store AppxManifest.xml."""
    os.makedirs(target_assets_dir, exist_ok=True)
    logo_src = find_asset("xenoax_logo.png")

    if logo_src:
        base_img = Image.open(logo_src).convert("RGBA")
    else:
        base_img = Image.new("RGBA", (256, 256), (5, 6, 8, 255))
        draw = ImageDraw.Draw(base_img)
        draw.rectangle([8, 8, 247, 247], outline=(37, 99, 235, 255), width=10)
        draw.line([55, 55, 200, 200], fill=(255, 255, 255, 255), width=18)
        draw.line([200, 55, 55, 200], fill=(255, 255, 255, 255), width=18)

    sizes = {
        "StoreLogo.png": (50, 50),
        "Square44x44Logo.png": (44, 44),
        "Square150x150Logo.png": (150, 150),
    }
    for filename, dim in sizes.items():
        base_img.resize(dim, Image.LANCZOS).save(os.path.join(target_assets_dir, filename), "PNG")


def write_appx_manifest(store_folder: str) -> None:
    manifest_xml = f"""<?xml version="1.0" encoding="utf-8"?>
<Package
  xmlns="http://schemas.microsoft.com/appx/manifest/foundation/windows10"
  xmlns:uap="http://schemas.microsoft.com/appx/manifest/uap/windows10"
  xmlns:rescap="http://schemas.microsoft.com/appx/manifest/foundation/windows10/restrictedcapabilities"
  IgnorableNamespaces="uap rescap">

  <Identity
    Name="{PARTNER_IDENTITY_NAME}"
    Publisher="{PARTNER_PUBLISHER_CN}"
    Version="{APP_VERSION_MSIX}"
    ProcessorArchitecture="x64" />

  <Properties>
    <DisplayName>Xenoax Studio Recorder</DisplayName>
    <PublisherDisplayName>{PARTNER_DISPLAY_NAME}</PublisherDisplayName>
    <Logo>Assets\\StoreLogo.png</Logo>
  </Properties>

  <Dependencies>
    <TargetDeviceFamily Name="Windows.Desktop" MinVersion="10.0.17763.0" MaxVersionTested="10.0.22631.0" />
  </Dependencies>

  <Resources>
    <Resource Language="en-us" />
  </Resources>

  <Applications>
    <Application Id="XenoaxStudioRecorder" Executable="XenoaxStudioRecorder.exe" EntryPoint="Windows.FullTrustApplication">
      <uap:VisualElements
        DisplayName="Xenoax Studio Recorder"
        Description="Studio screen and camera recorder with 30-day trial, AI voice-over, karaoke captions, and QR mobile deck."
        BackgroundColor="#050608"
        Square150x150Logo="Assets\\Square150x150Logo.png"
        Square44x44Logo="Assets\\Square44x44Logo.png">
      </uap:VisualElements>
    </Application>
  </Applications>

  <Capabilities>
    <rescap:Capability Name="runFullTrust" />
    <DeviceCapability Name="webcam" />
    <DeviceCapability Name="microphone" />
  </Capabilities>
</Package>
"""
    with open(os.path.join(store_folder, "AppxManifest.xml"), "w", encoding="utf-8") as f:
        f.write(manifest_xml.strip())


def find_makeappx_exe() -> str | None:
    patterns = [
        r"C:\Program Files (x86)\Windows Kits\10\bin\*\x64\makeappx.exe",
        r"C:\Program Files\Windows Kits\10\bin\*\x64\makeappx.exe",
    ]
    for pat in patterns:
        matches = sorted(glob.glob(pat), reverse=True)
        if matches:
            return matches[0]
    return shutil.which("makeappx.exe")


def run_pyinstaller(extra_args: list[str]) -> None:
    cmd = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--clean",
        "--noconsole",
        f"--paths={SRC_DIR}",
        "--collect-all=customtkinter",
        "--collect-binaries=imageio_ffmpeg",
        "--copy-metadata=imageio_ffmpeg",
    ]
    icon_path = find_asset("xenoax_icon.ico")
    logo_path = find_asset("xenoax_logo.png")
    if icon_path:
        cmd += [f"--icon={icon_path}", f"--add-data={icon_path};assets"]
    if logo_path:
        cmd += [f"--add-data={logo_path};assets"]
    cmd += extra_args + [os.path.join(ROOT_DIR, "main.py")]
    subprocess.run(cmd, cwd=ROOT_DIR, check=True)


def main() -> None:
    os.makedirs(DIST_DIR, exist_ok=True)
    exe_name = f"Xenoax_Studio_Recorder_v{APP_VERSION}"
    exe_file = os.path.join(DIST_DIR, f"{exe_name}.exe")
    zip_file = os.path.join(DIST_DIR, f"{exe_name}_PayFast.zip")
    store_dir = os.path.join(DIST_DIR, "XenoaxStudioRecorder")
    store_exe = os.path.join(store_dir, "XenoaxStudioRecorder.exe")
    msix_out = os.path.join(DIST_DIR, f"XenoaxStudioRecorder_v{APP_VERSION}.msix")

    print("\n=================================================================")
    print(f"STAGE 1/2: BUILDING PAYFAST EDITION (v{APP_VERSION} .EXE + .ZIP)...")
    print("=================================================================")
    try:
        write_store_build_flag(False)
        run_pyinstaller(["--onefile", f"--name={exe_name}"])

        if not os.path.exists(exe_file):
            raise FileNotFoundError(f"Expected PayFast EXE not found: {exe_file}")

        with zipfile.ZipFile(zip_file, "w", zipfile.ZIP_DEFLATED) as zf:
            zf.write(exe_file, arcname=f"{exe_name}.exe")
        print(f"[OK] PayFast ZIP ready: {zip_file}")

        print("\n=================================================================")
        print(f"STAGE 2/2: BUILDING MICROSOFT STORE EDITION (v{APP_VERSION} .MSIX)...")
        print("=================================================================")
        if os.path.exists(store_dir):
            shutil.rmtree(store_dir, ignore_errors=False)

        write_store_build_flag(True)
        run_pyinstaller(["--onedir", "--name=XenoaxStudioRecorder"])

        if not os.path.exists(store_exe):
            raise FileNotFoundError(f"Expected Store EXE not found: {store_exe}")

        create_msix_visual_assets(os.path.join(store_dir, "Assets"))
        write_appx_manifest(store_dir)
        print(f"[OK] Store manifest & assets ready: {store_dir}")

        makeappx = find_makeappx_exe()
        if makeappx:
            if os.path.exists(msix_out):
                os.remove(msix_out)
            subprocess.run([makeappx, "pack", "/d", store_dir, "/p", msix_out, "/o"], check=True)
            print(f"[OK] MSIX package built: {msix_out}")
        else:
            print("[!] makeappx.exe not found; install Windows 10/11 SDK to pack:", store_dir)
    finally:
        write_store_build_flag(False)


if __name__ == "__main__":
    main()