# Stage a self-contained Python with the locked wheel, for installer.iss.
# A real interpreter, not a frozen executable: workers start "python -m ...".
[CmdletBinding()]
param([string]$Out = "dist/windows")

$ErrorActionPreference = "Stop"

function Invoke-Checked([string]$Program, [string[]]$Arguments) {
    & $Program @Arguments
    if ($LASTEXITCODE -ne 0) { throw "$Program failed with exit code $LASTEXITCODE." }
}

$root = (Resolve-Path (Join-Path $PSScriptRoot "../..")).Path
$out = [IO.Path]::GetFullPath($Out, $root)
$stage = Join-Path $out "app"
$downloads = Join-Path $out "python-download"
$wheels = Join-Path $out "wheel"
if (Test-Path -LiteralPath $out) { Remove-Item -LiteralPath $out -Recurse -Force }
New-Item -ItemType Directory -Path $stage, $downloads, $wheels | Out-Null

Push-Location $root
try {
    Invoke-Checked uv @("python", "install", "3.13", "--install-dir", $downloads, "--no-bin")
    $source = Get-ChildItem -LiteralPath $downloads -Directory |
        Where-Object { $_.Name -like "cpython-3.13.*" -and -not $_.LinkType } |
        Select-Object -First 1
    if ($null -eq $source) { throw "The downloaded Python was not found." }
    $python = Join-Path $stage "python"
    Copy-Item -LiteralPath $source.FullName -Destination $python -Recurse

    $requirements = Join-Path $out "requirements.txt"
    Invoke-Checked uv @("export", "--frozen", "--no-dev", "--extra", "tray",
        "--no-emit-project", "--output-file", $requirements, "--quiet")
    Invoke-Checked uv @("build", "--wheel", "--out-dir", $wheels)
    $wheel = (Get-ChildItem -LiteralPath $wheels -Filter "*.whl" | Select-Object -First 1).FullName

    $interpreter = Join-Path $python "python.exe"
    Invoke-Checked uv @("pip", "install", "--python", $interpreter, "--break-system-packages",
        "--link-mode", "copy", "--require-hashes", "--requirement", $requirements,
        # proxy-tools has no wheel; its build tool is pinned like everything else.
        "--build-constraints", (Join-Path $PSScriptRoot "build-constraints.txt"))
    Invoke-Checked uv @("pip", "install", "--python", $interpreter, "--break-system-packages",
        "--link-mode", "copy", "--no-deps", $wheel)
    # A ._pth file fixes sys.path for every start, workers included: no user
    # packages, PYTHON* variables or registry paths. "import site" stays out
    # because it would add the user's packages back, so pywin32's paths are listed.
    Set-Content -LiteralPath (Join-Path $python "python313._pth") -Encoding ascii -Value @(
        "python313.zip", "DLLs", "Lib", ".", "Lib\site-packages",
        "Lib\site-packages\win32", "Lib\site-packages\win32\lib",
        "Lib\site-packages\Pythonwin")

    # Without site, pywin32 cannot register its DLL folder; place them by python.exe.
    Copy-Item -Path (Join-Path $python "Lib\site-packages\pywin32_system32\*.dll") -Destination $python
    Invoke-Checked $interpreter @("-P", "-m", "kicad_mcp.cloud_desktop_tray", "--self-check")
} finally {
    Pop-Location
}
Write-Host "Staged: $stage"
