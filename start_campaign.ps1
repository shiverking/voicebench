param(
    [string]$Plan = "$PSScriptRoot\campaign.yaml"
)

$ErrorActionPreference = "Stop"

if (-not $env:DASHSCOPE_API_KEY) {
    throw "DASHSCOPE_API_KEY is not set. Set a newly rotated key in this process environment."
}
if (-not $env:DASHSCOPE_WORKSPACE_ID) {
    throw "DASHSCOPE_WORKSPACE_ID is not set."
}

$python = Join-Path $PSScriptRoot ".venv\Scripts\python.exe"
if (-not (Test-Path -LiteralPath $python -PathType Leaf)) {
    throw "Python environment is missing. Create .venv and install requirements.txt first."
}

& $python -m voice_bench.campaign run --plan $Plan
exit $LASTEXITCODE
