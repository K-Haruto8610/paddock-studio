# Invoke from the task worktree, using the supervisor's trusted copy of these scripts.
[CmdletBinding()]
param(
    [Parameter(Mandatory)][string] $Python,
    [Parameter(Mandatory)][string] $Ticket,
    [Parameter(Mandatory)][string] $StateDir,
    [Parameter(Mandatory)][string[]] $AgentCommand
)

$ErrorActionPreference = 'Stop'
$gate = Join-Path $PSScriptRoot 'agent_discipline.py'
# The gate runs agent-preflight.sh and checks the ticket before starting the agent.
& $Python -I -B -X utf8 $gate run --ticket $Ticket --state-dir $StateDir -- @AgentCommand
exit $LASTEXITCODE
