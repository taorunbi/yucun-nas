$ErrorActionPreference = "Stop"
Set-Location -LiteralPath $PSScriptRoot
if (-not (Test-Path -LiteralPath ".venv/Scripts/python.exe")) {
    python -m venv .venv
    if ($LASTEXITCODE -ne 0) { throw "Python 3.11+ required" }
}
& .venv/Scripts/python.exe -c "from importlib.util import find_spec; exit(int(not all(find_spec(p) for p in ('flask','waitress','PIL'))))"
if ($LASTEXITCODE -ne 0) {
    & .venv/Scripts/python.exe -m pip install -r requirements.txt
    if ($LASTEXITCODE -ne 0) { throw "Dependency installation failed" }
}
& .venv/Scripts/python.exe app.py
