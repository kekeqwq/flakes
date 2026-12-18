# Run at startup as SYSTEM (not an interactive shell). No network listener.
# This is the guest endpoint of the single pc-win virtio-serial channel.
[CmdletBinding()]
param()
Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
$root = Join-Path $env:ProgramData 'KekeVPC'
$config = Get-Content -LiteralPath (Join-Path $root 'config.json') -Raw | ConvertFrom-Json
$gpu = [string]$config.gpuInstanceId
$vga = [string]$config.consoleInstanceId
$pattern = '^PCI\\[A-Z0-9_&]+\\[A-Z0-9_&]+$'
if ($gpu -notmatch $pattern -or $gpu -notmatch '^PCI\\VEN_1002&DEV_747E(?:&|\\)' -or
    $vga -notmatch $pattern -or $vga -notmatch '^PCI\\VEN_1234&DEV_1111(?:&|\\)') {
    throw 'Invalid pinned GPU/VGA instance IDs.'
}
if (-not [Security.Principal.WindowsIdentity]::GetCurrent().IsSystem) {
    throw 'VPC agent must run as LocalSystem.'
}
$prepareScript = Join-Path $root 'windows-gpu-prepare.ps1'
$serviceName = 'SunshineService'
$port = '\\.\Global\org.keke.vpc.control.1'
$prepared = $null
$committed = $false

Add-Type -TypeDefinition @'
using System.Runtime.InteropServices;
using Microsoft.Win32.SafeHandles;
public static class VpcVirtio {
    [DllImport("kernel32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
    public static extern SafeFileHandle CreateFile(string path, uint access, uint share,
        System.IntPtr security, uint disposition, uint flags, System.IntPtr templateFile);
}
'@

function Get-Code([string] $InstanceId) {
    $dev = @(Get-CimInstance -ClassName Win32_PnPEntity -Filter "PNPClass='Display'" |
        Where-Object { $_.PNPDeviceID -ieq $InstanceId })
    if ($dev.Count -ne 1 -or $null -eq $dev[0].ConfigManagerErrorCode) { throw 'Missing pinned display adapter.' }
    [int]$dev[0].ConfigManagerErrorCode
}

function Set-Sunshine([bool] $On) {
    $svc = Get-Service -Name $serviceName
    if ($On) {
        Start-Service -InputObject $svc
        $goal = [ServiceProcess.ServiceControllerStatus]::Running
    } else {
        Stop-Service -InputObject $svc
        $goal = [ServiceProcess.ServiceControllerStatus]::Stopped
    }
    $svc.WaitForStatus($goal, [TimeSpan]::FromSeconds(10))
}

function Assert-Prepared {
    $flags = (Get-PnpDeviceProperty -InstanceId $gpu -KeyName 'DEVPKEY_Device_DevNodeStatus').Data
    if ((Get-Code $gpu) -ne 22 -or $null -eq $flags -or ([uint32]$flags -band 0x108) -ne 0 -or
        (Get-Code $vga) -ne 0 -or (Get-Service $serviceName).Status -ne 'Stopped') {
        throw 'GPU disabled, virtual VGA and Sunshine stopped state were not jointly verified.'
    }
}

while (-not $committed) {
    $stream = $null
    $handle = $null
    try {
        # GENERIC_READ|GENERIC_WRITE, OPEN_EXISTING, FILE_FLAG_OVERLAPPED.
        $handle = [VpcVirtio]::CreateFile($port, 3221225472, 0, [IntPtr]::Zero, 3, 0x40000000, [IntPtr]::Zero)
        if ($handle.IsInvalid) { throw 'VirtIO control port unavailable.' }
        $stream = [IO.FileStream]::new($handle, [IO.FileAccess]::ReadWrite, 1, $true)
        while (-not $committed) {
            $line = [Text.StringBuilder]::new()
            while ($true) {
                $b = $stream.ReadByte()
                if ($b -lt 0) { throw 'Host control channel disconnected.' }
                if ($b -eq 10) { break }
                if ($b -lt 32 -or $b -gt 126 -or $line.Length -ge 1024) { throw 'Invalid control frame.' }
                [void]$line.Append([char]$b)
            }
            $request = $line.ToString() | ConvertFrom-Json
            if ($request.version -ne 1 -or $request.id -cnotmatch '^[0-9a-f]{32}$' -or
                @($request.PSObject.Properties).Count -ne 3) { throw 'Invalid control request.' }
            $status = 'failed'
            try {
                switch -CaseSensitive ($request.action) {
                    'ready' {
                        if ((Get-Code $vga) -ne 0 -or (Get-Code $gpu) -notin @(0,22)) { throw 'Windows adapters not ready.' }
                        $svc = Get-CimInstance -ClassName Win32_Service -Filter "Name='SunshineService'"
                        if ($null -eq $svc -or $svc.StartName -ne 'LocalSystem' -or $svc.StartMode -ne 'Manual' -or $svc.State -ne 'Stopped') {
                            throw 'Sunshine must be Manual and Stopped before GPU/stream startup.'
                        }
                        $status = 'ready'
                    }
                    'start' {
                        if ($null -ne $prepared -or (Get-Code $vga) -ne 0 -or (Get-Service $serviceName).Status -ne 'Stopped') {
                            throw 'Startup not authorized in the current state.'
                        }
                        $code = Get-Code $gpu
                        if ($code -eq 22) { Enable-PnpDevice -InstanceId $gpu -Confirm:$false -ErrorAction Stop | Out-Null }
                        elseif ($code -ne 0) { throw 'Unexpected GPU state.' }
                        $timer = [Diagnostics.Stopwatch]::StartNew()
                        while ((Get-Code $gpu) -ne 0 -and $timer.Elapsed.TotalSeconds -lt 10) { Start-Sleep -Milliseconds 250 }
                        if ((Get-Code $gpu) -ne 0) { throw 'AMD GPU did not start.' }
                        $flags = (Get-PnpDeviceProperty -InstanceId $gpu -KeyName 'DEVPKEY_Device_DevNodeStatus').Data
                        if ($null -eq $flags -or ([uint32]$flags -band 0x108) -ne 8) { throw 'AMD GPU startup needs a restart or is unverified.' }
                        Set-Sunshine $true
                        $status = 'stream-started'
                    }
                    'prepare' {
                        if ($null -ne $prepared) { throw 'Prepare already attempted on this channel.' }
                        Set-Sunshine $false
                        $null = & "$PSHOME\powershell.exe" -NoProfile -NonInteractive -File $prepareScript -GpuInstanceId $gpu -ConsoleInstanceId $vga
                        if ($LASTEXITCODE -ne 0) { throw 'GPU prepare helper failed.' }
                        Assert-Prepared
                        $prepared = @{ id = [string]$request.id; timer = [Diagnostics.Stopwatch]::StartNew() }
                        $status = 'gpu-disabled'
                    }
                    'shutdown' {
                        if ($null -eq $prepared -or $prepared.id -cne $request.id -or $prepared.timer.Elapsed.TotalSeconds -gt 45) {
                            throw 'No matching, fresh GPU prepare receipt.'
                        }
                        Assert-Prepared
                        $committed = $true
                        # /t 0 without /f does not request forced app termination.
                        & "$env:SystemRoot\System32\shutdown.exe" /s /t 0 | Out-Null
                        if ($LASTEXITCODE -ne 0) { throw 'Windows refused normal shutdown.' }
                        $status = 'shutdown-requested'
                    }
                }
            } catch { Write-Warning $_.Exception.Message }
            $reply = [ordered]@{ version = 1; id = [string]$request.id; status = $status } | ConvertTo-Json -Compress
            $bytes = [Text.Encoding]::ASCII.GetBytes($reply + "`n")
            $stream.Write($bytes, 0, $bytes.Length)
            $stream.Flush()
        }
    } catch {
        # Not present in VGA-only mode; retry the port without touching devices.
    } finally {
        $prepared = $null
        if ($null -ne $stream) { $stream.Dispose() }
        elseif ($null -ne $handle) { $handle.Dispose() }
    }
    if (-not $committed) { Start-Sleep -Seconds 2 }
}
