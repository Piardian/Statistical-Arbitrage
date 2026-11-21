$ErrorActionPreference = 'Stop'
$bridgeFolder = $PSScriptRoot
$workspaceFolder = Split-Path (Split-Path (Split-Path $bridgeFolder -Parent) -Parent) -Parent
$pythonPath = Join-Path $workspaceFolder 'work\.venv\Scripts\python.exe'
$bridgePath = Join-Path $bridgeFolder 'bridge.py'
$logFolder = Join-Path $workspaceFolder 'work\etf_alpaca_bridge'
$baseUrl = 'http://127.0.0.1:8767'
try {
    $health = Invoke-RestMethod -Uri "$baseUrl/health" -TimeoutSec 2
    if ($health.app -eq 'alpaca-paper-data-bridge') {
        Write-Output $baseUrl
        exit 0
    }
    throw '8767 portunda farkli bir uygulama var.'
} catch {
    $socket = New-Object System.Net.Sockets.TcpClient
    try {
        $socket.Connect('127.0.0.1', 8767)
        if ($socket.Connected) { throw '8767 portu kullanimda; mevcut surec durdurulmadi.' }
    } catch [System.Net.Sockets.SocketException] {
        # No listener; start our local server.
    } finally {
        $socket.Dispose()
    }
}
if (-not (Test-Path -LiteralPath $pythonPath)) { throw 'Mevcut Python ortami bulunamadi.' }
New-Item -ItemType Directory -Path $logFolder -Force | Out-Null
$process = Start-Process -FilePath $pythonPath -ArgumentList @('-B', ('"' + $bridgePath + '"')) -WorkingDirectory $workspaceFolder -WindowStyle Hidden -RedirectStandardOutput (Join-Path $logFolder 'server.out.log') -RedirectStandardError (Join-Path $logFolder 'server.err.log') -PassThru
@{pid=$process.Id;port=8767;url=$baseUrl;started_utc=[DateTime]::UtcNow.ToString('o');orders_enabled=$false} | ConvertTo-Json | Set-Content -LiteralPath (Join-Path $bridgeFolder 'process.json') -Encoding UTF8
for ($attempt = 0; $attempt -lt 30; $attempt++) {
    Start-Sleep -Milliseconds 200
    try {
        $health = Invoke-RestMethod -Uri "$baseUrl/health" -TimeoutSec 1
        if ($health.app -eq 'alpaca-paper-data-bridge') { Write-Output $baseUrl; exit 0 }
    } catch {}
}
throw 'Yerel baglanti acilamadi; work/etf_alpaca_bridge/server.err.log dosyasina bakin.'
