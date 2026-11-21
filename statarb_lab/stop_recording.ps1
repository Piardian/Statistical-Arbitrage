$ErrorActionPreference='Stop'
$ResearchLatest=Get-Content -LiteralPath (Join-Path $PSScriptRoot 'latest_forward.json') -Raw | ConvertFrom-Json
$ResearchRun=[IO.Path]::GetFullPath($ResearchLatest.path)
$ResearchRunsRoot=[IO.Path]::GetFullPath((Join-Path $PSScriptRoot 'runs'))+[IO.Path]::DirectorySeparatorChar
if (-not $ResearchRun.StartsWith($ResearchRunsRoot,[StringComparison]::OrdinalIgnoreCase)) { throw 'Unexpected run directory' }
New-Item -ItemType File -Path (Join-Path $ResearchRun 'STOP') -Force | Out-Null
Write-Output 'Clean shutdown requested. Wait for final_status.json before replay.'
