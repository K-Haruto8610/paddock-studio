#requires -Version 5.1
# Run the reviewed copy as the supervisor. The private directory must already exist.
# Uninstall removes only the user PATH entry. Keep all tickets, runs and evidence.
[CmdletBinding(DefaultParameterSetName = 'Install')]
param(
    [Parameter(Mandatory, ParameterSetName = 'Install')][string] $Python,
    [Parameter(Mandatory, ParameterSetName = 'Install')][string] $Codex,
    [Parameter(Mandatory, ParameterSetName = 'Install')][string] $Claude,
    [Parameter(Mandatory, ParameterSetName = 'Install')][string] $Git,
    [Parameter(Mandatory, ParameterSetName = 'Uninstall')][switch] $Uninstall
)
Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
$utf8 = [Text.UTF8Encoding]::new($false, $true)
$supervisor = Join-Path ([Environment]::GetFolderPath('LocalApplicationData')) 'PaddockSupervisor'
$bin = Join-Path $supervisor 'bin'
$scripts = Join-Path $supervisor 'scripts'

function Get-UpdatedUserPath([string] $Raw, [string] $Directory, [bool] $Remove) {
    # Expand for comparison only. Preserve unrelated spelling, order and empty entries.
    $parts = @(
        if (-not $Remove) { $Directory }
        if ($Raw.Length) {
            foreach ($part in $Raw.Split(';')) {
                $expanded = [Environment]::ExpandEnvironmentVariables($part.Trim().Trim('"'))
                if (-not $expanded.Replace('/', '\').TrimEnd('\').Equals(
                    $Directory, [StringComparison]::OrdinalIgnoreCase)) { $part }
            }
        }
    )
    return ($parts -join ';')
}

function Set-UserPath([string] $Directory, [bool] $Remove) {
    if ($Directory.Contains(';')) { throw "Invalid PATH entry: $Directory" }
    $key = [Microsoft.Win32.Registry]::CurrentUser.OpenSubKey('Environment', $true)
    try {
        $kind = $key.GetValueKind('Path')
        if ($kind -notin 'String', 'ExpandString') { throw "Unsupported user PATH type: $kind" }
        $options = [Microsoft.Win32.RegistryValueOptions]::DoNotExpandEnvironmentNames
        $raw = $key.GetValue('Path', $null, $options)
        if ($null -eq $raw) { throw 'Missing user PATH.' }
        $updated = Get-UpdatedUserPath $raw $Directory $Remove
        if ($updated -ceq $raw) { return }
        if (-not ('Paddock.EnvironmentChange' -as [type])) {
            Add-Type -Namespace Paddock -Name EnvironmentChange -MemberDefinition @'
[System.Runtime.InteropServices.DllImport("user32.dll", CharSet = System.Runtime.InteropServices.CharSet.Unicode)]
public static extern System.IntPtr SendMessageTimeout(System.IntPtr hwnd, uint msg, System.IntPtr wParam,
    string lParam, uint flags, uint timeout, out System.UIntPtr result);
'@
        }
        if ($key.GetValueKind('Path') -ne $kind -or $key.GetValue('Path', $null, $options) -cne $raw) {
            throw 'User PATH changed during installation. Run the installer again.'
        }
        $key.SetValue('Path', $updated, $kind)
    } finally {
        $key.Dispose()
    }

    # Let Explorer pick up the change. Already-running terminals keep their own PATH.
    $result = [UIntPtr]::Zero
    $sent = [Paddock.EnvironmentChange]::SendMessageTimeout(
        [IntPtr]0xffff, 0x1a, [IntPtr]::Zero, 'Environment', 2, 5000, [ref] $result)
    if ($sent -eq [IntPtr]::Zero) { throw 'User PATH was saved but the environment broadcast failed. Sign out and back in.' }
}

function Assert-PrivateDirectory([string] $Directory) {
    $item = Get-Item -LiteralPath $Directory -Force
    if (-not $item.PSIsContainer -or ($item.Attributes -band [IO.FileAttributes]::ReparsePoint)) {
        throw "Expected a real supervisor directory: $Directory"
    }
    $acl = Get-Acl -LiteralPath $Directory
    $rules = $acl.GetAccessRules($true, $true, [Security.Principal.SecurityIdentifier])
    $user = [Security.Principal.WindowsIdentity]::GetCurrent().User.Value
    if ($rules.Count -ne 2) { throw "Unexpected supervisor ACL: $Directory" }
    foreach ($sid in $user, 'S-1-5-18') {
        $matchesSid = @($rules | Where-Object {
            $_.IdentityReference.Value -eq $sid -and $_.AccessControlType -eq 'Allow' -and
            $_.FileSystemRights -eq 'FullControl' -and $_.PropagationFlags -eq 'None' -and
            $_.InheritanceFlags -eq 'ContainerInherit, ObjectInherit'
        })
        if ($matchesSid.Count -ne 1) { throw "Supervisor and SYSTEM need exclusive full control: $Directory" }
    }
}

function Get-RealExecutable([string] $File) {
    if ($File -notmatch '^[A-Za-z]:[\\/]' -or [IO.Path]::GetExtension($File) -ine '.exe') {
        throw "Expected an absolute local .exe path: $File"
    }
    $full = [IO.Path]::GetFullPath($File)
    if (-not [IO.File]::Exists($full) -or $full.StartsWith("$bin\", [StringComparison]::OrdinalIgnoreCase)) {
        throw "Missing executable or recursive launcher: $full"
    }
    return $full
}

function Read-GitOutput([string] $Arguments) {
    # Git writes UTF-8, regardless of the Windows PowerShell console code page.
    $info = [Diagnostics.ProcessStartInfo]::new($Git, $Arguments)
    $info.WorkingDirectory = [IO.Path]::GetDirectoryName($PSScriptRoot)
    $info.UseShellExecute = $false
    $info.RedirectStandardOutput = $true
    $info.StandardOutputEncoding = $utf8
    $process = [Diagnostics.Process]::Start($info)
    try {
        $output = $process.StandardOutput.ReadToEnd()
        $process.WaitForExit()
        if ($process.ExitCode -ne 0 -or -not $output) { throw "git $Arguments failed" }
        return $output.TrimEnd([char[]]"`r`n")
    } finally {
        $process.Dispose()
    }
}

function New-Launchers([string] $Stage) {
    $compiler = Join-Path ([Environment]::GetFolderPath('Windows')) 'Microsoft.NET\Framework64\v4.0.30319\csc.exe'
    [IO.File]::WriteAllText((Join-Path $Stage 'python.txt'), $Python, $utf8)
    $source = Join-Path $PSScriptRoot 'PaddockEntry.cs'
    Push-Location -LiteralPath $Stage
    try {
        & $compiler /noconfig /nologo /target:exe /optimize+ /r:System.dll '/resource:python.txt,SupervisorPython' /out:codex.exe $source
        if ($LASTEXITCODE -ne 0) { throw "C# compiler failed: $LASTEXITCODE" }
        foreach ($name in 'claude.exe', 'paddock-agent.exe') {
            Copy-Item -LiteralPath 'codex.exe' -Destination $name
        }
    } finally {
        Pop-Location
    }
}

if ($Uninstall) {
    Set-UserPath $bin $true
    return
}

Assert-PrivateDirectory $supervisor
$Python = Get-RealExecutable $Python
$Git = Get-RealExecutable $Git
$Codex = Get-RealExecutable $Codex
$Claude = Get-RealExecutable $Claude
$repo = [IO.Path]::GetDirectoryName($PSScriptRoot)
$top = Read-GitOutput 'rev-parse --show-toplevel'
if ([IO.Path]::GetFullPath($top) -ine $repo) { throw "Git worktree mismatch: $top vs $repo" }
$common = Read-GitOutput 'rev-parse --path-format=absolute --git-common-dir'
$worktrees = Read-GitOutput '-c core.quotePath=false worktree list --porcelain'
if ($worktrees -notmatch '^worktree ([^\r\n]+)') { throw 'Cannot identify the primary worktree.' }
$root = $Matches[1]
foreach ($path in $common, $root) {
    if ($path -notmatch '^[A-Za-z]:[\\/]' -or -not [IO.Directory]::Exists($path)) {
        throw "Missing or invalid Git directory: $path"
    }
}
$config = [ordered]@{
    python = $Python
    codex = $Codex
    claude = $Claude
    git = $Git
    common = [IO.Path]::GetFullPath($common)
    root = [IO.Path]::GetFullPath($root)
}

# Stage a complete set on the same volume. Touch only managed files; never mirror
# or delete the supervisor tree. Keep backups until all replacements have succeeded.
$stage = Join-Path $supervisor ('.stage-' + [Guid]::NewGuid().ToString('N'))
[void] [IO.Directory]::CreateDirectory($stage)
$files = [ordered]@{}
$changed = [Collections.Generic.Stack[string]]::new()
try {
    foreach ($name in 'start-agent.ps1', 'agent_discipline.py', 'agent-preflight.sh',
                     'pc_gate.py', 'windows_worker.py', 'pc_isolation.py') {
        [IO.File]::Copy((Join-Path $PSScriptRoot $name), (Join-Path $stage $name))
        $files[$name] = Join-Path $scripts $name
    }
    $files['config.json'] = Join-Path $supervisor 'config.json'
    [IO.File]::WriteAllText((Join-Path $stage 'config.json'), ($config | ConvertTo-Json), $utf8)
    New-Launchers $stage
    foreach ($name in 'codex.exe', 'claude.exe', 'paddock-agent.exe') {
        $files[$name] = Join-Path $bin $name
    }
    foreach ($directory in $scripts, $bin) {
        [void] [IO.Directory]::CreateDirectory($directory)
        Assert-PrivateDirectory $directory
    }

    try {
        foreach ($name in $files.Keys) {
            $source = Join-Path $stage $name
            $target = $files[$name]
            if ([IO.File]::Exists($target)) {
                if ([IO.File]::GetAttributes($target) -band [IO.FileAttributes]::ReparsePoint) {
                    throw "Refusing to replace a link: $target"
                }
                [IO.File]::Replace($source, $target, (Join-Path $stage "$name.bak"))
            } else {
                [IO.File]::Move($source, $target)
            }
            $changed.Push($name)
        }
    } catch {
        while ($changed.Count) {
            $name = $changed.Peek()
            $backup = Join-Path $stage "$name.bak"
            if ([IO.File]::Exists($backup)) {
                [IO.File]::Replace($backup, $files[$name], (Join-Path $stage $name))
            } else {
                [IO.File]::Move($files[$name], (Join-Path $stage $name))
            }
            [void] $changed.Pop()
        }
        throw
    }
    $changed.Clear()
} finally {
    # Leave backups available to the supervisor if a rollback itself failed.
    if (-not $changed.Count) {
        foreach ($file in [IO.Directory]::EnumerateFiles($stage)) { [IO.File]::Delete($file) }
        [IO.Directory]::Delete($stage)
    }
}
Set-UserPath $bin $false
