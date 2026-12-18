# One-time attended install on pc-win, after trusted Sunshine and vioserial installation.
[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)] [string] $GpuInstanceId,
    [Parameter(Mandatory = $true)] [string] $ConsoleInstanceId
)
Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
$principal = [Security.Principal.WindowsPrincipal]::new([Security.Principal.WindowsIdentity]::GetCurrent())
if (-not $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) { throw 'Administrator required.' }
$pattern = '^PCI\\[A-Z0-9_&]+\\[A-Z0-9_&]+$'
if ($GpuInstanceId -notmatch $pattern -or $GpuInstanceId -notmatch '^PCI\\VEN_1002&DEV_747E(?:&|\\)' -or
    $ConsoleInstanceId -notmatch $pattern -or $ConsoleInstanceId -notmatch '^PCI\\VEN_1234&DEV_1111(?:&|\\)') {
    throw 'Unexpected GPU or console instance ID.'
}
$task = 'KekeVPC'
$root = Join-Path $env:ProgramData $task
if ((Test-Path -LiteralPath $root) -or (Get-ScheduledTask -TaskName $task -ErrorAction SilentlyContinue)) {
    throw 'Prior install or staging directory detected; do not overwrite.'
}
$svc = Get-CimInstance -ClassName Win32_Service -Filter "Name='SunshineService'"
if ($null -eq $svc -or $svc.StartName -ne 'LocalSystem' -or $svc.StartMode -ne 'Manual' -or $svc.State -ne 'Stopped') {
    throw 'SunshineService must be official, LocalSystem, Manual startup, and Stopped before installation.'
}
$files = @('windows-vpc-agent.ps1', 'windows-gpu-prepare.ps1')
foreach ($file in $files) {
    if (-not (Test-Path -LiteralPath (Join-Path $PSScriptRoot $file) -PathType Leaf)) { throw "Missing $file." }
}
$null = New-Item -ItemType Directory -Path $root
& "$env:SystemRoot\System32\icacls.exe" $root /inheritance:r /grant:r '*S-1-5-18:(OI)(CI)F' '*S-1-5-32-544:(OI)(CI)F' | Out-Null
if ($LASTEXITCODE -ne 0) { throw 'Failed to restrict the install directory; no privileged task created.' }
foreach ($file in $files) { Copy-Item -LiteralPath (Join-Path $PSScriptRoot $file) -Destination $root }
[ordered]@{ gpuInstanceId = $GpuInstanceId; consoleInstanceId = $ConsoleInstanceId } |
    ConvertTo-Json -Compress | Set-Content -LiteralPath (Join-Path $root 'config.json') -Encoding ASCII
$script = Join-Path $root 'windows-vpc-agent.ps1'
$argsLine = '-NoProfile -NonInteractive -File "' + $script + '"'
$action = New-ScheduledTaskAction -Execute "$PSHOME\powershell.exe" -Argument $argsLine
$trigger = New-ScheduledTaskTrigger -AtStartup
$identity = New-ScheduledTaskPrincipal -UserId 'SYSTEM' -LogonType ServiceAccount -RunLevel Highest
$settings = New-ScheduledTaskSettingsSet -ExecutionTimeLimit ([TimeSpan]::Zero) -MultipleInstances IgnoreNew
Register-ScheduledTask -TaskName $task -Action $action -Trigger $trigger -Principal $identity -Settings $settings | Out-Null
# Do not start a privileged task automatically during installation. The next
# controlled Windows boot will run it independently of interactive login.
Write-Output 'KekeVPC startup task registered; no device, power, or Sunshine action sent.'
