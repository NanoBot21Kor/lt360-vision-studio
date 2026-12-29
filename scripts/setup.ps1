$ErrorActionPreference = 'Stop'
$scriptsDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$projectDir = Split-Path -Parent $scriptsDir
Set-Location $projectDir

Write-Host "=== LT360 Vision Studio — Установка ===" -ForegroundColor Cyan

# 1. Install Python dependencies
Write-Host "[1/3] Установка Python-зависимостей..." -ForegroundColor Cyan
if (Get-Command py -ErrorAction SilentlyContinue) {
    py -3 -m pip install -r (Join-Path $projectDir 'requirements.txt')
} else {
    python -m pip install -r (Join-Path $projectDir 'requirements.txt')
}

# 2. Download official LibreHardwareMonitorLib.dll (.NET Framework) into libs/
$libsDir = Join-Path $projectDir 'libs'
if (-not (Test-Path (Join-Path $libsDir 'LibreHardwareMonitorLib.dll'))) {
    Write-Host "[2/3] Загрузка LibreHardwareMonitorLib.dll..." -ForegroundColor Cyan
    New-Item -ItemType Directory -Force -Path $libsDir | Out-Null
    $headers = @{ 'User-Agent' = 'lt360-vision-studio' }
    $rel = Invoke-RestMethod -Uri 'https://api.github.com/repos/LibreHardwareMonitor/LibreHardwareMonitor/releases/latest' -Headers $headers
    $asset = $rel.assets | Where-Object { $_.name -eq 'LibreHardwareMonitor.zip' } | Select-Object -First 1
    if (-not $asset) {
        $asset = $rel.assets | Where-Object { $_.name -match '\.zip$' -and $_.name -notmatch 'NET\.' } | Select-Object -First 1
    }
    if (-not $asset) { throw 'Не удалось найти LibreHardwareMonitor.zip в последнем релизе.' }
    $zipPath = Join-Path $libsDir 'lhm.zip'
    $extDir = Join-Path $libsDir '_tmp'
    Invoke-WebRequest -Uri $asset.browser_download_url -OutFile $zipPath -Headers $headers
    Expand-Archive -Path $zipPath -DestinationPath $extDir -Force
    Get-ChildItem $extDir -File | Where-Object { $_.Extension -in '.dll', '.config' } | ForEach-Object {
        Copy-Item $_.FullName -Destination (Join-Path $libsDir $_.Name) -Force
    }
    Remove-Item $zipPath -Force
    Remove-Item $extDir -Recurse -Force
    Get-ChildItem $libsDir -File | Unblock-File
    Write-Host "  LibreHardwareMonitorLib.dll установлен ($($rel.tag_name))." -ForegroundColor Green
} else {
    Write-Host "[2/3] LibreHardwareMonitorLib.dll уже установлен." -ForegroundColor Green
}

# 3. Generate icon if missing & create Start Menu shortcut
Write-Host "[3/3] Создание иконки и ярлыка в меню Пуск..." -ForegroundColor Cyan
$icoPath = Join-Path $scriptsDir 'lt360.ico'
if (-not (Test-Path $icoPath)) {
    $pyCode = @"
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont
out = Path(r'$icoPath')
size = 256
img = Image.new('RGBA', (size, size), (0, 0, 0, 0))
d = ImageDraw.Draw(img)
d.rounded_rectangle([14, 14, size-14, size-14], radius=56, fill=(11,16,32,255), outline=(0,217,255,255), width=14)
try:
    f = ImageFont.truetype(r'C:\Windows\Fonts\segoeuib.ttf', 118)
except Exception:
    f = ImageFont.load_default()
d.text((size//2, size//2-4), 'LT', fill=(0,235,255,255), font=f, anchor='mm')
img.save(out, format='ICO', sizes=[(16,16),(32,32),(48,48),(64,64),(256,256)])
"@
    if (Get-Command py -ErrorAction SilentlyContinue) { $pyCode | py -3 - } else { $pyCode | python - }
}

$pythonw = $null
if (Get-Command py -ErrorAction SilentlyContinue) {
    $pythonw = (py -3 -c "import sys, pathlib; print(pathlib.Path(sys.executable).with_name('pythonw.exe'))" 2>$null).Trim()
}
if (-not $pythonw -or -not (Test-Path $pythonw)) {
    $pythonw = (Get-Command pythonw.exe -ErrorAction SilentlyContinue | Select-Object -First 1 -ExpandProperty Source)
}
if (-not $pythonw -or -not (Test-Path $pythonw)) {
    throw 'Не найден pythonw.exe. Убедись, что Python 3.10+ установлен.'
}

$launcher = Join-Path $scriptsDir 'open_editor.pyw'
$startMenuLnk = Join-Path $env:APPDATA 'Microsoft\Windows\Start Menu\Programs\LT360 Vision Редактор.lnk'
$wsh = New-Object -ComObject WScript.Shell
$sc = $wsh.CreateShortcut($startMenuLnk)
$sc.TargetPath = $pythonw
$sc.Arguments = "`"$launcher`""
$sc.WorkingDirectory = $projectDir
$sc.IconLocation = "$icoPath,0"
$sc.Description = 'Открыть визуальный редактор LT360 Vision'
$sc.Save()

Write-Host ""
Write-Host "Готово! Теперь запусти install_autostart.bat (один раз с правами админа) или run_admin.bat." -ForegroundColor Green
Start-Sleep -Seconds 3
