$ErrorActionPreference = 'Continue'
$taskName = 'LT360VisionCustom'

Write-Host "=== Удаление автозапуска LT360 Vision Custom ===" -ForegroundColor Cyan

# Stop & unregister scheduled task
try {
    Stop-ScheduledTask -TaskName $taskName -ErrorAction SilentlyContinue
    Unregister-ScheduledTask -TaskName $taskName -Confirm:$false -ErrorAction SilentlyContinue
    Write-Host "Задача '$taskName' удалена." -ForegroundColor Green
} catch {
    Write-Host "Задача '$taskName' не найдена или уже удалена."
}

# Stop running python/pythonw instances
Get-CimInstance Win32_Process | Where-Object {
    ($_.Name -in 'python.exe', 'pythonw.exe', 'py.exe', 'pyw.exe') -and
    ($_.CommandLine -match 'lt360-custom' -or $_.CommandLine -match '\bapp\.py\b')
} | ForEach-Object {
    Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue
    Write-Host "Остановлен PID $($_.ProcessId)"
}

# Remove Start Menu shortcut
$startMenuLnk = Join-Path $env:APPDATA 'Microsoft\Windows\Start Menu\Programs\LT360 Vision Редактор.lnk'
if (Test-Path $startMenuLnk) {
    Remove-Item $startMenuLnk -Force
    Write-Host "Ярлык в меню Пуск удалён."
}

Write-Host "Готово (config.json и папка media/ сохранены)."
Start-Sleep -Seconds 3
