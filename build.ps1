param(
    [switch]$Dev,
    [switch]$Test
)

$ErrorActionPreference = "Stop"
$root = $PSScriptRoot
Push-Location $root
try {
    $xwin = Join-Path $env:LOCALAPPDATA "blood\xwin"
    if ((-not $env:LIB -or -not $env:INCLUDE) -and (Test-Path "$xwin\crt\lib\x64\msvcrt.lib")) {
        $env:LIB = "$xwin\crt\lib\x64;$xwin\sdk\lib\um\x64;$xwin\sdk\lib\ucrt\x64"
        $env:INCLUDE = "$xwin\crt\include;$xwin\sdk\include\ucrt;$xwin\sdk\include\um;$xwin\sdk\include\shared;$xwin\sdk\include\winrt"
    }

    if ($Test) {
        blood test
        if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
        return
    }

    $binDir = Join-Path $root "bin"
    if (-not (Test-Path $binDir)) {
        New-Item -ItemType Directory -Path $binDir | Out-Null
    }
    $outExe = Join-Path $binDir "idle-engine.exe"
    if ($Dev) {
        blood build idle_engine.main --dev -o $outExe
    } else {
        blood build idle_engine.main -o $outExe
    }
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
    Write-Output "Built $outExe"
} finally {
    Pop-Location
}
