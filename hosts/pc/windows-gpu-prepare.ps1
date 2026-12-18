# Windows-side primitive for the pc-win GPU shutdown coordinator.
# Run with Windows PowerShell as an administrator. This script never shuts
# Windows down and never uninstalls drivers. The transport is separate.
[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)] [string] $GpuInstanceId,
    [Parameter(Mandatory = $true)] [string] $ConsoleInstanceId
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

function Get-DisplayDevice([string] $InstanceId) {
    # Match the full instance ID literally; never give a wildcard to a PnP cmdlet.
    $matches = @(Get-CimInstance -ClassName Win32_PnPEntity -Filter "PNPClass='Display'" |
        Where-Object { $_.PNPDeviceID -ieq $InstanceId })
    if ($matches.Count -ne 1 -or $null -eq $matches[0].ConfigManagerErrorCode) {
        throw 'Expected exactly one enumerated display adapter with a known PnP state.'
    }
    $matches[0]
}

try {
    $identity = [Security.Principal.WindowsIdentity]::GetCurrent()
    $principal = [Security.Principal.WindowsPrincipal]::new($identity)
    if (-not $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
        throw 'Administrator privileges are required.'
    }
    $idPattern = '^PCI\\[A-Z0-9_&]+\\[A-Z0-9_&]+$'
    if ($GpuInstanceId -notmatch $idPattern -or
        $GpuInstanceId -notmatch '^PCI\\VEN_1002&DEV_747E(?:&|\\)' -or
        $ConsoleInstanceId -notmatch $idPattern -or
        $ConsoleInstanceId -notmatch '^PCI\\VEN_1234&DEV_1111(?:&|\\)' -or
        $GpuInstanceId -ieq $ConsoleInstanceId) {
        throw 'Expected exact, distinct PCI instance IDs for the RX 7800 XT and virtual console.'
    }

    $gpu = Get-DisplayDevice $GpuInstanceId
    $console = Get-DisplayDevice $ConsoleInstanceId
    if ($console.ConfigManagerErrorCode -ne 0) {
        throw 'Virtual console adapter is not healthy; GPU left unchanged.'
    }
    if ($gpu.ConfigManagerErrorCode -ne 0 -and $gpu.ConfigManagerErrorCode -ne 22) {
        throw 'RX 7800 XT has an unexpected PnP state; GPU left unchanged.'
    }
    if ($gpu.ConfigManagerErrorCode -eq 0) {
        Disable-PnpDevice -InstanceId $GpuInstanceId -Confirm:$false -ErrorAction Stop | Out-Null
    }
    # A successful cmdlet return is not evidence that the driver is disabled
    # now. Code 22 means disabled; requiring a restart is not success.
    $deadline = [Diagnostics.Stopwatch]::StartNew()
    do {
        $gpu = Get-DisplayDevice $GpuInstanceId
        if ($gpu.ConfigManagerErrorCode -eq 22) { break }
        if ($gpu.ConfigManagerErrorCode -ne 0) { throw 'Unexpected PnP state after disable.' }
        Start-Sleep -Milliseconds 250
    } while ($deadline.Elapsed.TotalSeconds -lt 10)
    $console = Get-DisplayDevice $ConsoleInstanceId
    $gpuStatus = (Get-PnpDeviceProperty -InstanceId $GpuInstanceId `
        -KeyName 'DEVPKEY_Device_DevNodeStatus' -ErrorAction Stop).Data
    # cfg.h: DN_STARTED (0x8) | DN_NEED_RESTART (0x100).
    if ($null -eq $gpuStatus -or ([uint32]$gpuStatus -band 0x108) -ne 0 -or
        $gpu.ConfigManagerErrorCode -ne 22 -or $console.ConfigManagerErrorCode -ne 0) {
        throw 'GPU disable or virtual console state was not verified; do not shut down automatically.'
    }
    [pscustomobject]@{ version = 1; status = 'gpu-disabled'; gpuCode = 22; consoleCode = 0 } |
        ConvertTo-Json -Compress
    exit 0
} catch {
    # Do not automatically re-enable: the actual PnP state may have changed.
    [Console]::Error.WriteLine($_.Exception.Message)
    [pscustomobject]@{ version = 1; status = 'prepare-failed' } | ConvertTo-Json -Compress
    exit 1
}
