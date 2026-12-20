"""Bundle the PSF Windows x64 embedded runtime and the installed demo dependencies."""
import hashlib
from importlib.metadata import distribution
from pathlib import Path
import sys
from zipfile import ZIP_DEFLATED, ZipFile
if __package__:
    from .build_release import FILES, ROOT, VERSION
else:
    from build_release import FILES, ROOT, VERSION

RUNTIME = "https://www.python.org/ftp/python/3.13.12/python-3.13.12-embed-amd64.zip"
SHA = "76f238f606250c87c6beac75dccd35ee99070a13490555936abb6cb64ecce3d0"
PACKAGES = "flask waitress pillow blinker click itsdangerous jinja2 markupsafe werkzeug"
OUT = ROOT / ".release"
TARGET = OUT / "dist" / f"Yucun-NAS-{VERSION}-Windows-x64.zip"


def build():
    if sys.platform != "win32" or sys.version_info[:2] != (3, 13) or sys.maxsize < 2**32:
        raise RuntimeError("Use CPython 3.13 for Windows x64")
    runtime = OUT / "python.zip"
    if not runtime.exists() or hashlib.sha256(runtime.read_bytes()).hexdigest() != SHA:
        raise ValueError(f"Expected {RUNTIME} at {runtime}")
    TARGET.parent.mkdir(exist_ok=True)
    with ZipFile(runtime) as src, ZipFile(TARGET,"w",ZIP_DEFLATED) as z:
        for name in src.namelist():
            if name != "python313._pth":
                z.writestr("runtime/"+name,src.read(name))
        z.writestr("runtime/python313._pth","python313.zip\n.\npackages\n../app\n")
        versions = []
        for package in PACKAGES.split():
            dist = distribution(package)
            versions.append(f"{dist.name} {dist.version}")
            for item in dist.files:
                if (".." in item.parts or item.is_absolute() or "__pycache__" in item.parts or
                    item.name in ("direct_url.json","RECORD","INSTALLER","REQUESTED")):
                    continue
                source = Path(item.locate())
                if source.is_symlink() or not source.resolve().is_relative_to(Path(sys.prefix).resolve()):
                    raise ValueError(item)
                z.write(source,"runtime/packages/"+item.as_posix())
        z.writestr("components.txt","CPython 3.13.12\n"+"\n".join(versions)+"\n")
        for name in FILES:
            if name.startswith(("templates/", "static/", "src/")) or name in ("app.py", "demo.py"):
                z.write(ROOT/name,"app/"+name)
        z.write(ROOT/"docs/QUICKSTART.txt","QUICKSTART.txt")
        z.writestr("Start.cmd", b'@echo off\r\nsetlocal\r\ncd /d "%~dp0" || exit /b 1\r\n'
                   b'"%~dp0runtime\\python.exe" -B -X utf8 "%~dp0app\\demo.py"\r\nif errorlevel 1 pause\r\n')
    with ZipFile(TARGET) as z:
        assert not z.testzip() and len(z.namelist()) == len(set(z.namelist()))
    print(TARGET.name, TARGET.stat().st_size)


if __name__ == "__main__":
    build()
