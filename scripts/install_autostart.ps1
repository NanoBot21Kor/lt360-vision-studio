$ErrorActionPreference = 'Stop'
$scriptsDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$projectDir = Split-Path -Parent $scriptsDir
$taskName = 'LT360VisionCustom'

# Auto-detect pythonw.exe portably
$pythonw = $null
if (Get-Command py -ErrorAction SilentlyContinue) {
    $pythonw = (py -3 -c "import sys, pathlib; print(pathlib.Path(sys.executable).with_name('pythonw.exe'))" 2>$null)
    if ($pythonw) { $pythonw = $pythonw.Trim() }
}
if (-not $pythonw -or -not (Test-Path $pythonw)) {
    $pythonw = (Get-Command pythonw.exe -ErrorAction SilentlyContinue | Select-Object -First 1 -ExpandProperty Source)
}
if (-not $pythonw -or -not (Test-Path $pythonw)) {
    throw 'Не найден pythonw.exe. Сначала запусти setup.bat или установи Python 3.10+.'
}

Write-Host "=== Установка тихого автозапуска LT360 Vision Studio ===" -ForegroundColor Cyan
Write-Host "Python: $pythonw"

# 1. Stop any existing python/pythonw instance running lt360-custom/app.py
Write-Host "Останавливаю запущенные копии app.py (если есть)..."
Get-CimInstance Win32_Process | Where-Object {
    ($_.Name -in 'python.exe', 'pythonw.exe', 'py.exe', 'pyw.exe') -and
    ($_.CommandLine -match 'lt360-custom' -or $_.CommandLine -match '\bapp\.py\b')
} | ForEach-Object {
    try {
        Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue
        Write-Host "  Остановлен PID $($_.ProcessId)"
    } catch {}
}
Start-Sleep -Milliseconds 600

# 2. Ensure Start Menu shortcut points to detected pythonw.exe
$icoPath = Join-Path $scriptsDir 'lt360.ico'
$launcher = Join-Path $scriptsDir 'open_editor.pyw'
$startMenuLnk = Join-Path $env:APPDATA 'Microsoft\Windows\Start Menu\Programs\LT360 Vision Редактор.lnk'
$wsh = New-Object -ComObject WScript.Shell
$sc = $wsh.CreateShortcut($startMenuLnk)
$sc.TargetPath = $pythonw
$sc.Arguments = "`"$launcher`""
$sc.WorkingDirectory = $projectDir
if (Test-Path $icoPath) { $sc.IconLocation = "$icoPath,0" }
$sc.Description = 'Открыть визуальный редактор LT360 Vision'
$sc.Save()

# 3. Register elevated logon Scheduled Task (no console, no tray, no UAC prompt at logon)
$action = New-ScheduledTaskAction -Execute $pythonw -Argument 'app.py --no-tray' -WorkingDirectory $projectDir
$trigger = New-ScheduledTaskTrigger -AtLogOn -User $env:USERNAME
$principal = New-ScheduledTaskPrincipal -UserId $env:USERNAME -LogonType Interactive -RunLevel Highest
$settings = New-ScheduledTaskSettingsSet `
    -AllowStartIfOnBatteries `
    -DontStopIfGoingOnBatteries `
    -ExecutionTimeLimit (New-TimeSpan -Seconds 0) `
    -RestartCount 3 `
    -RestartInterval (New-TimeSpan -Minutes 1) `
    -MultipleInstances IgnoreNew `
    -Hidden

Register-ScheduledTask -TaskName $taskName -Action $action -Trigger $trigger -Principal $principal -Settings $settings -Force | Out-Null
Write-Host "Задача '$taskName' зарегистрирована (RunLevel=Highest, скрытый режим)." -ForegroundColor Green

# 4. Start immediately and verify live response
Start-ScheduledTask -TaskName $taskName
Write-Host "Запускаю фоновую службу..."
Start-Sleep -Seconds 2

try {
    $res = Invoke-RestMethod -Uri 'http://127.0.0.1:18540/api/sensors' -TimeoutSec 5
    $s = $res.sensors
    Write-Host "OK! Служба запущена:" -ForegroundColor Green
    Write-Host "  Admin:    $($s.is_admin)"
    Write-Host "  USB:      $($res.connected)"
    Write-Host "  CPU Temp: $($s.cpu_temp) C"
    Write-Host "  CPU Clk:  $(if ($s.cpu_clock_ghz) { [math]::Round($s.cpu_clock_ghz, 2) } else { '--' }) GHz"
    Write-Host "  GPU Temp: $($s.gpu_temp) C"
    Write-Host "  Редактор: $($res.url) (ярлык в меню Пуск: LT360 Vision Редактор)"
} catch {
    Write-Host "Предупреждение: API ещё не успел ответить: $_" -ForegroundColor Yellow
}

Write-Host ""
Write-Host "Готово! Окно закроется через 5 секунд..."
Start-Sleep -Seconds 5
