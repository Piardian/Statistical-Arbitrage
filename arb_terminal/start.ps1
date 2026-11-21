param([switch]$NoBrowser)
$ErrorActionPreference='Stop'
$TerminalConfig=Get-Content -LiteralPath (Join-Path $PSScriptRoot 'config.json') -Raw | ConvertFrom-Json
$TerminalUrl="http://127.0.0.1:$($TerminalConfig.port)"
$TerminalWorkspace=[IO.Path]::GetFullPath((Join-Path $PSScriptRoot '..\..'))
$TerminalPython=Join-Path $TerminalWorkspace 'work\.venv\Scripts\python.exe'
$TerminalWork=Join-Path $TerminalWorkspace 'work\arb_terminal'
New-Item -ItemType Directory -Path $TerminalWork -Force | Out-Null
$TerminalRunning=$false
try { $TerminalHealth=Invoke-RestMethod -Uri "$TerminalUrl/health" -TimeoutSec 2; $TerminalRunning=$TerminalHealth.app -eq 'Relative Desk' } catch { }
if (-not $TerminalRunning) {
    if (-not (Test-Path -LiteralPath $TerminalPython)) { throw 'Python ortamı bulunamadı. README içindeki kurulumu çalıştır.' }
    $TerminalApp=Join-Path $PSScriptRoot 'app.py'
    $TerminalProc=Start-Process -FilePath $TerminalPython -ArgumentList @('-B',('"'+$TerminalApp+'"')) -WorkingDirectory $PSScriptRoot -WindowStyle Hidden -RedirectStandardOutput (Join-Path $TerminalWork 'server.stdout.log') -RedirectStandardError (Join-Path $TerminalWork 'server.stderr.log') -PassThru
    [PSCustomObject]@{pid=$TerminalProc.Id;url=$TerminalUrl;started_at=(Get-Date).ToString('o');app=$TerminalApp} | ConvertTo-Json | Set-Content -LiteralPath (Join-Path $PSScriptRoot 'process.json') -Encoding utf8
    for ($TerminalAttempt=0; $TerminalAttempt -lt 30; $TerminalAttempt++) {
        Start-Sleep -Milliseconds 500
        try { $TerminalHealth=Invoke-RestMethod -Uri "$TerminalUrl/health" -TimeoutSec 2; if ($TerminalHealth.app -eq 'Relative Desk') { $TerminalRunning=$true; break } } catch { }
        if ($TerminalProc.HasExited) { throw 'Terminal başlatılamadı. work/arb_terminal/server.stderr.log dosyasını kontrol et.' }
    }
    if (-not $TerminalRunning) { throw 'Terminal açılışı zaman aşımına uğradı.' }
}
if (-not $NoBrowser) { Start-Process $TerminalUrl }
Write-Output "Relative Desk hazır: $TerminalUrl"
