"""Package only reviewed project files. --check runs tests on an extracted copy."""
import argparse
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import zipfile

VERSION = "1.0.1"
ROOT = Path(__file__).resolve().parents[1]
FILES = """
.github/workflows/ci.yml
.gitignore
README.md
app.py
demo.py
deploy/nas.service
deploy/smb.conf.example
docs/DEMO.md
docs/DEPLOYMENT.md
docs/QUICKSTART.txt
docs/screenshots/account-mobile.png
docs/screenshots/apps-preview.png
docs/screenshots/assistant-compare.png
docs/screenshots/assistant-mobile.png
docs/screenshots/assistant-preview.png
docs/screenshots/containers-preview.png
docs/screenshots/gallery-mobile.png
docs/screenshots/gallery-preview.png
docs/screenshots/monitor-preview.png
docs/screenshots/ops-preview.png
docs/screenshots/organize-mobile.png
docs/screenshots/organize-preview.png
docs/screenshots/preview.png
docs/screenshots/protection-preview.png
docs/screenshots/recovery-preview.png
docs/screenshots/transfers-mobile.png
docs/screenshots/transfers-preview.png
docs/screenshots/versions-preview.png
requirements.txt
scripts/__init__.py
scripts/build_release.py
scripts/build_windows.py
src/__init__.py
src/accounts.py
src/applications.py
src/assistant.py
src/backup.py
src/delivery.py
src/gallery.py
src/gateway.py
src/operations.py
src/organize.py
src/protection.py
src/recovery.py
src/storage.py
src/transfers.py
start.ps1
static/apps.css
static/apps.js
static/assistant.css
static/assistant.js
static/device.svg
static/gallery.css
static/gallery.js
static/main.js
static/mobile.webmanifest
static/operations.css
static/operations.js
static/organize.css
static/organize.js
static/protection.js
static/recovery.css
static/recovery.js
static/samples.js
static/style.css
static/transfers.css
static/transfers.js
templates/index.html
tests/__init__.py
tests/test_app.py
tests/test_applications.py
tests/test_assistant.py
tests/test_browser.py
tests/test_browser_apps.py
tests/test_browser_assistant.py
tests/test_browser_gallery.py
tests/test_browser_ops.py
tests/test_browser_organize.py
tests/test_browser_recovery.py
tests/test_browser_transfers.py
tests/test_gallery.py
tests/test_operations.py
tests/test_organize.py
tests/test_protection.py
tests/test_recovery.py
tests/test_storage.py
tests/test_transfers.py
""".split()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="Run unit and browser tests before publishing the ZIP")
    args = parser.parse_args()
    (ROOT / ".release").mkdir(exist_ok=True)
    destination = ROOT / ".release" / f"yucun-nas-{VERSION}.zip"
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
                            ["-m","tests.test_browser"], ["-m","tests.test_browser_apps"], ["-m","tests.test_browser_gallery"],
                            ["-m","tests.test_browser_assistant"], ["-m","tests.test_browser_transfers"],
                            ["-m","tests.test_browser_organize"], ["-m","tests.test_browser_ops"], ["-m","tests.test_browser_recovery"]):
                subprocess.run([sys.executable, *command], cwd=extracted, env=env, check=True)
        for name in FILES:
            if (ROOT / name).read_bytes() != (extracted / name).read_bytes():
                raise ValueError("File changed during packaging: " + name)
        candidate.replace(destination)
        print(f"{destination.name} / {len(FILES)} files / {destination.stat().st_size} bytes")


if __name__ == "__main__":
    main()

