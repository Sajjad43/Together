param([switch]$CheckOnly, [int]$FrontendPort = 0, [int]$RunSeconds = 0)
& (Join-Path $PSScriptRoot 'scripts\start-profile.ps1') -Profile mock -CheckOnly:$CheckOnly -FrontendPort $FrontendPort -RunSeconds $RunSeconds
exit $LASTEXITCODE
