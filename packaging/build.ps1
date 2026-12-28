# Builds dist\AcoustiCurve-<version>-win64.zip. Needs Windows and uv; run it from anywhere.
$ErrorActionPreference = 'Stop'

function Invoke-Uv {
    & uv @args
    if ($LASTEXITCODE -ne 0) { throw "uv $args failed with exit code $LASTEXITCODE" }
}

Push-Location (Split-Path $PSScriptRoot)
try {
    Invoke-Uv sync --locked
    $qml = Get-ChildItem src\acousticurve\ui\qml\*.qml
    Invoke-Uv run --locked pyside6-qmllint --max-warnings 0 -i src\acousticurve\ui\qml\qmldir @qml
    Invoke-Uv run --locked pytest
    Invoke-Uv run --locked pyinstaller --noconfirm --clean packaging\acousticurve.spec
    Invoke-Uv run --locked python packaging\finish.py dist\AcoustiCurve

    $version = Invoke-Uv version --short
    $zip = Join-Path $PWD "dist\AcoustiCurve-$version-win64.zip"
    if (Test-Path $zip) { Remove-Item $zip }
    Add-Type -AssemblyName System.IO.Compression.FileSystem
    [IO.Compression.ZipFile]::CreateFromDirectory(
        (Join-Path $PWD 'dist\AcoustiCurve'), $zip, 'Optimal', $true)
    Write-Host "Built $zip"
}
finally {
    Pop-Location
}
