param(
    [Parameter(Mandatory=$true)][ValidateSet('mock','local','public')][string]$Profile,
    [switch]$CheckOnly,
    [ValidateRange(0,65535)][int]$FrontendPort = 0,
    [ValidateRange(0,65535)][int]$BackendPort = 0,
    [ValidateRange(1,65535)][int]$SttPort = 8001,
    [ValidateRange(0,3600)][int]$RunSeconds = 0
)
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$backend = Join-Path $root 'backend'
$frontend = Join-Path $root 'frontend'
$mainPython = Join-Path $backend '.venv\Scripts\python.exe'
$sttPython = Join-Path $backend '.venv-stt\Scripts\python.exe'
$diaPython = Join-Path $backend '.venv-diarization\Scripts\python.exe'
$configCli = Join-Path $backend 'dev_configuration.py'
$vite = Join-Path $frontend 'node_modules\vite\bin\vite.js'
$owned = [System.Collections.Generic.List[System.Diagnostics.Process]]::new()
$originalEnv = @{}
$exitCode = 0

function Require-Packages([string]$Python, [string]$Label, [string[]]$Packages) {
    if (-not (Test-Path -LiteralPath $Python -PathType Leaf)) { throw "$Label environment is missing. See docs/DEPENDENCY_MANAGEMENT.md." }
    $code = 'import importlib.metadata as m,sys; [m.version(p) for p in sys.argv[1:]]'
    & $Python -c $code @Packages *> $null
    if ($LASTEXITCODE -ne 0) { throw "$Label dependencies are missing. No installation was attempted." }
}
function Require-FreePort([int]$Port) {
    $listener = [System.Net.Sockets.TcpListener]::new([System.Net.IPAddress]::Loopback, $Port)
    try { $listener.Start() } catch { throw "Port $Port is occupied or unavailable. Existing processes were not changed." } finally { $listener.Stop() }
}
function Wait-ForService([string]$Url, [System.Diagnostics.Process]$Process, [string]$Kind) {
    for ($i = 0; $i -lt 90; $i++) {
        $Process.Refresh()
        if ($Process.HasExited) { throw "$Kind stopped during startup. Check dependencies, model assets and memory." }
        try {
            $answer = Invoke-RestMethod -Uri $Url -TimeoutSec 1 -ErrorAction Stop
            if ($Kind -eq 'Transcription') {
                if ($answer.model_ready -and $answer.model_name -eq 'tiny.en' -and $answer.device -eq 'cpu' -and $answer.compute_type -eq 'int8') { return }
                throw 'Transcription service started but the expected model is unavailable.'
            }
            if ($answer.status -eq 'healthy' -and $answer.service -eq 'Together Backend') { return }
        } catch {
            if ($_.Exception.Message -eq 'Transcription service started but the expected model is unavailable.') { throw }
        }
        Start-Sleep -Seconds 1
    }
    throw "$Kind health check timed out."
}

try {
    Write-Host "Together development profile: $Profile"
    Require-Packages $mainPython 'Backend' @('fastapi','uvicorn','python-dotenv','python-multipart','av','httpx')
    if (-not (Test-Path -LiteralPath $vite -PathType Leaf)) { throw 'Frontend dependencies are missing. No installation was attempted.' }
    $nodeCommand = Get-Command node.exe -ErrorAction Stop
    $profileJson = & $mainPython $configCli profile-env --profile $Profile
    if ($LASTEXITCODE -ne 0) { throw ($profileJson -join ' ') }
    $profileValues = ($profileJson -join "`n") | ConvertFrom-Json
    foreach ($property in $profileValues.PSObject.Properties) {
        $envPath = 'Env:' + $property.Name
        $originalEnv[$property.Name] = @{ Exists = (Test-Path $envPath); Value = [Environment]::GetEnvironmentVariable($property.Name, 'Process') }
        Set-Item -Path $envPath -Value ([string]$property.Value)
    }
    if ($Profile -ne 'mock') {
        Require-Packages $sttPython 'Transcription' @('faster-whisper','ctranslate2','fastapi','uvicorn','python-multipart','av')
        Require-Packages $diaPython 'Diarization' @('pyannote-audio','torch','torchaudio','torchcodec','av','numpy','scipy','psutil')
        $assetJson = & $mainPython $configCli assets
        if ($LASTEXITCODE -ne 0) { throw 'Could not check local model assets.' }
        $assets = ($assetJson -join "`n") | ConvertFrom-Json
        if (-not ($assets.whisper_tiny_en -and $assets.community1 -and $assets.wespeaker)) { throw 'Required local model assets are missing; see docs/MODEL_ASSET_INVENTORY.md.' }
    }
    if ($FrontendPort -eq 0) { $FrontendPort = if ($Profile -eq 'mock') { 5175 } elseif ($Profile -eq 'local') { 5176 } else { 5174 } }
    if ($BackendPort -eq 0) { $BackendPort = if ($Profile -eq 'public') { 8011 } else { 8010 } }
    if ($Profile -ne 'mock' -and @($FrontendPort,$BackendPort,$SttPort | Sort-Object -Unique).Count -ne 3) { throw 'Frontend, backend and transcription ports must be distinct.' }
    $env:TRANSCRIPTION_SERVICE_URL = "http://127.0.0.1:$SttPort"
    $env:VITE_BACKEND_PROXY_TARGET = "http://127.0.0.1:$BackendPort"
    # A nonempty explicit same-origin URL prevents a local .env file from overriding the proxy.
    $env:VITE_API_BASE_URL = "http://127.0.0.1:$FrontendPort"
    Require-FreePort $frontendPort
    if ($Profile -ne 'mock') { Require-FreePort $SttPort; Require-FreePort $backendPort }
    & $mainPython $configCli inspect --profile $Profile
    if ($LASTEXITCODE -ne 0) { throw 'Profile configuration is invalid.' }
    $url = if ($Profile -eq 'public') { "http://127.0.0.1:$frontendPort/dev/public-audio" } else { "http://127.0.0.1:$frontendPort/" }
    Write-Host "Browser: $url"
    if ($CheckOnly) { Write-Host 'Preflight passed; no services were started.'; exit 0 }
    if ($Profile -ne 'mock') {
        # The existing STT service supports a shared secret; keep this per-launch value in memory only.
        $secretBytes = New-Object byte[] 32
        $random = [System.Security.Cryptography.RandomNumberGenerator]::Create()
        try { $random.GetBytes($secretBytes) } finally { $random.Dispose() }
        $sharedSecret = [Convert]::ToBase64String($secretBytes)
        [Array]::Clear($secretBytes, 0, $secretBytes.Length)
        $env:TRANSCRIPTION_SERVICE_SECRET = $sharedSecret
        $env:TOGETHER_STT_SHARED_SECRET = $sharedSecret
        $stt = Start-Process -FilePath $sttPython -ArgumentList @('-m','uvicorn','transcription.service:app','--host','127.0.0.1','--port',"$SttPort",'--workers','1','--no-access-log') -WorkingDirectory $backend -WindowStyle Hidden -PassThru
        $owned.Add($stt)
        Wait-ForService "http://127.0.0.1:$SttPort/health" $stt 'Transcription'
        if ($Profile -eq 'public') {
            $secureKey = Read-Host 'Choose a local testing key (at least 24 ASCII characters)' -AsSecureString
            $ptr = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($secureKey)
            try { $plainKey = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($ptr) } finally { [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($ptr) }
            if ($plainKey.Length -lt 24 -or $plainKey -match '[^\x00-\x7F]') { throw 'The local testing key must contain at least 24 ASCII characters.' }
            $env:TOGETHER_PUBLIC_AUDIO_KEY = $plainKey
        }
        try {
            $api = Start-Process -FilePath $mainPython -ArgumentList @('-m','uvicorn','main:app','--host','127.0.0.1','--port',"$backendPort",'--workers','1','--no-access-log') -WorkingDirectory $backend -WindowStyle Hidden -PassThru
            $owned.Add($api)
        } finally { $env:TOGETHER_PUBLIC_AUDIO_KEY = ''; $env:TRANSCRIPTION_SERVICE_SECRET = ''; $env:TOGETHER_STT_SHARED_SECRET = ''; $sharedSecret = $null; $plainKey = $null; $secureKey = $null }
        Wait-ForService "http://127.0.0.1:$backendPort/health" $api 'Backend'
    }
    $viteArg = '"' + $vite + '"'
    $web = Start-Process -FilePath $nodeCommand.Source -ArgumentList @($viteArg,'--host','127.0.0.1','--port',"$frontendPort",'--strictPort','--bypass-lock') -WorkingDirectory $frontend -WindowStyle Hidden -PassThru
    $owned.Add($web)
    $webReady = $false
    for ($i = 0; $i -lt 30; $i++) {
        $web.Refresh(); if ($web.HasExited) { throw 'Frontend stopped during startup.' }
        try { if ((Invoke-WebRequest -UseBasicParsing -Uri $url -TimeoutSec 1).StatusCode -eq 200) { $webReady = $true; break } } catch { }
        Start-Sleep -Seconds 1
    }
    if (-not $webReady) { throw 'Frontend health check timed out.' }
    Write-Host 'Ready. End the session and wait for processing to finish, then press Ctrl+C in this window.'
    $startedAt = Get-Date
    while ($true) {
        Start-Sleep -Seconds 2
        foreach ($process in $owned) { $process.Refresh(); if ($process.HasExited) { throw 'A managed service stopped unexpectedly.' } }
        if ($RunSeconds -gt 0 -and ((Get-Date) - $startedAt).TotalSeconds -ge $RunSeconds) { break }
    }
} catch {
    Write-Error $_.Exception.Message -ErrorAction Continue
    $exitCode = 1
} finally {
    if ($originalEnv.ContainsKey('TOGETHER_PUBLIC_AUDIO_KEY')) { $env:TOGETHER_PUBLIC_AUDIO_KEY = '' }
    if ($originalEnv.ContainsKey('TRANSCRIPTION_SERVICE_SECRET')) { $env:TRANSCRIPTION_SERVICE_SECRET = '' }
    if ($originalEnv.ContainsKey('TOGETHER_STT_SHARED_SECRET')) { $env:TOGETHER_STT_SHARED_SECRET = '' }
    $sharedSecret = $null
    foreach ($process in $owned) {
        try { $process.Refresh(); if (-not $process.HasExited) { Stop-Process -Id $process.Id -ErrorAction SilentlyContinue } } catch { }
    }
    foreach ($name in $originalEnv.Keys) {
        if ($originalEnv[$name].Exists) { Set-Item -Path ('Env:' + $name) -Value ([string]$originalEnv[$name].Value) }
        else { Remove-Item -Path ('Env:' + $name) -ErrorAction SilentlyContinue }
    }
    if ($owned.Count -gt 0) { Write-Host 'Stopped only services started by this launcher.' }
}
exit $exitCode
