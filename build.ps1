$ErrorActionPreference = 'Stop'
Push-Location $PSScriptRoot
try {
    python -m PyInstaller --noconfirm --clean --onedir --windowed --name 'Generador de pistas' generador.py
    if ($LASTEXITCODE -ne 0) { throw 'Falló la compilación de PyInstaller.' }
    $packagePath = Join-Path $PSScriptRoot 'dist\Generador de pistas'
    Copy-Item -LiteralPath 'README.md', 'LEEME.txt', 'LICENSE', 'generador.py' -Destination $packagePath
    $licensePath = Join-Path $packagePath 'Licencias'
    New-Item -ItemType Directory -Path $licensePath -Force | Out-Null
    python -c 'import importlib.metadata as m, pathlib, shutil, sys; out=pathlib.Path(sys.argv[1]); d=m.distribution("Pillow"); p=next((d.locate_file(f) for f in d.files if str(f).endswith("licenses/LICENSE")),None); assert p, "No se encontró la licencia de Pillow"; shutil.copyfile(p,out/"Pillow.txt"); p=pathlib.Path(sys.base_prefix)/"LICENSE.txt"; assert p.exists(), "No se encontró la licencia de Python"; shutil.copyfile(p,out/"Python.txt")' $licensePath
    if ($LASTEXITCODE -ne 0) { throw 'Falló la copia de las licencias.' }
    Write-Host "Paquete listo: $packagePath"
} finally {
    Pop-Location
}
