# Makes Skyfold's Microsoft Store package from the portable build:
#   .\build.ps1; powershell -File packaging\msix\make-msix.ps1
# Out: dist\Skyfold.msix (unsigned: the Store signs what it publishes). Only Skyfold.exe and _internal
# go in, never a data folder or anything else a test run left in dist\Skyfold.
# To try it on a PC without signing, -Register installs the staged folder instead (Developer Mode
# must be on there; see docs/microsoft-store.md). The GitHub build (build.yml) doesn't use this.
param([switch]$Register)
$ErrorActionPreference = 'Stop'
$root = (Resolve-Path "$PSScriptRoot\..\..").Path
$here = $PSScriptRoot

# The newest Windows SDK's tools.
$kit = Get-ChildItem 'C:\Program Files (x86)\Windows Kits\10\bin' -Directory |
    Where-Object { Test-Path "$($_.FullName)\x64\makeappx.exe" } | Sort-Object Name | Select-Object -Last 1
if (-not $kit) { throw 'The Windows SDK (makeappx.exe) was not found.' }
$makeappx = "$($kit.FullName)\x64\makeappx.exe"
$makepri = "$($kit.FullName)\x64\makepri.exe"

# The version from skyfold\config.py, as the Store wants it: four numbers, the last one 0.
$version = (Select-String -Path "$root\skyfold\config.py" -Pattern '^VERSION = "(\d+\.\d+\.\d+)"').Matches[0].Groups[1].Value + '.0'

$app = "$root\dist\Skyfold"
if (-not (Test-Path "$app\Skyfold.exe") -or -not (Test-Path "$app\_internal")) { throw 'dist\Skyfold is missing: run build.ps1 first.' }
if (-not (Get-ChildItem "$here\Assets" -Filter *.png -ErrorAction SilentlyContinue)) { throw 'No icons: run packaging\msix\make-icons.py first.' }

# Staged outside the repository (like build.ps1's work folder), so a package-sized copy never
# lands in iCloud Drive or OneDrive next to the source.
$work = Join-Path $env:LOCALAPPDATA 'Skyfold-build\msix'
$stage = "$work\package"
$pri = "$work\pri"
foreach ($d in $stage, $pri) { if (Test-Path $d) { Remove-Item $d -Recurse -Force } }
New-Item -ItemType Directory -Force "$stage\Assets", "$pri\Assets" | Out-Null
Copy-Item "$app\Skyfold.exe" $stage
Copy-Item "$app\_internal" $stage -Recurse
Copy-Item "$here\Assets\*" "$stage\Assets"
Copy-Item "$here\Assets\*" "$pri\Assets"
$manifest = (Get-Content "$here\AppxManifest.xml" -Raw).Replace('{VERSION}', $version)
[IO.File]::WriteAllText("$stage\AppxManifest.xml", $manifest)  # (UTF-8 without a BOM)
[IO.File]::WriteAllText("$pri\AppxManifest.xml", $manifest)

# The resource index, so that Windows picks the icon of the right size and scale. Made from the
# icons alone: indexed in the whole package, the thousands of files in _internal would go in too.
Push-Location $pri
try {
    & $makepri createconfig /cf priconfig.xml /dq en-US /o | Out-Null
    & $makepri new /pr . /cf priconfig.xml /mn AppxManifest.xml /of resources.pri /o | Out-Null
    if ($LASTEXITCODE -ne 0) { throw "makepri failed ($LASTEXITCODE)" }
} finally { Pop-Location }
Copy-Item "$pri\resources.pri" $stage

if ($Register) {
    $name = ([xml]$manifest).Package.Identity.Name
    Get-AppxPackage $name | Remove-AppxPackage
    Add-AppxPackage -Register "$stage\AppxManifest.xml"
    Write-Output "Registered Skyfold $version from $stage"
    return
}

New-Item -ItemType Directory -Force "$root\dist" | Out-Null
& $makeappx pack /d $stage /p "$root\dist\Skyfold.msix" /o | Out-Null
if ($LASTEXITCODE -ne 0) { throw "makeappx failed ($LASTEXITCODE)" }
$mb = (Get-Item "$root\dist\Skyfold.msix").Length / 1MB
"dist\Skyfold.msix: Skyfold {0} ({1:N0} MB)" -f $version, $mb
