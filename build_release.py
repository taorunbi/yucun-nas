"""Package only reviewed project files. --check runs tests on an extracted copy."""
import argparse
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import zipfile

VERSION = "1.0.1"
ROOT = Path(__file__).resolve().parent
FILES = """
DEMO.md QUICKSTART.txt demo.py build_windows.py
recovery.py static/recovery.js static/recovery.css test_recovery.py test_browser_recovery.py recovery-preview.png
REFERENCE_REVIEW.md accounts.py operations.py delivery.py static/operations.css static/operations.js
static/mobile.webmanifest test_operations.py test_browser_ops.py ops-preview.png account-mobile.png
AGENTS.md HANDOFF.md README.md DEPLOYMENT.md requirements.txt start.ps1 .gitignore
app.py applications.py backup.py build_release.py gateway.py storage.py protection.py gallery.py
assistant.py static/assistant.js static/assistant.css test_assistant.py test_browser_assistant.py
transfers.py static/transfers.js static/transfers.css test_transfers.py test_browser_transfers.py
transfers-preview.png transfers-mobile.png
organize.py static/organize.js static/organize.css test_organize.py test_browser_organize.py
organize-preview.png versions-preview.png organize-mobile.png
test_app.py test_applications.py test_gallery.py test_protection.py test_storage.py
test_browser.py test_browser_apps.py test_browser_gallery.py
nas.service smb.conf.example templates/index.html
static/apps.js static/apps.css static/device.svg static/main.js static/protection.js static/style.css
static/gallery.js static/gallery.css static/samples.js
preview.png protection-preview.png monitor-preview.png apps-preview.png containers-preview.png
gallery-preview.png gallery-mobile.png
assistant-preview.png assistant-compare.png assistant-mobile.png
""".split()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="Run unit and browser tests before publishing the ZIP")
    args = parser.parse_args()
    destination = ROOT / f"yucun-nas-{VERSION}.zip"
    with tempfile.TemporaryDirectory(dir=ROOT) as tmp:
        candidate = Path(tmp) / "source.zip"
        with zipfile.ZipFile(candidate, "w", zipfile.ZIP_DEFLATED) as archive:
            for name in FILES:
                path = ROOT / name
                if not path.is_file() or path.resolve() != path:
                    raise ValueError(name)
                archive.write(path, name)
        extracted = Path(tmp) / "check"
        with zipfile.ZipFile(candidate) as archive:
            if archive.testzip() is not None or archive.namelist() != FILES:
                raise ValueError("ZIP verification failed")
            archive.extractall(extracted)
        if args.check:
            env = dict(os.environ, NAS_PROFILE="demo", PYTHONUTF8="1")
            for command in (["-W", "always::ResourceWarning", "-m", "unittest", "-v"],
                            ["test_browser.py"], ["test_browser_apps.py"], ["test_browser_gallery.py"],
                            ["test_browser_assistant.py"], ["test_browser_transfers.py"],
                            ["test_browser_organize.py"], ["test_browser_ops.py"], ["test_browser_recovery.py"]):
                subprocess.run([sys.executable, *command], cwd=extracted, env=env, check=True)
        for name in FILES:
            if (ROOT / name).read_bytes() != (extracted / name).read_bytes():
                raise ValueError("File changed during packaging: " + name)
        candidate.replace(destination)
        print(f"{destination.name} / {len(FILES)} files / {destination.stat().st_size} bytes")


if __name__ == "__main__":
    main()

