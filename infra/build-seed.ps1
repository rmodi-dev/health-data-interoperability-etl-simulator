#Requires -RunAsAdministrator
#Requires -Version 5.1
<#
.SYNOPSIS
Builds the cloud-init NoCloud seed VHDX (filesystem label CIDATA) for a hios lab VM.

.DESCRIPTION
Reads infra/seed/*.example.yaml, substitutes identity and secret tokens, and writes
them as extensionless LF/UTF-8 (no BOM) files at the root of a small FAT-formatted
VHDX labelled CIDATA. cloud-init's NoCloud datasource accepts a labelled vfat or
iso9660 filesystem with user-data and meta-data at its root.

SSH: the guest account is hios, but SSH authenticates by key - your local username
and key filename do not need to match. Any existing ed25519 key in %USERPROFILE%\.ssh
is reused; a new one is generated only with -GenerateSshKey when none exists.

Management NIC: the seed also carries a netplan drop-in for a second, bridged NIC
with a static LAN address. The address is discovered from the host routing table and
probed for occupancy (ARP-neighbour based, so ICMP-silent holders are detected).
Pass -MgmtIp to pin an address you reserved at your router; probing is then skipped.

The build fails if any __TOKEN__ remains, so an unreachable (keyless) VM can never
be provisioned by accident. Secrets are prompted hidden and are never written to
the repository - only into the seed VHDX, which is gitignored by location.

.NOTES
Prompts (hidden): Tailscale auth key and console password hash.
Generate the console hash with:  openssl passwd -6   (Git Bash; prints $6$...)
Tailscale key settings in the admin console: single use, 1-day expiry, non-ephemeral.
Rebuilding a seed for an EXISTING VM does not re-run cloud-init: instance-id is the
VM name, so use a new VM name (or edit meta-data) to force a fresh first boot.

.EXAMPLE
.\build-seed.ps1 -DryRun
.EXAMPLE
.\build-seed.ps1 -GenerateSshKey
.EXAMPLE
.\build-seed.ps1 -MgmtIp 192.168.0.250 -Force
#>
[CmdletBinding()]
param(
    [string]$VMName = '',
    [string]$SeedDir = (Join-Path $PSScriptRoot 'seed'),
    [string]$SshPublicKeyPath = '',
    [string]$VhdDir = '',
    [string]$OutputVhdx = '',
    [string]$Timezone = 'Africa/Kampala',
    [string]$TailscaleAuthKey = '',
    [switch]$SkipTailscale,
    [string]$ConsolePasswordHash = '',
    [string]$MgmtIp = '',
    [string]$MgmtMac = '',
    [int]$SeedSizeMB = 256,
    [switch]$GenerateSshKey,
    [switch]$Force,
    [switch]$DryRun
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

function Write-Step { param([string]$m) Write-Host "`n== $m ==" -ForegroundColor Cyan }
function Write-Note { param([string]$m) Write-Host "   $m" -ForegroundColor Gray }
function Fail       { param([string]$m) throw "BUILD-SEED FAILED: $m" }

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

function Read-Hidden {
    param([string]$Prompt)
    $sec = Read-Host -Prompt $Prompt -AsSecureString
    return [System.Net.NetworkCredential]::new('', $sec).Password
}

function Read-PublicKey {
    param([string]$Path)
    if (-not (Test-Path -LiteralPath $Path)) { Fail "SSH public key not found: $Path" }
    $text = ([System.IO.File]::ReadAllText($Path)).Trim()
    if ($text.Contains("`n")) { Fail "Public key file must contain exactly one key line: $Path" }
    if ($text -match 'PRIVATE KEY') { Fail "That file looks like a PRIVATE key. Refusing to embed it: $Path" }
    if ($text -notmatch '^(ssh-ed25519|sk-ssh-ed25519@openssh\.com)\s+[A-Za-z0-9+/=]+') {
        Fail "Expected an ed25519 public key in $Path (ssh-ed25519 AAAA...). The fleet standard is ed25519."
    }
    return $text
}

function Get-Ed25519PublicKeys {
    param([string]$Dir)
    $found = @()
    if (-not (Test-Path -LiteralPath $Dir)) { return $found }
    foreach ($f in @(Get-ChildItem -LiteralPath $Dir -Filter '*.pub' -File -ErrorAction SilentlyContinue)) {
        $text = ([System.IO.File]::ReadAllText($f.FullName)).Trim()
        if ($text.Contains("`n")) { continue }
        if ($text -match '^(ssh-ed25519|sk-ssh-ed25519@openssh\.com)\s+[A-Za-z0-9+/=]+') {
            $found += [pscustomobject]@{ Path = $f.FullName; Key = $text }
        }
    }
    return $found
}

function Convert-IpToUInt {
    # Network-order uint built from the address bytes: avoids the .NET
    # IPAddress.Address / IPAddress(Int64) byte-order trap.
    param([string]$Ip)
    $b = [System.Net.IPAddress]::Parse($Ip).GetAddressBytes()
    return ([uint32]$b[0] -shl 24) -bor ([uint32]$b[1] -shl 16) -bor ([uint32]$b[2] -shl 8) -bor [uint32]$b[3]
}

function Convert-UIntToIp {
    param([uint32]$V)
    return '{0}.{1}.{2}.{3}' -f (($V -shr 24) -band 255), (($V -shr 16) -band 255), (($V -shr 8) -band 255), ($V -band 255)
}

function Test-IpFree {
    # Occupancy probe: the ping triggers ARP; a resolved neighbour MAC means a live
    # holder even when the device ignores ICMP. Silent ping + no neighbour = free now.
    # Wrapped in try/catch for PowerShell 5.1 compatibility (Test-Connection -Quiet
    # does not always suppress exceptions on older builds).
    param([string]$Ip)
    try {
        Test-Connection -ComputerName $Ip -Count 1 -Quiet -ErrorAction Stop | Out-Null
    } catch {
        # Treat any connection failure as "no response" - the ARP check below will
        # still catch silent ICMP-ignoring devices.
    }
    $n = Get-NetNeighbor -IPAddress $Ip -AddressFamily IPv4 -ErrorAction SilentlyContinue |
        Where-Object { $_.State -in @('Reachable', 'Stale', 'Permanent') }
    return ($null -eq $n)
}

function Get-LanContext {
    $route = Get-NetRoute -DestinationPrefix '0.0.0.0/0' -AddressFamily IPv4 -ErrorAction SilentlyContinue |
        Sort-Object RouteMetric | Select-Object -First 1
    if (-not $route) { Fail 'Host has no IPv4 default route; connect to a LAN first.' }
    $addr = Get-NetIPAddress -AddressFamily IPv4 -InterfaceIndex $route.InterfaceIndex -ErrorAction SilentlyContinue |
        Select-Object -First 1
    if (-not $addr) { Fail 'Default-route adapter has no IPv4 address.' }
    return [pscustomobject]@{
        Gateway  = $route.NextHop
        HostIp   = $addr.IPAddress
        Prefix   = [int]$addr.PrefixLength
        Adapter  = $addr.InterfaceAlias
    }
}

function Get-MgmtIpCandidate {
    param($Lan, [string]$Pinned)
    $prefix = $Lan.Prefix
    if ($prefix -lt 8 -or $prefix -gt 30) {
        Fail "Unusual prefix /$prefix; pass -MgmtIp explicitly (a router-reserved address)."
    }
    $hostBits = 32 - $prefix
    $usableCount = [math]::Pow(2, $hostBits) - 2
    $networkUInt = (Convert-IpToUInt $Lan.HostIp) -band ([uint32]::MaxValue -shl $hostBits)
    $reserved = @($Lan.Gateway, $Lan.HostIp) +
        @(Get-NetIPAddress -AddressFamily IPv4 -ErrorAction SilentlyContinue | ForEach-Object { $_.IPAddress })
    if (-not [string]::IsNullOrWhiteSpace($Pinned)) {
        $p = Convert-IpToUInt $Pinned
        $last = $p -band (-bnot ([uint32]::MaxValue -shl $hostBits))
        if ($last -eq 0 -or $last -eq ($usableCount + 1)) { Fail "$Pinned is the network or broadcast address." }
        if ($reserved -contains $Pinned) { Fail "$Pinned is the gateway or a host address." }
        Write-Note "Management IP pinned by -MgmtIp (probe skipped): $Pinned"
        return $Pinned
    }
    $start = [int][math]::Min($usableCount - 4, $usableCount)
    $stop  = [int][math]::Max(1, $usableCount - 34)
    for ($i = $start; $i -ge $stop; $i--) {
        $cand = Convert-UIntToIp ($networkUInt + [uint32]$i)
        if ($reserved -contains $cand) { continue }
        if (Test-IpFree -Ip $cand) {
            Write-Note "Management IP chosen (probed free): $cand"
            return $cand
        }
        Write-Note "Candidate in use, skipping: $cand"
    }
    Fail 'No free candidate in the top-of-subnet probe window; pass -MgmtIp (reserve one at your router).'
}

function Get-MgmtMac {
    param([string]$Name, [string]$Pinned)
    if (-not [string]::IsNullOrWhiteSpace($Pinned)) {
        $m = ($Pinned -replace '[:-]', '').ToUpper()
        if ($m -notmatch '^[0-9A-F]{12}$') { Fail "Invalid MAC: $Pinned" }
        return $m
    }
    $sha = [System.Security.Cryptography.SHA1]::Create().ComputeHash(
        [System.Text.Encoding]::UTF8.GetBytes($Name))
    $octets = @(0, 1, 2 | ForEach-Object { $b = $sha[$_]; if ($b -eq 0) { 0x10 } else { $b } })
    return ('00155D{0:X2}{1:X2}{2:X2}' -f $octets[0], $octets[1], $octets[2])
}

$logDir = Join-Path $PSScriptRoot 'logs'
if (-not (Test-Path -LiteralPath $logDir)) { New-Item -ItemType Directory -Path $logDir -Force | Out-Null }
$logPath = Join-Path $logDir ('build-seed-{0}.log' -f (Get-Date -Format 'yyyyMMdd-HHmmss'))
try { Start-Transcript -Path $logPath | Out-Null } catch { Write-Warning "Transcript not started: $_" }

try {
    Write-Step '1/6 Preflight'
    if (-not (Get-Command Get-VHD -ErrorAction SilentlyContinue)) { Fail 'Hyper-V PowerShell module not available.' }
    if ($SeedSizeMB -lt 64 -or $SeedSizeMB -gt 4096) { Fail 'SeedSizeMB must be between 64 and 4096.' }
    if ([string]::IsNullOrWhiteSpace($VhdDir)) { $VhdDir = (Get-VMHost).VirtualHardDiskPath }
    if ([string]::IsNullOrWhiteSpace($VMName)) { $VMName = Get-NextVmName }
    if ($VMName -notmatch '^hios-u2604-[a-z][0-9]{2}$') { Fail "VMName '$VMName' does not match hios-u2604-a01 style." }
    if ([string]::IsNullOrWhiteSpace($OutputVhdx)) { $OutputVhdx = Join-Path $VhdDir ($VMName + '-seed.vhdx') }

    $udPath = Join-Path $SeedDir 'user-data.example.yaml'
    $mdPath = Join-Path $SeedDir 'meta-data.example.yaml'
    foreach ($p in @($udPath, $mdPath)) {
        if (-not (Test-Path -LiteralPath $p)) { Fail "Missing seed template: $p" }
    }
    Write-Note "VM name   : $VMName"
    Write-Note "Templates : $SeedDir"
    Write-Note "Timezone  : $Timezone"
    Write-Note "Output    : $OutputVhdx ($SeedSizeMB MB, fixed)"

    Write-Step '2/6 SSH key (ed25519, reuse any existing key)'
    $sshDir = Join-Path $env:USERPROFILE '.ssh'
    if ([string]::IsNullOrWhiteSpace($SshPublicKeyPath)) {
        $keys = @(Get-Ed25519PublicKeys -Dir $sshDir)
        if ($keys.Count -gt 0 -and $GenerateSshKey) {
            Write-Note 'An ed25519 key already exists; -GenerateSshKey ignored.'
        }
        if ($keys.Count -eq 0 -and $GenerateSshKey) {
            $newKeyPath = Join-Path $sshDir 'id_ed25519'
            if (Test-Path -LiteralPath $newKeyPath) { Fail "Private key already exists: $newKeyPath (refusing to overwrite)." }
            if (-not (Test-Path -LiteralPath $sshDir)) { New-Item -ItemType Directory -Path $sshDir -Force | Out-Null }
            Write-Note 'No ed25519 key found; generating .ssh\id_ed25519 (ssh-keygen asks for a passphrase).'
            & ssh-keygen -t ed25519 -f "$newKeyPath"
            if ($LASTEXITCODE -ne 0) { Fail 'ssh-keygen failed.' }
            $keys = @(Get-Ed25519PublicKeys -Dir $sshDir)
        }
        if ($keys.Count -eq 0) {
            Fail "No ed25519 public key found in $sshDir. Re-run with -GenerateSshKey, or pass -SshPublicKeyPath <file.pub>."
        }
        if ($keys.Count -eq 1) {
            $chosen = $keys[0]
            Write-Note 'Reusing the existing ed25519 key.'
        } elseif ($DryRun) {
            $chosen = $keys[0]
            Write-Note ("Several ed25519 keys found; dry run uses the first: {0}" -f $chosen.Path)
        } else {
            Write-Host 'ed25519 public keys found:' -ForegroundColor Yellow
            for ($i = 0; $i -lt $keys.Count; $i++) { Write-Host ("  [{0}] {1}" -f ($i + 1), $keys[$i].Path) }
            $pick = Read-Host 'Choose a key number (Enter = 1)'
            if (-not [string]::IsNullOrWhiteSpace($pick) -and $pick -notmatch '^\d+$') { Fail 'Key selection must be a number.' }
            $idx = if ([string]::IsNullOrWhiteSpace($pick)) { 1 } else { [int]$pick }
            if ($idx -lt 1 -or $idx -gt $keys.Count) { Fail 'Invalid key selection.' }
            $chosen = $keys[$idx - 1]
        }
        $SshPublicKeyPath = $chosen.Path
        $pub = $chosen.Key
    } else {
        $pub = Read-PublicKey -Path $SshPublicKeyPath
    }
    Write-Note "Key file  : $SshPublicKeyPath"
    Write-Note 'Key type  : ed25519 (value not printed)'
    Write-Note 'Guest account is hios; your local username and key filename need not match.'

    Write-Step '3/6 Read and normalise templates'
    $ud = [System.IO.File]::ReadAllText($udPath)
    $md = [System.IO.File]::ReadAllText($mdPath)
    $ud = ($ud -replace "`r`n", "`n") -replace "`r", "`n"
    $md = ($md -replace "`r`n", "`n") -replace "`r", "`n"
    if (-not $ud.StartsWith('#cloud-config')) { Fail 'user-data template must begin with #cloud-config on line 1.' }
    foreach ($pair in @(@('user-data', $ud), @('meta-data', $md))) {
        if ($pair[1].Contains("`t")) { Fail "$($pair[0]) contains a TAB character (invalid YAML indentation)." }
        if ($pair[1].Contains('`n')) { Fail "$($pair[0]) contains a literal backtick-n; write real newlines." }
    }

    Write-Step '4/6 Secrets, network and token substitution'
    if (-not $SkipTailscale) {
        if ([string]::IsNullOrWhiteSpace($TailscaleAuthKey)) {
            $TailscaleAuthKey = Read-Hidden 'Tailscale auth key (single use, 1-day expiry, non-ephemeral)'
        }
        if ([string]::IsNullOrWhiteSpace($TailscaleAuthKey)) {
            $TailscaleAuthKey = [Environment]::GetEnvironmentVariable('TS_AUTHKEY')
        }
        if ([string]::IsNullOrWhiteSpace($TailscaleAuthKey)) {
            Fail 'A Tailscale auth key is required (or pass -SkipTailscale to join manually after first login).'
        }
        $TailscaleAuthKey = $TailscaleAuthKey.Trim()
        if ($TailscaleAuthKey -notmatch '^tskey-auth-') { Fail "Tailscale auth key should start with 'tskey-auth-'." }
        Write-Note 'Tailnet auto-join: ARMED (key value not printed)'
    } else {
        $TailscaleAuthKey = ''
        Write-Note 'Tailnet auto-join: SKIPPED (run tailscale up manually after first login)'
    }

    if ([string]::IsNullOrWhiteSpace($ConsolePasswordHash)) {
        $ConsolePasswordHash = Read-Hidden 'Console password HASH from "openssl passwd -6" (starts $6$)'
    }
    if ([string]::IsNullOrWhiteSpace($ConsolePasswordHash)) {
        $ConsolePasswordHash = [Environment]::GetEnvironmentVariable('CONSOLE_PASSWORD_HASH')
    }
    if ([string]::IsNullOrWhiteSpace($ConsolePasswordHash)) {
        Fail 'Console break-glass hash required. In Git Bash run: openssl passwd -6'
    }
    $hash = $ConsolePasswordHash.Trim()
    if ($hash -notmatch '^\$6\$(rounds=\d+\$)?[./A-Za-z0-9]{1,16}\$[./A-Za-z0-9]{86}$') {
        Fail 'Not a valid SHA-512 crypt hash. Expected $6$<salt>$<86 chars>. Generate with: openssl passwd -6'
    }
    Write-Note 'Console break-glass: ENABLED (hash shape validated; value not printed)'

    $lan = Get-LanContext
    Write-Note ("LAN         : {0} via {1} (gateway {2})" -f $lan.Adapter, $lan.HostIp, $lan.Gateway)
    $mgmtIp = Get-MgmtIpCandidate -Lan $lan -Pinned $MgmtIp
    $mgmtMacHex = Get-MgmtMac -Name $VMName -Pinned $MgmtMac
    $mgmtMacColon = ($mgmtMacHex -replace '(.{2})(?=.)', '$1:').ToLower()
    Write-Note ("Management  : {0}/{1} on MAC {2} (bridged NIC, added after bootstrap)" -f $mgmtIp, $lan.Prefix, $mgmtMacColon)

    $map = [ordered]@{
        '__VM_NAME__'               = $VMName
        '__TIMEZONE__'              = $Timezone
        '__SSH_PUBLIC_KEY__'        = $pub
        '__TS_AUTHKEY__'            = $TailscaleAuthKey
        '__CONSOLE_PASSWORD_HASH__' = $hash
        '__MGMT_MAC__'              = $mgmtMacColon
        '__MGMT_IP__'               = $mgmtIp
        '__MGMT_PREFIX__'           = [string]$lan.Prefix
    }
    foreach ($token in $map.Keys) {
        if ($token -in @('__TIMEZONE__', '__VM_NAME__')) { continue }
        if (-not $ud.Contains($token)) { Fail "Token $token not found in the user-data template." }
    }
    foreach ($token in $map.Keys) {
        $ud = $ud.Replace($token, $map[$token])
        $md = $md.Replace($token, $map[$token])
    }
    if ($ud -match '__[A-Z0-9_]+__') { Fail "Unreplaced token remains in user-data: $($Matches[0])" }
    if ($md -match '__[A-Z0-9_]+__') { Fail "Unreplaced token remains in meta-data: $($Matches[0])" }
    if (-not $ud.Contains($pub)) { Fail 'SSH key substitution did not take effect.' }
    if (-not $ud.Contains($mgmtIp)) { Fail 'Management IP substitution did not take effect.' }
    if ($md -notmatch '(?m)^instance-id:\s*[A-Za-z0-9._-]+\s*$') { Fail 'meta-data must define a clean instance-id.' }
    Write-Note ("instance-id: {0}" -f $VMName)

    if ($DryRun) {
        Write-Step 'DRY RUN - no disk changes made'
        Write-Note "Would create/recreate: $OutputVhdx"
        Write-Note 'Would write: <seed>:\user-data and <seed>:\meta-data (LF, UTF-8 no BOM)'
        Write-Host "`nDRY RUN OK" -ForegroundColor Green
        return
    }

    Write-Step '5/6 Create and format seed VHDX'
    if (Test-Path -LiteralPath $OutputVhdx) {
        if (-not $Force) { Fail "Seed already exists: $OutputVhdx (re-run with -Force to rebuild)." }
        if ((Get-VHD -Path $OutputVhdx).Attached) { Fail 'Seed VHDX is attached. Stop the VM / detach the disk first.' }
        Remove-Item -LiteralPath $OutputVhdx -Force
        Write-Note 'Removed previous seed VHDX.'
    }
    $parent = Split-Path -Parent $OutputVhdx
    if (-not (Test-Path -LiteralPath $parent)) { New-Item -ItemType Directory -Path $parent -Force | Out-Null }
    New-VHD -Path $OutputVhdx -SizeBytes ($SeedSizeMB * 1MB) -Fixed | Out-Null
    Mount-VHD -Path $OutputVhdx
    $diskNumber = (Get-VHD -Path $OutputVhdx).DiskNumber
    if ($null -eq $diskNumber) { Fail 'Mounted seed VHDX reports no disk number.' }
    Initialize-Disk -Number $diskNumber -PartitionStyle MBR -Confirm:$false
    $part = New-Partition -DiskNumber $diskNumber -UseMaximumSize
    $fsUsed = 'FAT32'
    try {
        Format-Volume -Partition $part -FileSystem FAT32 -NewFileSystemLabel 'CIDATA' -Force -Confirm:$false | Out-Null
    } catch {
        Write-Note 'FAT32 format failed on this volume size; falling back to FAT (FAT16).'
        Write-Note 'blkid reports FAT12/16/32 all as TYPE=vfat, which NoCloud accepts.'
        Format-Volume -Partition $part -FileSystem FAT -NewFileSystemLabel 'CIDATA' -Force -Confirm:$false | Out-Null
        $fsUsed = 'FAT'
    }
    $part = Get-Partition -DiskNumber $diskNumber -PartitionNumber $part.PartitionNumber
    if (-not $part.DriveLetter -or [int][char]$part.DriveLetter -eq 0) {
        Add-PartitionAccessPath -DiskNumber $diskNumber -PartitionNumber $part.PartitionNumber -AssignDriveLetter
        Start-Sleep -Seconds 1
        $part = Get-Partition -DiskNumber $diskNumber -PartitionNumber $part.PartitionNumber
    }
    $dl = $part.DriveLetter
    if (-not $dl -or [int][char]$dl -eq 0) { Fail 'Seed volume has no drive letter; cannot write files.' }
    $root = ('{0}:\' -f $dl)
    Write-Note "Seed volume: $root ($fsUsed, label CIDATA)"
    $utf8NoBom = New-Object System.Text.UTF8Encoding($false)
    [System.IO.File]::WriteAllText((Join-Path $root 'user-data'), $ud, $utf8NoBom)
    [System.IO.File]::WriteAllText((Join-Path $root 'meta-data'), $md, $utf8NoBom)

    Write-Step '6/6 Verify seed contents'
    $backUd = [System.IO.File]::ReadAllText((Join-Path $root 'user-data'))
    $backMd = [System.IO.File]::ReadAllText((Join-Path $root 'meta-data'))
    if ($backUd -ne $ud) { Fail 'user-data readback differs from intended content.' }
    if ($backMd -ne $md) { Fail 'meta-data readback differs from intended content.' }
    if ($backUd.Contains("`r")) { Fail 'CR byte found in seed user-data (must be LF only).' }
    $vol = Get-Volume -DriveLetter $dl
    if ($vol.FileSystemLabel -ne 'CIDATA') { Fail "Volume label is '$($vol.FileSystemLabel)', must be exactly CIDATA." }
    foreach ($n in @('user-data', 'meta-data')) {
        $len = (Get-Item -LiteralPath (Join-Path $root $n)).Length
        if ($len -le 0) { Fail "$n is empty on the seed." }
        Write-Note ("{0}: {1} bytes" -f $n, $len)
    }
    Write-Note ("Label={0} FileSystem={1} Size={2}MB" -f $vol.FileSystemLabel, $vol.FileSystem, $SeedSizeMB)

    # A rebuilt seed is a NEW file: it inherits folder ACLs and loses the per-VM
    # SID ACE Hyper-V needs. Re-grant it, else Start-VM fails with 0x80070005.
    $granted = 0
    foreach ($v in @(Get-VM -ErrorAction SilentlyContinue)) {
        $paths = @(Get-VMHardDiskDrive -VMName $v.Name -ErrorAction SilentlyContinue | ForEach-Object { $_.Path })
        if ($paths -contains $OutputVhdx) {
            & icacls.exe "$OutputVhdx" /grant "NT VIRTUAL MACHINE\$($v.VMId):(F)" | Out-Null
            Write-Note "Re-granted VM SID $($v.VMId) on new seed (VM: $($v.Name))"
            $granted++
        }
    }
    if ($granted -eq 0) { Write-Note 'No VM references this seed yet; provision-vm.ps1 grants on first run.' }

    Write-Host "`nSEED BUILD OK -> $OutputVhdx" -ForegroundColor Green
    Write-Note "Next: .\provision-vm.ps1 -VMName $VMName"
    Write-Warning 'The seed VHDX holds a console password hash and a spendable Tailscale key until first boot. Keep it private; never commit it.'
    Write-Note "Log: $logPath"
}
finally {
    if (Test-Path -LiteralPath $OutputVhdx) {
        try {
            if ((Get-VHD -Path $OutputVhdx).Attached) { Dismount-VHD -Path $OutputVhdx }
        } catch { Write-Warning "Could not dismount seed VHDX: $_" }
    }
    try { Stop-Transcript | Out-Null } catch { }
}
