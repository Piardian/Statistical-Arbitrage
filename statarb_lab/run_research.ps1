param(
    [ValidateSet('prepare','record','replay','test')][string]$Action='record',
    [ValidateRange(10,86400)][int]$Seconds=600
)
$ErrorActionPreference='Stop'
$ResearchPython=Join-Path $PSScriptRoot '..\..\work\.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $ResearchPython)) { throw 'Research Python missing. Create work/.venv and install requirements.txt.' }
Push-Location $PSScriptRoot
try {
    switch ($Action) {
        'prepare' { & $ResearchPython -B formation.py }
        'record' { & $ResearchPython -B collector.py --seconds $Seconds }
        'replay' { & $ResearchPython -B replay.py }
        'test' { & $ResearchPython -B -m pytest test_lab.py -q -p no:cacheprovider --basetemp '..\..\work\pytest-statarb-v1' }
    }
    if ($LASTEXITCODE -ne 0) { throw "Research command failed: $LASTEXITCODE" }
} finally { Pop-Location }
