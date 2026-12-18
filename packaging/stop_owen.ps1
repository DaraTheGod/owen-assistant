# Run by the installer before it copies files: every Owen that is running stops, so the new one takes over.
# The installed Owen.exe, and a copy started from a project folder (python main.py next to owen\core\app.py).
Get-Process Owen -ErrorAction SilentlyContinue | Stop-Process -Force
Get-CimInstance Win32_Process -Filter "Name like 'python%'" | ForEach-Object {
    if ($_.CommandLine -match '"?([^"]+)\\main\.py"?' -and (Test-Path (Join-Path $Matches[1] 'owen\core\app.py'))) {
        Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue
    }
}
