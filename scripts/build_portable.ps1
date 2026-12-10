param(
    [string]$OutputDirectory = 'dist',
    [switch]$InstallDependencies
)
$ErrorActionPreference = 'Stop'
$projectRoot = [System.IO.Path]::GetFullPath((Join-Path $PSScriptRoot '..'))
$projectPython = Join-Path $projectRoot '.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $projectPython)) { throw 'The project .venv is required; nothing is installed globally.' }
$buildArguments = @('-B', (Join-Path $PSScriptRoot 'build_portable.py'), '--output', $OutputDirectory)
if ($InstallDependencies) { $buildArguments += '--install-dependencies' }
& $projectPython @buildArguments
if ($LASTEXITCODE -ne 0) { throw 'Portable build failed. See the build log under .cache\portable-build.' }
