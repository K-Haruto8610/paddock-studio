param(
    [Parameter(Mandatory=$true)][string]$Root,
    [Parameter(Mandatory=$true)][string]$Sets,
    [string]$Editor = "D:/Epic Games/UE_5.9/Engine/Binaries/Win64/UnrealEditor-Cmd.exe",
    [string]$Job = "transfer",
    [string]$Courses = "",
    [ValidateSet("build","review")][string]$Mode = "build",
    [string]$Output = "renders",
    [ValidateRange(1,3)][int]$Scale = 2,
    [string]$ProjectPath = ""
)
$ErrorActionPreference="Stop"
$root = [IO.Path]::GetFullPath($Root).Replace('\','/')
$project = "$root/Paddock"
if ($ProjectPath) { $project = [IO.Path]::GetFullPath($ProjectPath).Replace('\','/') }
if ($Job -notmatch '^[A-Za-z0-9_-]+$') { throw "Invalid job" }
$ids = @($Courses -split '\s+' | Where-Object { $_ })
if (!$ids.Count) {
    $ids = @(Get-ChildItem -LiteralPath $Sets -Directory | Where-Object {
        Test-Path -LiteralPath (Join-Path $_.FullName 'set.json')
    } | Sort-Object -Property Name | ForEach-Object { $_.Name })
    if ($ids.Count -ne 17) { throw "Supply 17 sets or choose explicit course IDs" }
}
foreach ($id in $ids) {
    if ($id -notmatch '^[a-z]+-(outer|turf|dirt)-[0-9]{4}$') { throw "Invalid course ID $id" }
}
# The importer retains transient geometry until the editor process exits.
$limit = if ($Mode -eq "build") { 2 } else { 4 }
if ($ids.Count -gt $limit) {
    for ($i=0; $i -lt $ids.Count; $i += $limit) {
        $slice=$ids[$i..([Math]::Min($ids.Count-1,$i+$limit-1))] -join ' '
        & $PSCommandPath -Root $Root -Sets $Sets -Editor $Editor -Job "${Job}_$i" -Courses $slice -Mode $Mode -Output $Output -Scale $Scale -ProjectPath $ProjectPath
    }
    return
}
$Courses=$ids -join ' '
foreach ($path in @("$project/Content", "$project/Config", "$root/export", "$root/$Output", "$root/Temp")) {
    New-Item -Force -ItemType Directory -Path $path | Out-Null
}
if (!(Test-Path "$project/Paddock.uproject")) {
    Copy-Item "$PSScriptRoot/Paddock.uproject" "$project/Paddock.uproject"
    Copy-Item "$PSScriptRoot/DefaultEngine.ini" "$project/Config/DefaultEngine.ini"
}
$env:PADDOCK_BASE = $root
$env:PADDOCK_SETS = (Resolve-Path $Sets).Path
$env:PADDOCK_COURSES = $Courses
$env:PADDOCK_JOB = $Job
$env:PADDOCK_MODE = $Mode
$env:PADDOCK_OUT = "$root/$Output"
${env:UE-LocalDataCachePath}="$root/DDC"
$env:UE_ZEN_DATA_PATH="$root/Zen"
$env:AS35_SS = "$Scale"
$env:TEMP = "$root/Temp"
$env:TMP = "$root/Temp"
$Py = (Resolve-Path "$PSScriptRoot/transfer.py").Path.Replace('\','/')
$opts = @("$project/Paddock.uproject","-unattended","-NoSound","-NoSplash","-NoP4","-NoLiveCoding",
          "-NoAutoReimport","-NoStartupMovies","-NoCrashDialog","-NoMessageBox","-NoAnalytics",
          "-NoLoadStartupPackages","-NoRestoreOpenAssets","-abslog=$root/$Job.log","-stdout",
          "-FullStdOutLogOutput","-ZenDataPath=$root/Zen","-NoShaderWorkerEngineValidation",
          "-ExecutePythonScript=$Py")
& $Editor @opts *> "$root/$Job.out"
$code=$LASTEXITCODE
Get-Content "$root/$Job.out" -Tail 6
if ($code -ne 0) { throw "UE exited with $code" }
if (!(Select-String -Path "$root/$job.txt" -Pattern " END $($ids.Count)$" -Quiet)) { throw "Incomplete $job" }
