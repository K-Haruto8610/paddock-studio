param(
 [Parameter(Mandatory=$true)][string]$Root,
 [Parameter(Mandatory=$true)][string]$Job,
 [Parameter(Mandatory=$true)][ValidateSet("preview","install","clearance","render")][string]$Mode,
 [string]$Frames="",
 [string]$Editor="D:/Epic Games/UE_5.9/Engine/Binaries/Win64/UnrealEditor-Cmd.exe",
 [string]$Cache="D:/AS35"
)
$ErrorActionPreference="Stop"
if ($Job -notmatch '^[A-Za-z0-9_-]+$') {throw 'Invalid job'}
$Root=(Resolve-Path $Root).Path.Replace('\','/')
$project="$Root/Paddock/Paddock.uproject"
if (!(Test-Path -LiteralPath $project)) {throw 'Use a private copy of the course project'}
foreach ($f in 'temp','plates','depth','props') { New-Item -ItemType Directory -Force -Path "$Root/$f"|Out-Null }
$env:PADDOCK_BASE=$Root
$env:PADDOCK_JOB=$Job
$env:PADDOCK_OUT="$Root/plates"
$env:PADDOCK_MODE=$Mode
$env:PADDOCK_SETS=$Root
$env:PADDOCK_COURSES='hanshin-outer-1600'
$env:FILM36_FRAMES=$Frames
$env:TEMP="$Root/temp"
$env:TMP=$env:TEMP
${env:UE-LocalDataCachePath}="$Cache/DDC"
$env:UE_ZEN_DATA_PATH="$Cache/Zen"
$py=(Resolve-Path "$PSScriptRoot/plates.py").Path.Replace('\','/')
& $Editor $project -unattended -NoSound -NoSplash -NoP4 -NoLiveCoding -NoAutoReimport -NoStartupMovies -NoCrashDialog -NoMessageBox -NoAnalytics -NoLoadStartupPackages -NoRestoreOpenAssets "-abslog=$Root/$Job.log" -stdout -FullStdOutLogOutput "-ZenDataPath=$Cache/Zen" -NoShaderWorkerEngineValidation "-ExecutePythonScript=$py" *> "$Root/$Job.out"
if ($LASTEXITCODE -or !(Select-String -Path "$Root/$Job.txt" -Pattern " END " -Quiet)) {
    Get-Content "$Root/$Job.txt" -Tail 16
    throw 'UE capture failed'
}
Get-Content "$Root/$Job.txt" -Tail 4
