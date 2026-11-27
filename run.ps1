# Usage: .\run.ps1 <requirements-file> <report-file> [extra reqvalidator flags]
param([Parameter(Mandatory=$true)][string]$In, [Parameter(Mandatory=$true)][string]$Out, [Parameter(ValueFromRemainingArguments=$true)]$Rest)
Set-Location $PSScriptRoot
if (-not (Test-Path .venv)) {
    & python -m venv .venv
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
    & .\.venv\Scripts\python -m pip install -q -r requirements.txt
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
}
$env:PYTHONPATH = "src"
& .\.venv\Scripts\python -m reqvalidator --input $In --output $Out @Rest
exit $LASTEXITCODE
