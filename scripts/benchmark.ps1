param(
    [ValidateSet("100MB", "500MB", "1GB", "5GB", "10GB", "15GB")]
    [string[]] $Sizes = @("100MB"),

    [ValidateRange(1, 10)]
    [int] $Trials = 1,

    [ValidateSet("conservative", "fast")]
    [string] $Profile = "conservative",

    [string] $OutputDirectory
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

$projectRoot = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot "..")).Path
if ([string]::IsNullOrWhiteSpace($OutputDirectory)) {
    $runId = Get-Date -Format "yyyyMMdd-HHmmss-fff"
    $OutputDirectory = Join-Path $projectRoot (Join-Path "work/benchmarks" $runId)
}
$OutputDirectory = [System.IO.Path]::GetFullPath($OutputDirectory)
if (Test-Path -LiteralPath $OutputDirectory) {
    throw "Output directory already exists, preserving its contents: $OutputDirectory"
}

$python = Get-Command -Name "python.exe" -CommandType Application -ErrorAction SilentlyContinue |
    Select-Object -First 1
if (-not $python) {
    throw "Python was not found on PATH. Install Python 3 and project requirements first."
}

New-Item -ItemType Directory -Path $OutputDirectory -Force | Out-Null
$arguments = @(
    (Join-Path $projectRoot "scripts/benchmark.py"),
    "--sizes", ($Sizes -join ","),
    "--trials", [string] $Trials,
    "--profile", $Profile,
    "--work-dir", (Join-Path $OutputDirectory "runtime"),
    "--results", (Join-Path $OutputDirectory "benchmark_results.csv"),
    "--samples", (Join-Path $OutputDirectory "benchmark_samples.csv")
)

Write-Host "Running AirFlick loopback benchmark ($Profile) for $($Sizes -join ', ')"
Write-Host "Results will be written under $OutputDirectory"
& $python.Source @arguments
if ($LASTEXITCODE -ne 0) {
    throw "The benchmark exited with code $LASTEXITCODE. Its output directory has been preserved for inspection."
}
Write-Host "Benchmark finished. The run is limited to loopback and does not measure phone or Wi-Fi throughput."
