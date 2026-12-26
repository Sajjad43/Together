param([switch]$CheckOnly, [int]$FrontendPort = 0, [int]$BackendPort = 0, [int]$SttPort = 8001, [int]$RunSeconds = 0)
& (Join-Path $PSScriptRoot 'scripts\start-profile.ps1') -Profile public -CheckOnly:$CheckOnly -FrontendPort $FrontendPort -BackendPort $BackendPort -SttPort $SttPort -RunSeconds $RunSeconds
exit $LASTEXITCODE
