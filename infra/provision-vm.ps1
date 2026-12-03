#Requires -RunAsAdministrator
#Requires -Version 5.1
<#
.SYNOPSIS
Provisions a hios lab Hyper-V VM (Generation 2, static RAM, OS + swap + seed disks),
hot-adds the bridged management NIC after bootstrap, and cleans the seed by default.

.DESCRIPTION
Idempotent: existing disks and VMs are reused, never overwritten. Every mutation is
guarded and logged to infra/logs. The cloud-image path is prompted, the VM name is
the next free hios-u2604-aNN, and an external vSwitch with a default route is reused
(or created if none qualifies).

Disk layout: the OS disk is DYNAMIC (space-efficient on a laptop SSD) resized to
64 GB; the guest grows the filesystem via cloud-init growpart. The swap disk is
FIXED 4 GB so the guest can discover it by exact byte size. The seed is the small
FAT VHDX labelled CIDATA built by build-seed.ps1.

Management NIC: added AFTER the guest reports PLATFORM BOOTSTRAP OK, so cloud-init's
generated netplan (written once at first boot) never sees the second interface and
no config merge is involved. The NIC carries the static MAC the seed's netplan
drop-in matches. Gen2 VMs support NIC hot-add; if the hot-add is refused the script
stops the VM, adds the NIC, and restarts it.

Bootstrap confirmation: SSH targets are REFRESHED on every poll (KVP IPs arrive only
after linux-cloud-tools installs; the tailnet IP appears once tailscaled joins; the
MagicDNS name is a bonus). Progress is logged every 60 s so a long wait is visible.

Seed cleanup (default): after bootstrap is confirmed AND the guest has the
cloud-init disable file (written by the bootstrap at the end of first boot), the VM
is stopped, the seed disk detached, the VHDX deleted, and the VM restarted. The
disable file is what makes removal safe; without it the step refuses and keeps the
seed. Pass -KeepSeed to retain the seed for debugging.

.NOTES
Clearing the NTFS sparse flag does not convert a dynamic VHDX to fixed; it only
prevents sparse-allocation issues. NTFS compression on the target folder is
unsupported for VHDX and is removed if detected.

.EXAMPLE
.\provision-vm.ps1 -DryRun
.EXAMPLE
.\provision-vm.ps1 -VMName hios-u2604-a02 -SwitchName 'RM-VS001'
.EXAMPLE
.\provision-vm.ps1 -VMName hios-u2604-a02 -KeepSeed   # retain the seed for debugging
#>
[CmdletBinding()]
param(
    [string]$VMName = '',
    [string]$SourceVhdx = '',
    [string]$VhdDir = '',
    [string]$VMPath = '',
    [string]$SeedVhdx = '',
    [string]$SwitchName = '',
    [int]$MemoryGB = 8,
    [int]$CpuCount = 4,
    [int]$OsDiskGB = 64,
    [int]$SwapDiskGB = 4,
    [int]$IpWaitSeconds = 180,
    [int]$BootstrapWaitSeconds = 1500,
    [string]$NewSwitchName = 'hios-external',
    [switch]$SkipMgmtNic,
    [switch]$KeepSeed,
    [switch]$Yes,
    [switch]$NoStart,
    [switch]$DryRun
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

function Write-Step { param([string]$m) Write-Host "`n== $m ==" -ForegroundColor Cyan }
function Write-Note { param([string]$m) Write-Host "   $m" -ForegroundColor Gray }
function Fail       { param([string]$m) throw "PROVISION FAILED: $m" }

function Get-NextVmName {
    param([string]$Prefix = 'hios-u2604-')
    $existing = @(Get-VM -ErrorAction SilentlyContinue | ForEach-Object { $_.Name })
    foreach ($code in 97..122) {
        $letter = [char]$code
        foreach ($n in 1..99) {
            $candidate = '{0}{1}{2:d2}' -f $Prefix, $letter, $n
            if ($existing -notcontains $candidate) { return $candidate }
        }
    }
    Fail 'No free VM name in the hios-u2604-a01..z99 range.'
}

function Test-SwitchHasRoute {
    param($Switch)
    $alias = 'vEthernet ({0})' -f $Switch.Name
    $adapter = Get-NetAdapter -Name $alias -ErrorAction SilentlyContinue
    if ($adapter -and $adapter.Status -eq 'Up') {
        $cfg = Get-NetIPConfiguration -InterfaceAlias $alias -ErrorAction SilentlyContinue
        if ($cfg -and $cfg.IPv4DefaultGateway) { return $true }
    }
    $phys = @(Get-NetAdapter -ErrorAction SilentlyContinue |
        Where-Object { $_.InterfaceDescription -eq $Switch.NetAdapterInterfaceDescription -and $_.Status -eq 'Up' })
    foreach ($p in $phys) {
        $cfg = Get-NetIPConfiguration -InterfaceAlias $p.Name -ErrorAction SilentlyContinue
        if ($cfg -and $cfg.IPv4DefaultGateway) { return $true }
    }
    return $false
}

function Get-SeedNetplanValues {
    # The seed VHDX holds the substituted netplan drop-in; read MAC/IP back from it
    # so provisioning never re-derives them independently.
    param([string]$SeedPath)
    Mount-VHD -Path $SeedPath -ReadOnly
    try {
        $diskNumber = (Get-VHD -Path $SeedPath).DiskNumber
        $part = Get-Partition -DiskNumber $diskNumber -PartitionNumber 1
        $dl = $part.DriveLetter
        if (-not $dl -or [int][char]$dl -eq 0) {
            Add-PartitionAccessPath -DiskNumber $diskNumber -PartitionNumber 1 -AssignDriveLetter
            Start-Sleep -Seconds 1
            $part = Get-Partition -DiskNumber $diskNumber -PartitionNumber 1
            $dl = $part.DriveLetter
        }
        $ud = [System.IO.File]::ReadAllText(('{0}:\user-data' -f $dl))
        $mac = [regex]::Match($ud, '(?m)^\s*macaddress:\s*([0-9a-f:]{17})\s*$').Groups[1].Value
        $addr = [regex]::Match($ud, '(?m)^\s*-\s*(\d{1,3}(?:\.\d{1,3}){3})/(\d{1,2})\s*$')
        if ([string]::IsNullOrWhiteSpace($mac) -or -not $addr.Success) {
            Fail 'Seed user-data has no substituted netplan drop-in (rebuild the seed).'
        }
        return [pscustomobject]@{ Mac = $mac; Ip = $addr.Groups[1].Value; Prefix = $addr.Groups[2].Value }
    }
    finally {
        Dismount-VHD -Path $SeedPath
    }
}

function Get-TailnetPeerIp {
    # Bounded to 5 s: a busy tailscaled must never freeze the polling loop.
    param([string]$Name)
    $ts = Get-Command tailscale -ErrorAction SilentlyContinue
    if (-not $ts) { return $null }
    $psi = New-Object System.Diagnostics.ProcessStartInfo
    $psi.FileName = $ts.Source
    $psi.Arguments = 'status --json'
    $psi.RedirectStandardOutput = $true
    $psi.UseShellExecute = $false
    $psi.CreateNoWindow = $true
    $proc = $null
    try {
        $proc = [System.Diagnostics.Process]::Start($psi)
        if (-not $proc.WaitForExit(5000)) {
            try { $proc.Kill() } catch { }
            return $null
        }
        $raw = $proc.StandardOutput.ReadToEnd()
    } catch {
        return $null
    } finally {
        if ($proc) { $proc.Dispose() }
    }
    try { $json = $raw | ConvertFrom-Json } catch { return $null }
    foreach ($prop in $json.Peer.PSObject.Properties) {
        $peer = $prop.Value
        if ($peer.HostName -eq $Name -or $peer.DNSName -like "$Name.*") {
            if ($peer.TailscaleIPs -and $peer.TailscaleIPs.Count -gt 0) { return $peer.TailscaleIPs[0] }
        }
    }
    return $null
}
function Get-GuestTargets {
    # Refreshed on EVERY poll: KVP IPs arrive only after linux-cloud-tools install;
    # the tailnet IP appears once tailscaled joins; the MagicDNS name is a bonus.
    param([string]$TargetVMName)
    $targets = @()
    $targets += @(Get-VMNetworkAdapter -VMName $TargetVMName -ErrorAction SilentlyContinue |
        ForEach-Object { $_.IPAddresses } | Where-Object { $_ -match '^\d{1,3}(\.\d{1,3}){3}$' })
    $tsIp = Get-TailnetPeerIp -Name $TargetVMName
    if ($tsIp) { $targets += $tsIp }
    $targets += $TargetVMName
    return @($targets | Where-Object { -not [string]::IsNullOrWhiteSpace($_) } | Select-Object -Unique)
}

function Test-BootstrapMarker {
    param([string[]]$Targets)
    foreach ($t in $Targets) {
        if ([string]::IsNullOrWhiteSpace($t)) { continue }
        $prevEap = $ErrorActionPreference
        $ErrorActionPreference = 'Continue'
        try {
            & ssh -o BatchMode=yes -o ConnectTimeout=5 -o StrictHostKeyChecking=accept-new "hios@$t" 'grep -q "PLATFORM BOOTSTRAP OK" /var/log/lab-bootstrap.log' 2>$null | Out-Null
        } finally {
            $ErrorActionPreference = $prevEap
        }
        if ($LASTEXITCODE -eq 0) { return $t }
    }
    return $null
}

$logDir = Join-Path $PSScriptRoot 'logs'
if (-not (Test-Path -LiteralPath $logDir)) { New-Item -ItemType Directory -Path $logDir -Force | Out-Null }
$logPath = Join-Path $logDir ('provision-{0}.log' -f (Get-Date -Format 'yyyyMMdd-HHmmss'))
try { Start-Transcript -Path $logPath | Out-Null } catch { Write-Warning "Transcript not started: $_" }

try {
    Write-Step '1/10 Preflight'
    if (-not (Get-Command Get-VM -ErrorAction SilentlyContinue)) { Fail 'Hyper-V PowerShell module not available.' }
    $vmHostCfg = Get-VMHost
    if ([string]::IsNullOrWhiteSpace($VhdDir)) { $VhdDir = $vmHostCfg.VirtualHardDiskPath }
    if ([string]::IsNullOrWhiteSpace($VMPath)) { $VMPath = $vmHostCfg.VirtualMachinePath }
    if ([string]::IsNullOrWhiteSpace($VMName)) { $VMName = Get-NextVmName }
    if ($VMName -notmatch '^hios-u2604-[a-z][0-9]{2}$') { Fail "VMName '$VMName' does not match hios-u2604-a01 style." }
    if ([string]::IsNullOrWhiteSpace($SeedVhdx)) { $SeedVhdx = Join-Path $VhdDir ($VMName + '-seed.vhdx') }
    $OsVhdx   = Join-Path $VhdDir ($VMName + '.vhdx')
    $SwapVhdx = Join-Path $VhdDir ($VMName + '-swap.vhdx')
    $vmExists = $null -ne (Get-VM -Name $VMName -ErrorAction SilentlyContinue)

    while ([string]::IsNullOrWhiteSpace($SourceVhdx) -or -not (Test-Path -LiteralPath $SourceVhdx)) {
        if (-not [string]::IsNullOrWhiteSpace($SourceVhdx)) { Write-Warning "Not found: $SourceVhdx" }
        $SourceVhdx = (Read-Host 'Path to the Ubuntu cloud-image VHDX (e.g. D:\images\ubuntu-26.04-server-cloudimg-amd64.vhdx)').Trim('"')
    }
    $srcInfo = Get-VHD -Path $SourceVhdx
    Write-Note ("VM name   : {0}" -f $VMName)
    Write-Note ("Source    : {0} ({1}, {2:N1} GB virtual)" -f $SourceVhdx, $srcInfo.VhdType, ($srcInfo.Size / 1GB))

    $seedStatus = 'NOT BUILT (run build-seed.ps1 first)'
    $net = $null
    if (Test-Path -LiteralPath $SeedVhdx) {
        if ((Get-Item -LiteralPath $SeedVhdx).Length -le 0) { Fail 'Seed VHDX exists but is empty.' }
        $seedStatus = 'present'
        if (-not $DryRun) { $net = Get-SeedNetplanValues -SeedPath $SeedVhdx }
    } elseif ($vmExists) {
        $seedStatus = 'ABSENT (seed cleanup already performed)'
    } elseif (-not $DryRun) {
        Fail "Seed VHDX not found: $SeedVhdx (run build-seed.ps1 first)."
    } else {
        Write-Warning "Seed VHDX not built yet: $SeedVhdx - normal for a dry run."
    }
    Write-Note "Seed disk : $SeedVhdx ($seedStatus)"
    if ($net) { Write-Note ("Mgmt NIC  : {0}/{1} on MAC {2}" -f $net.Ip, $net.Prefix, $net.Mac) }

    Write-Step '2/10 Network switch'
    $sw = $null
    if (-not [string]::IsNullOrWhiteSpace($SwitchName)) {
        $sw = Get-VMSwitch -Name $SwitchName -ErrorAction SilentlyContinue
        if (-not $sw) {
            Get-VMSwitch | Format-Table Name, SwitchType, NetAdapterInterfaceDescription -AutoSize | Out-Host
            Fail "Virtual switch '$SwitchName' not found."
        }
        if ($sw.SwitchType -ne 'External') { Write-Warning "Switch '$($sw.Name)' is $($sw.SwitchType), not External." }
        Write-Note ("Switch (explicit): {0} ({1})" -f $sw.Name, $sw.SwitchType)
    } else {
        $candidates = @(Get-VMSwitch | Where-Object { $_.SwitchType -eq 'External' } | Where-Object { Test-SwitchHasRoute $_ })
        if ($candidates.Count -eq 1) {
            $sw = $candidates[0]
            Write-Note ("Switch (reused): {0}" -f $sw.Name)
        } elseif ($candidates.Count -gt 1) {
            Write-Host 'External switches with a default route:' -ForegroundColor Yellow
            for ($i = 0; $i -lt $candidates.Count; $i++) { Write-Host ("  [{0}] {1}" -f ($i + 1), $candidates[$i].Name) }
            if ($Yes) { $sw = $candidates[0] } else {
                $pick = Read-Host 'Choose a switch number (Enter = 1)'
                $idx = if ([string]::IsNullOrWhiteSpace($pick)) { 1 } else { [int]$pick }
                if ($idx -lt 1 -or $idx -gt $candidates.Count) { Fail 'Invalid switch selection.' }
                $sw = $candidates[$idx - 1]
            }
            Write-Note ("Switch (chosen): {0}" -f $sw.Name)
        } else {
            $phys = @(Get-NetAdapter -ErrorAction SilentlyContinue |
                Where-Object { $_.Status -eq 'Up' -and $_.InterfaceDescription -notmatch 'Hyper-V|Multiplexor|Tailscale|Loopback' } |
                Where-Object { $c = Get-NetIPConfiguration -InterfaceAlias $_.Name -ErrorAction SilentlyContinue; $c -and $c.IPv4DefaultGateway })
            if ($phys.Count -eq 0) { Fail 'No connected physical adapter with a default route; connect the host to a network first.' }
            $target = $phys[0]
            Write-Warning "No qualifying external switch. Will create '$NewSwitchName' on '$($target.Name)' (host networking blips briefly)."
            if (-not $Yes -and -not $DryRun) {
                $answer = Read-Host "Create switch '$NewSwitchName' on '$($target.Name)'? (y/N)"
                if ($answer -notmatch '^(y|yes)$') { Fail 'Switch creation declined; re-run with -SwitchName <name>.' }
            }
            if ($DryRun) {
                Write-Note "Would create switch: $NewSwitchName on $($target.Name)"
            } else {
                $sw = New-VMSwitch -Name $NewSwitchName -NetAdapterName $target.Name -AllowManagementOS $true
                Write-Note ("Switch (created): {0}" -f $sw.Name)
            }
        }
    }
    $effectiveSwitch = if ($sw) { $sw.Name } else { $NewSwitchName }

    Write-Step '3/10 Capacity checks'
    $hostRamGB = [math]::Round((Get-CimInstance Win32_ComputerSystem).TotalPhysicalMemory / 1GB, 1)
    if (($MemoryGB + 4) -gt $hostRamGB) { Fail "Host RAM $hostRamGB GB too small for $MemoryGB GB VM + 4 GB headroom." }
    Write-Note "Host RAM: $hostRamGB GB | VM static RAM: $MemoryGB GB | vCPU: $CpuCount"
    $running = @(Get-VM | Where-Object { $_.State -eq 'Running' -and $_.Name -ne $VMName })
    if ($running.Count -gt 0) {
        Write-Warning ('Other running VMs: {0}. Stop them to free RAM, e.g. Stop-VM -Name <name>' -f (($running | ForEach-Object { $_.Name }) -join ', '))
    }
    foreach ($dir in @($VhdDir, $VMPath)) {
        if (-not (Test-Path -LiteralPath $dir)) { New-Item -ItemType Directory -Path $dir -Force | Out-Null }
        $attrs = [int](Get-Item -LiteralPath $dir).Attributes
        if ($attrs -band [int][System.IO.FileAttributes]::Compressed) {
            Write-Warning "$dir is NTFS-compressed (unsupported for VHDX). Removing compression..."
            & compact.exe /U /S:"$dir" /A /I /F /Q | Out-Host
        }
    }
    $volLetter = (Get-Item -LiteralPath $VhdDir).PSDrive.Name
    $freeGB = [math]::Round((Get-Volume -DriveLetter $volLetter).SizeRemaining / 1GB, 1)
    $needGB = $SwapDiskGB + 12
    if ($freeGB -lt $needGB) { Fail "Volume $volLetter has $freeGB GB free; need at least $needGB GB." }
    Write-Note "Free space on ${volLetter}: $freeGB GB (need >= $needGB GB)"

    if ($DryRun) {
        Write-Step 'DRY RUN - plan only, no changes made'
        Write-Note "VM        : $VMName (Gen2, secure boot MicrosoftUEFICertificateAuthority)"
        Write-Note "OS disk   : $OsVhdx (dynamic, resize to $OsDiskGB GB)"
        Write-Note "Swap disk : $SwapVhdx (fixed $SwapDiskGB GB)"
        Write-Note "Seed disk : $SeedVhdx ($seedStatus)"
        Write-Note "Network   : $effectiveSwitch"
        if ($KeepSeed) { Write-Note 'Cleanup   : skipped (-KeepSeed); seed stays attached' } else { Write-Note 'Cleanup   : will detach + delete the seed after bootstrap confirmation' }
        Write-Host "`nDRY RUN OK" -ForegroundColor Green
        return
    }

    Write-Step '4/10 OS disk'
    if (Test-Path -LiteralPath $OsVhdx) {
        Write-Note 'OS VHDX exists - reusing (no copy/resize).'
    } else {
        Copy-Item -LiteralPath $SourceVhdx -Destination $OsVhdx
        Write-Note 'Copied pristine cloud image.'
    }
    if ([int](Get-Item -LiteralPath $OsVhdx).Attributes -band [int][System.IO.FileAttributes]::SparseFile) {
        & fsutil.exe sparse setflag "$OsVhdx" 0 | Out-Null
        Write-Note 'Cleared NTFS sparse flag.'
    }
    $osInfo = Get-VHD -Path $OsVhdx
    if ($osInfo.Size -lt ($OsDiskGB * 1GB)) {
        if ($osInfo.Attached) { Fail 'OS VHDX is attached; stop the VM before resizing.' }
        Resize-VHD -Path $OsVhdx -SizeBytes ($OsDiskGB * 1GB)
        Write-Note "Resized OS VHDX to $OsDiskGB GB (guest growpart expands the filesystem)."
    } else {
        Write-Note ("OS VHDX already {0:N0} GB." -f ($osInfo.Size / 1GB))
    }

    Write-Step '5/10 Swap disk'
    if (Test-Path -LiteralPath $SwapVhdx) {
        Write-Note 'Swap VHDX exists - reusing.'
    } else {
        New-VHD -Path $SwapVhdx -SizeBytes ($SwapDiskGB * 1GB) -Fixed | Out-Null
        Write-Note "Created fixed $SwapDiskGB GB swap VHDX."
    }

    Write-Step '6/10 Virtual machine'
    $vm = Get-VM -Name $VMName -ErrorAction SilentlyContinue
    if (-not $vm) {
        $vm = New-VM -Name $VMName -Generation 2 -MemoryStartupBytes ($MemoryGB * 1GB) -VHDPath $OsVhdx -Path $VMPath -SwitchName $effectiveSwitch
        Write-Note 'Created Generation 2 VM.'
    } else {
        Write-Note 'VM exists - reusing.'
        if ($vm.State -eq 'Running') { Fail 'VM is running. Stop it before re-running provisioning.' }
    }
    Set-VMProcessor -VMName $VMName -Count $CpuCount
    Set-VMMemory -VMName $VMName -DynamicMemoryEnabled $false -StartupBytes ($MemoryGB * 1GB)
    Set-VM -Name $VMName -AutomaticCheckpointsEnabled $false
    Set-VMFirmware -VMName $VMName -EnableSecureBoot On -SecureBootTemplate 'MicrosoftUEFICertificateAuthority'
    Connect-VMNetworkAdapter -VMName $VMName -SwitchName $effectiveSwitch
    Write-Note 'CPU, static memory, secure boot, checkpoints-off and switch applied.'

    Write-Step '7/10 Attach disks and set boot order'
    $attached = @(Get-VMHardDiskDrive -VMName $VMName | ForEach-Object { $_.Path })
    foreach ($disk in @($OsVhdx, $SwapVhdx)) {
        if ($attached -notcontains $disk) {
            Add-VMHardDiskDrive -VMName $VMName -Path $disk
            Write-Note "Attached: $disk"
        } else {
            Write-Note "Already attached: $disk"
        }
    }
    if ((Test-Path -LiteralPath $SeedVhdx) -and ($attached -notcontains $SeedVhdx)) {
        Add-VMHardDiskDrive -VMName $VMName -Path $SeedVhdx
        Write-Note "Attached: $SeedVhdx"
    } elseif ($attached -contains $SeedVhdx) {
        Write-Note "Already attached: $SeedVhdx"
    } else {
        Write-Note 'Seed VHDX absent (cleanup already performed) - not attached.'
    }
    $osDrive = Get-VMHardDiskDrive -VMName $VMName | Where-Object { $_.Path -eq $OsVhdx }
    Set-VMFirmware -VMName $VMName -FirstBootDevice $osDrive
    foreach ($s in @(Get-VMIntegrationService -VMName $VMName | Where-Object { $_.Name -like '*Key-Value*' })) {
        Enable-VMIntegrationService -VMName $VMName -Name $s.Name
    }
    Write-Note 'Boot order = OS disk; KVP integration service enabled (needed for IP discovery).'

    Write-Step '8/10 VHDX permissions and start'
    $vmId = (Get-VM -Name $VMName).VMId
    foreach ($disk in @($OsVhdx, $SwapVhdx)) {
        & icacls.exe "$disk" /grant "NT VIRTUAL MACHINE\$($vmId):(F)" | Out-Null
    }
    if (Test-Path -LiteralPath $SeedVhdx) {
        & icacls.exe "$SeedVhdx" /grant "NT VIRTUAL MACHINE\$($vmId):(F)" | Out-Null
    }
    Write-Note "Granted VM SID $vmId full control on the attached VHDX files."

    $guestIps = @()
    if ($NoStart) {
        Write-Note 'NoStart specified - VM left powered off; management NIC and cleanup steps skipped.'
    } else {
        if ((Get-VM -Name $VMName).State -ne 'Running') { Start-VM -Name $VMName; Write-Note 'VM started.' }
        else { Write-Note 'VM already running.' }
        Write-Note 'cloud-init installs/upgrades packages and may reboot once. Allow 5-15 minutes.'
        $deadline = (Get-Date).AddSeconds($IpWaitSeconds)
        while ((Get-Date) -lt $deadline) {
            $guestIps = @(Get-VMNetworkAdapter -VMName $VMName | ForEach-Object { $_.IPAddresses } |
                Where-Object { $_ -match '^\d{1,3}(\.\d{1,3}){3}$' })
            if ($guestIps.Count -gt 0) { break }
            Start-Sleep -Seconds 5
        }
        if ($guestIps.Count -gt 0) {
            Write-Host ("`nGuest IPv4 (via KVP): {0}" -f ($guestIps -join ', ')) -ForegroundColor Green
        } else {
            Write-Warning 'No guest IPv4 reported yet; step 9/10 keeps polling and will pick it up when it appears.'
        }
    }

    Write-Step '9/10 Management NIC (static LAN address, added after bootstrap)'
    $existingMgmt = @(Get-VMNetworkAdapter -VMName $VMName | Where-Object { $_.Name -eq 'mgmt' })
    if ($SkipMgmtNic) {
        Write-Note 'Skipped by -SkipMgmtNic. Add later with: Add-VMNetworkAdapter -VMName <name> -SwitchName <switch> -StaticMacAddress <mac> -Name mgmt'
    } elseif ($NoStart) {
        Write-Note 'VM not started; management NIC will be added on the next run once bootstrap is confirmed.'
    } elseif ($existingMgmt.Count -gt 0) {
        Write-Note 'Management NIC already present - reusing (no bootstrap wait needed).'
    } elseif (-not $net) {
        Write-Warning 'Seed netplan values unavailable; management NIC step skipped.'
    } else {
        $confirmedVia = $null
        $deadline = (Get-Date).AddSeconds($BootstrapWaitSeconds)
        $tick = 0
        while ((Get-Date) -lt $deadline -and -not $confirmedVia) {
            $sshTargets = @(Get-GuestTargets -TargetVMName $VMName)
            $confirmedVia = Test-BootstrapMarker -Targets $sshTargets
            if (-not $confirmedVia) {
                $tick++
                if (($tick % 4) -eq 1) {
                    Write-Note ("Waiting for bootstrap marker ({0} s elapsed); targets: {1}" -f ($tick * 15), ($sshTargets -join ', '))
                }
                Start-Sleep -Seconds 15
            }
        }
        if (-not $confirmedVia) {
            Write-Warning 'Bootstrap marker not confirmed in time; management NIC not added.'
            Write-Warning 'Re-run this script once the VM is up, or add the NIC manually with the MAC printed above.'
        } else {
            Write-Note "Bootstrap confirmed via $confirmedVia"
            $macHex = ($net.Mac -replace ':', '').ToUpper()
            try {
                Add-VMNetworkAdapter -VMName $VMName -SwitchName $effectiveSwitch -StaticMacAddress $macHex -Name 'mgmt'
                Write-Note 'Hot-added management NIC.'
            } catch {
                Write-Warning "Hot-add refused ($_); stopping VM, adding NIC, restarting."
                Stop-VM -Name $VMName -Force
                Add-VMNetworkAdapter -VMName $VMName -SwitchName $effectiveSwitch -StaticMacAddress $macHex -Name 'mgmt'
                Start-VM -Name $VMName
            }
            $mgmtDeadline = (Get-Date).AddSeconds(90)
            $mgmtUp = $false
            while ((Get-Date) -lt $mgmtDeadline) {
                if (Test-Connection -ComputerName $net.Ip -Count 1 -Quiet -ErrorAction SilentlyContinue) { $mgmtUp = $true; break }
                Start-Sleep -Seconds 5
            }
            if ($mgmtUp) {
                Write-Host ("`nManagement IP live: {0}" -f $net.Ip) -ForegroundColor Green
                Write-Note "From any LAN device: ssh hios@$($net.Ip)"
            } else {
                Write-Warning "Management IP $($net.Ip) not reachable yet; check 'ip -br addr' in the guest (interface hiosmgmt0)."
            }
        }
    }

    Write-Step '10/10 Seed cleanup (default-on)'
    if ($KeepSeed) {
        Write-Note 'Skipped by -KeepSeed; the seed stays attached (inert after first boot).'
    } elseif ($NoStart) {
        Write-Note 'VM not started; cleanup skipped.'
    } elseif (-not (Test-Path -LiteralPath $SeedVhdx)) {
        Write-Note 'Seed VHDX already absent - nothing to clean.'
    } else {
        $seedAttached = @(Get-VMHardDiskDrive -VMName $VMName | Where-Object { $_.Path -eq $SeedVhdx })
        if ($seedAttached.Count -eq 0) {
            Write-Note 'Seed already detached; deleting the leftover VHDX file.'
            Remove-Item -LiteralPath $SeedVhdx -Force
        } else {
            $confirmedVia = Test-BootstrapMarker -Targets @(Get-GuestTargets -TargetVMName $VMName)
            if (-not $confirmedVia) {
                Write-Warning 'Bootstrap not confirmed over SSH; keeping the seed (safe default).'
            } else {
                $prevEap = $ErrorActionPreference
                $ErrorActionPreference = 'Continue'
                try {
                    & ssh -o BatchMode=yes -o ConnectTimeout=5 "hios@$confirmedVia" 'test -f /etc/cloud/cloud-init.disabled' 2>$null | Out-Null
                } finally {
                    $ErrorActionPreference = $prevEap
                }
                if ($LASTEXITCODE -ne 0) {
                    Write-Warning 'Guest lacks /etc/cloud/cloud-init.disabled; removing the seed now could re-trigger'
                    Write-Warning 'per-instance cloud-init modules on next boot. Keeping the seed. (Older seeds: rebuild.)'
                } else {
                    Write-Note "Bootstrap + cloud-init disable confirmed via $confirmedVia; stopping VM..."
                    Stop-VM -Name $VMName
                    $wait = (Get-Date).AddSeconds(120)
                    while ((Get-Date) -lt $wait -and (Get-VM -Name $VMName).State -ne 'Off') { Start-Sleep -Seconds 3 }
                    if ((Get-VM -Name $VMName).State -ne 'Off') { Stop-VM -Name $VMName -Force }
                    $drive = Get-VMHardDiskDrive -VMName $VMName | Where-Object { $_.Path -eq $SeedVhdx }
                    if ($drive) { Remove-VMHardDiskDrive -VMHardDiskDrive $drive; Write-Note 'Seed disk detached.' }
                    Remove-Item -LiteralPath $SeedVhdx -Force
                    Write-Note 'Seed VHDX deleted.'
                    Start-VM -Name $VMName
                    $wait = (Get-Date).AddSeconds(120)
                    while ((Get-Date) -lt $wait -and (Get-VM -Name $VMName).State -ne 'Running') { Start-Sleep -Seconds 3 }
                    Write-Note 'VM restarted without the seed.'
                }
            }
        }
    }
    Write-Host "`nPROVISION OK - next: run the platform gate in infra/README.md" -ForegroundColor Green
    Write-Note "Log: $logPath"
}
finally {
    try { Stop-Transcript | Out-Null } catch { }
}
