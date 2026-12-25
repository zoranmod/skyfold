# Builds the portable app into dist\Skyfold (copy that folder anywhere).
# The Python environment and build cache live in %LOCALAPPDATA%\Skyfold-build, so the
# ~800 MB of tooling never ends up in iCloud Drive / OneDrive next to the source.
param([string]$PythonExe)
$ErrorActionPreference = "Stop"
Set-Location -LiteralPath $PSScriptRoot

$work = Join-Path $env:LOCALAPPDATA "Skyfold-build"
$venv = Join-Path $work "venv"
$py = if ($PythonExe) { (Get-Item -LiteralPath $PythonExe).FullName } else { Join-Path $venv "Scripts\python.exe" }
New-Item -ItemType Directory -Force -Path $work | Out-Null
if (-not (Test-Path -LiteralPath $py)) {
    python -m venv $venv
    if ($LASTEXITCODE -ne 0) { throw "Could not create the build environment." }
    & $py -m pip install -r requirements.lock.txt
    if ($LASTEXITCODE -ne 0) { throw "Could not install the build dependencies." }
}
$running = Get-Process Skyfold -ErrorAction SilentlyContinue | Where-Object { $_.Path -eq "$PSScriptRoot\dist\Skyfold\Skyfold.exe" }
if ($running) {
    # Ask the running copy to close cleanly (finishes its current step, closes the database).
    Start-Process "$PSScriptRoot\dist\Skyfold\Skyfold.exe" -ArgumentList "--quit" -WindowStyle Hidden -Wait
    $running | Wait-Process -Timeout 20 -ErrorAction SilentlyContinue
    if (Get-Process -Id $running.Id -ErrorAction SilentlyContinue) {
        throw "Skyfold is still running. Quit it (tray icon → Quit) and run the build again."
    }
}
& $py tools_make_icon.py
if ($LASTEXITCODE -ne 0) { throw "Could not generate the icon." }
$verFile = Join-Path $work "version-info.txt"
& $py tools_version_info.py $verFile  # name, version and project page shown in the exe's Properties
if ($LASTEXITCODE -ne 0) { throw "Could not generate version information." }

# Never let PyInstaller wipe the live folder or move settings to a shared backup.
$dist = [IO.Directory]::CreateDirectory((Join-Path $PSScriptRoot "dist"))
if ($dist.Attributes -band [IO.FileAttributes]::ReparsePoint) { throw "Refusing a redirected dist folder." }
$stageName = ".skyfold-build-" + [Guid]::NewGuid().ToString("N")
$stage = Join-Path $dist.FullName $stageName
New-Item -ItemType Directory -Path $stage | Out-Null
if (Test-Path -LiteralPath (Join-Path $work "data-backup")) {
    Write-Warning "An earlier build left data-backup in $work. It has been kept there."
}

# A program folder on PATH that ships its own ICU (e.g. Poppler's icuuc.dll) would be packaged
# instead of the one Qt needs and break QtCore/QtPdf. Leave out only such folders; Windows' own
# folders and everything else on PATH stay, so the packaged files are otherwise unchanged.
$savedPath = $env:PATH
$env:PATH = ($env:PATH -split ';' | Where-Object {
    -not $_ -or $_ -like "$env:SystemRoot*" -or
    -not (Get-ChildItem -LiteralPath $_ -Filter 'icu*.dll' -ErrorAction SilentlyContinue | Select-Object -First 1)
}) -join ';'
# Python modules that are found by following imports but never run in the app. Each is only reached
# through code Skyfold doesn't use: building packages (setuptools, pulled in by cffi's compiler
# helpers), Python's interactive help (pydoc), pywin32's MFC dialogs (win32ui with its 5.7 MB
# mfc140u.dll, pulled in by win32com's type-library tools), pydantic's version-1 layer and mypy plugin
# (pyicloud uses version 2), and the pure-Python stand-ins for decimal and datetime (the compiled
# ones are packaged). tests\test_build_trim.py imports the whole app with these blocked.
$exclude = @("PIL", "pytest", "setuptools", "pkg_resources", "_distutils_hack", "pydoc", "pydoc_data",
             "win32ui", "pywin", "pydantic.v1", "pydantic.mypy", "_pydecimal", "_pydatetime")
$excludeArgs = $exclude | ForEach-Object { "--exclude-module"; $_ }
# --noupx: PyInstaller packs the DLLs with UPX by itself when it finds one on PATH, and packed files
# are what antivirus programs distrust most. The files stay as their makers built them.
try {
    # The browser extension goes in unpacked: Settings > Bookmarks hands it out to Edge and Chrome,
    # and the copy signed by Mozilla (extension\signed) to Firefox.
    & $py (Join-Path $PSScriptRoot "extension\build.py") | Out-Null
    if ($LASTEXITCODE -ne 0) { throw "The browser extension could not be built. The previous build is unchanged." }
    & $py -m PyInstaller --noconfirm --clean --windowed --onedir --noupx --name Skyfold `
    --icon "$PSScriptRoot\skyfold.ico" --version-file $verFile --collect-submodules pyicloud --collect-data pyicloud `
    --collect-data fido2 --collect-data certifi --collect-data tzdata `
    --add-data "$PSScriptRoot\skyfold\ui\sky-tokens.json;skyfold\ui" `
    --add-data "$PSScriptRoot\skyfold\ui\fonts;skyfold\ui\fonts" `
    --add-data "$PSScriptRoot\dist\extension\chrome;extension\chrome" `
    --add-data "$PSScriptRoot\extension\signed\skyfold-safari-bookmarks.xpi;extension\signed" `
    @excludeArgs `
    --distpath $stage --workpath (Join-Path $work "build") --specpath $work "$PSScriptRoot\run.py"
    if ($LASTEXITCODE -ne 0) { throw "PyInstaller failed. The previous build is unchanged." }
} finally {
    $env:PATH = $savedPath
}

# PyInstaller only warns in its debug log when it leaves the Qt plug-ins out (e.g. when Windows shows
# this Python environment under a redirected AppData folder). Such a package can't open a window.
if (-not (Test-Path -LiteralPath (Join-Path $stage "Skyfold\_internal\PySide6\plugins\platforms\qwindows.dll"))) {
    throw "The Qt window plug-in is missing from the package. The previous build is unchanged."
}

# Trim what the app never loads (checked against the DLLs a running Skyfold has loaded).
$in = Join-Path $stage "Skyfold\_internal"
$drop = @(
    # Qt parts a tray app never uses. Qt6Pdf stays: notes render PDF pages to images.
    "PySide6\opengl32sw.dll", "PySide6\Qt6Quick.dll", "PySide6\Qt6Qml.dll", "PySide6\Qt6QmlModels.dll",
    "PySide6\Qt6QmlMeta.dll", "PySide6\Qt6QmlWorkerScript.dll", "PySide6\Qt6VirtualKeyboard.dll",
    "PySide6\translations", "PySide6\plugins\platforminputcontexts",
    "PySide6\Qt6OpenGL.dll",  # nothing packaged links to it
    # QtNetwork only carries the single-instance pipe (QLocalServer): no TLS, no network status. Without
    # the TLS plug-ins, no OpenSSL copy is picked up from whatever program happens to be on PATH either.
    "PySide6\plugins\tls", "PySide6\plugins\networkinformation", "libcrypto-3-x64.dll", "libssl-3-x64.dll",
    "PySide6\plugins\generic",  # touch input sent over the network (TUIO)
    "PySide6\plugins\platforms\qdirect2d.dll", "PySide6\plugins\platforms\qminimal.dll",  # qwindows is used
    # Second and third copies of Microsoft's C++ runtime. Windows loads a DLL of a given name once:
    # python312.dll brings _internal\VCRUNTIME140*.dll, and shiboken6 (always imported before PySide6)
    # brings shiboken6\MSVCP140.dll, so these copies are never the ones loaded.
    "PySide6\MSVCP140.dll", "PySide6\VCRUNTIME140.dll", "PySide6\VCRUNTIME140_1.dll",
    "shiboken6\VCRUNTIME140.dll", "shiboken6\VCRUNTIME140_1.dll",
    # The C runtime for Windows 7 and 8, copied from some program on PATH. Windows 10 and later (all
    # that Qt 6 runs on) have it built in and keep it up to date.
    "ucrtbase.dll", "api-ms-win-*.dll"
)
foreach ($d in $drop) {
    $parent = Split-Path (Join-Path $in $d) -Parent
    $leaf = Split-Path $d -Leaf
    if (-not (Test-Path -LiteralPath $parent)) { continue }
    foreach ($item in (Get-ChildItem -LiteralPath $parent -Filter $leaf -Force)) {
        if (-not $item.FullName.StartsWith("$in\", [StringComparison]::OrdinalIgnoreCase) -or
            ($item.Attributes -band [IO.FileAttributes]::ReparsePoint)) { throw "Unexpected build path." }
        Remove-Item -LiteralPath $item.FullName -Recurse -Force
    }
}
$mb = (Get-ChildItem -LiteralPath "$stage\Skyfold" -Recurse -File | Measure-Object Length -Sum).Sum / 1MB
& $py tools_finish_build.py $stageName
if ($LASTEXITCODE -ne 0) { throw "Could not install the completed build. Check $stage." }
"Done: dist\Skyfold ({0:N0} MB)" -f $mb
