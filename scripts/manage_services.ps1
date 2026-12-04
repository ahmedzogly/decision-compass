param(
    [Parameter(Mandatory = $true)]
    [ValidateSet("start", "stop")]
    [string]$Action
)

$ErrorActionPreference = "Stop"
$ProjectRoot = Split-Path -Parent $PSScriptRoot
$RuntimeDir = Join-Path $env:TEMP "decision-compass"
$ApiPidFile = Join-Path $RuntimeDir "api.pid"
$UiPidFile = Join-Path $RuntimeDir "ui.pid"
$ApiLog = Join-Path $RuntimeDir "api.stdout.log"
$ApiErrorLog = Join-Path $RuntimeDir "api.stderr.log"
$UiLog = Join-Path $RuntimeDir "ui.stdout.log"
$UiErrorLog = Join-Path $RuntimeDir "ui.stderr.log"

New-Item -ItemType Directory -Path $RuntimeDir -Force | Out-Null

function Get-ManagedProcessId([string]$PidFile, [string]$CommandMarker) {
    if (-not (Test-Path $PidFile)) {
        return $null
    }

    $ProcessIdText = (Get-Content -Path $PidFile -Raw).Trim()
    if ($ProcessIdText -notmatch '^\d+$') {
        Remove-Item -Path $PidFile -Force
        return $null
    }

    $ProcessInfo = Get-CimInstance Win32_Process -Filter "ProcessId = $ProcessIdText" -ErrorAction SilentlyContinue
    if ($ProcessInfo -and $ProcessInfo.CommandLine -like "*$CommandMarker*") {
        return [int]$ProcessIdText
    }

    Remove-Item -Path $PidFile -Force
    return $null
}

function Stop-ManagedProcess([string]$PidFile, [string]$CommandMarker, [string]$ServiceName) {
    $ManagedProcessId = Get-ManagedProcessId -PidFile $PidFile -CommandMarker $CommandMarker
    if ($null -eq $ManagedProcessId) {
        Write-Host "$ServiceName is not running."
        return
    }

    & "$env:SystemRoot\System32\taskkill.exe" /PID $ManagedProcessId /T /F | Out-Null
    if ($LASTEXITCODE -eq 0) {
        Write-Host "$ServiceName stopped."
    } else {
        Write-Warning "Could not stop $ServiceName (PID $ManagedProcessId)."
    }
    Remove-Item -Path $PidFile -Force -ErrorAction SilentlyContinue
}

if ($Action -eq "stop") {
    Stop-ManagedProcess -PidFile $ApiPidFile -CommandMarker "-m uvicorn api.main:app" -ServiceName "FastAPI"
    Stop-ManagedProcess -PidFile $UiPidFile -CommandMarker "-m streamlit run ui/app.py" -ServiceName "Streamlit"
    exit 0
}

$ExistingApiId = Get-ManagedProcessId -PidFile $ApiPidFile -CommandMarker "-m uvicorn api.main:app"
$ExistingUiId = Get-ManagedProcessId -PidFile $UiPidFile -CommandMarker "-m streamlit run ui/app.py"
if ($ExistingApiId -and $ExistingUiId) {
    Write-Host "Decision Compass is already running."
    Start-Process "http://127.0.0.1:8501"
    exit 0
}
if ($ExistingApiId -or $ExistingUiId) {
    throw "Only one service is running. Run stop.bat, then start.bat again."
}

$ApiPortOwner = @(Get-NetTCPConnection -State Listen -LocalPort 8000 -ErrorAction SilentlyContinue)
$UiPortOwner = @(Get-NetTCPConnection -State Listen -LocalPort 8501 -ErrorAction SilentlyContinue)
if ($ApiPortOwner.Count -gt 0 -or $UiPortOwner.Count -gt 0) {
    throw "Port 8000 or 8501 is already in use. Stop the existing service or free the port first."
}

$PythonExecutable = (& py -3.13 -c "import sys; print(sys.executable)").Trim()
if ($LASTEXITCODE -ne 0 -or -not (Test-Path $PythonExecutable)) {
    throw "Python 3.13 was not found through the py launcher."
}

try {
    $ApiProcess = Start-Process -FilePath $PythonExecutable `
        -ArgumentList @("-m", "uvicorn", "api.main:app", "--host", "127.0.0.1", "--port", "8000") `
        -WorkingDirectory $ProjectRoot -PassThru -WindowStyle Hidden `
        -RedirectStandardOutput $ApiLog -RedirectStandardError $ApiErrorLog
    Set-Content -Path $ApiPidFile -Value $ApiProcess.Id -NoNewline -Encoding Ascii

    $UiProcess = Start-Process -FilePath $PythonExecutable `
        -ArgumentList @("-m", "streamlit", "run", "ui/app.py", "--server.address", "127.0.0.1", "--server.port", "8501", "--server.headless", "true") `
        -WorkingDirectory $ProjectRoot -PassThru -WindowStyle Hidden `
        -RedirectStandardOutput $UiLog -RedirectStandardError $UiErrorLog
    Set-Content -Path $UiPidFile -Value $UiProcess.Id -NoNewline -Encoding Ascii

    $ApiReady = $false
    $UiReady = $false
    for ($Attempt = 0; $Attempt -lt 30; $Attempt++) {
        if (-not $ApiReady) {
            try {
                $null = Invoke-WebRequest -Uri "http://127.0.0.1:8000/docs" -UseBasicParsing -TimeoutSec 2
                $ApiReady = $true
            } catch { }
        }
        if (-not $UiReady) {
            try {
                $null = Invoke-WebRequest -Uri "http://127.0.0.1:8501/_stcore/health" -UseBasicParsing -TimeoutSec 2
                $UiReady = $true
            } catch { }
        }
        if ($ApiReady -and $UiReady) {
            break
        }
        Start-Sleep -Seconds 1
    }

    if (-not ($ApiReady -and $UiReady)) {
        throw "Services did not become healthy. Check logs under $RuntimeDir."
    }

    Write-Host "FastAPI is ready: http://127.0.0.1:8000/docs"
    Write-Host "Streamlit is ready: http://127.0.0.1:8501"
    Start-Process "http://127.0.0.1:8501"
} catch {
    Stop-ManagedProcess -PidFile $ApiPidFile -CommandMarker "-m uvicorn api.main:app" -ServiceName "FastAPI"
    Stop-ManagedProcess -PidFile $UiPidFile -CommandMarker "-m streamlit run ui/app.py" -ServiceName "Streamlit"
    Write-Error $_
    exit 1
}
