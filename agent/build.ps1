# Builds AINGEL-Setup.exe (AINGEL for Windows) and copies it to web/public/downloads for the local web app.
#   .\agent\build.ps1                                   -> for https://aingel.mapatechstudio.com
#   .\agent\build.ps1 -Server http://127.0.0.1:5173     -> for local testing
param([string]$Server = 'https://aingel.mapatechstudio.com')
$ErrorActionPreference = 'Stop'
$here = $PSScriptRoot
$root = Split-Path $here -Parent
$venv = Join-Path $here '.build-venv'
$python = Join-Path $venv 'Scripts\python.exe'

if (-not (Test-Path $python)) {
    # python.org Python 3.12 (py launcher): its OpenSSL works once packaged; embedded runtimes may not.
    $base = (& py -3.12 -c "import sys; print(sys.executable)" 2>$null)
    if (-not $base) { throw "Instala Python 3.12 de python.org (py -3.12) para compilar AINGEL para Windows" }
    & $base -m venv $venv
}
& $python -m pip install --quiet --disable-pip-version-check 'pyinstaller==6.*' 'pillow==12.*' 'cryptography>=44'

$version = (Select-String -Path (Join-Path $here 'aingel\api.py') -Pattern '^VERSION = "(.+)"').Matches[0].Groups[1].Value
$parts = ($version.Split('.') + @('0', '0', '0', '0'))[0..3] -join ', '
[IO.File]::WriteAllText((Join-Path $here 'aingel\_build.py'), "SERVER = `"$Server`"`n")  # no BOM

$work = Join-Path $here 'build'
New-Item -ItemType Directory -Force $work | Out-Null
& $python -c "from PIL import Image; Image.open(r'$root\web\public\aingel-isotipo.png').convert('RGBA').save(r'$work\aingel.ico', sizes=[(16,16),(24,24),(32,32),(48,48),(64,64),(128,128),(256,256)])"
@"
VSVersionInfo(
  ffi=FixedFileInfo(filevers=($parts), prodvers=($parts), mask=0x3f, flags=0x0, OS=0x40004, fileType=0x1, subtype=0x0, date=(0, 0)),
  kids=[
    StringFileInfo([StringTable('040a04b0', [
      StringStruct('CompanyName', 'Mapatech Studio'),
      StringStruct('FileDescription', 'AINGEL para Windows'),
      StringStruct('FileVersion', '$version'),
      StringStruct('ProductName', 'AINGEL'),
      StringStruct('ProductVersion', '$version'),
      StringStruct('OriginalFilename', 'AINGEL-Setup.exe')])]),
    VarFileInfo([VarStruct('Translation', [0x040a, 1200])])
  ]
)
"@ | Set-Content -Encoding utf8 (Join-Path $work 'version.txt')

Push-Location $here
$ErrorActionPreference = 'Continue'  # PyInstaller logs to stderr; the exit code says whether it worked
try {
    & $python -m PyInstaller --noconfirm --clean --log-level WARN --onefile --noconsole --name AINGEL-Setup `
        --icon (Join-Path $work 'aingel.ico') --version-file (Join-Path $work 'version.txt') `
        --distpath (Join-Path $here 'dist') --workpath (Join-Path $work 'work') --specpath $work `
        --exclude-module tkinter --exclude-module unittest --exclude-module pydoc `
        aingel_main.py
    if ($LASTEXITCODE) { throw "PyInstaller falló ($LASTEXITCODE)" }
} finally { Pop-Location; $ErrorActionPreference = 'Stop' }

$downloads = Join-Path $root 'web\public\downloads'
New-Item -ItemType Directory -Force $downloads | Out-Null

# The extension, signed with the project key (.local\aingel-extension.pem fixes its id: keep it and back it up).
$key = Join-Path $root '.local\aingel-extension.pem'
if (-not (Test-Path $key)) { throw "Falta la clave de la extensión: $key (sin ella cambia el id y los equipos instalados la pierden)" }
Push-Location (Join-Path $root 'web')
$ErrorActionPreference = 'Continue'
try {
    npm run build:extension | Out-Null
    if ($LASTEXITCODE) { throw "No se pudo compilar la extensión" }
    $extension = & $python (Join-Path $root 'web\extension\pack_crx.py') --key $key --out (Join-Path $downloads 'extension') --base "$($Server.TrimEnd('/'))/downloads/extension"
    if ($LASTEXITCODE) { throw "No se pudo empaquetar la extensión" }
} finally { Pop-Location; $ErrorActionPreference = 'Stop' }
Copy-Item -Force (Join-Path $here 'dist\AINGEL-Setup.exe') $downloads
$size = [math]::Round((Get-Item (Join-Path $downloads 'AINGEL-Setup.exe')).Length / 1MB, 1)
Write-Output "AINGEL-Setup.exe $version para $Server ($size MB) y extensión $extension -> web\public\downloads"
