# VM Infrastructure

Hyper-V provisioning for the project's Ubuntu 26.04 lab VM. Two PowerShell scripts build a cloud-init seed and create the machine; the guest configures itself on first boot. Nothing here is required to run the Python package — it exists so the platform is reproducible.

## What Gets Built

A Generation 2 VM named `hios-u2604-aNN` (next free name; `a01…a99`, then `b01…`), 8 GB static RAM, 4 vCPU, a 64 GB dynamic OS disk grown by cloud-init, a fixed 4 GB disk used for encrypted swap, and a small FAT disk labelled `CIDATA` carrying the cloud-init seed. The guest user is `hios`; console login is available as a break-glass path.

First boot installs Docker CE, Node.js, uv, and Tailscale, sets up encrypted swap, and enables a firewall that allows SSH on the LAN and everything else over the tailnet. Application ports are expected to bind to `127.0.0.1` only.

## SSH Keys

The guest account is `hios`. SSH authenticates by key, so your local username and your key's filename do not need to match anything — an ed25519 key you already use is enough. `build-seed.ps1` scans `%USERPROFILE%\.ssh` for `*.pub` files holding an ed25519 key, uses the single match automatically, and asks you to choose when there are several. Nothing is generated unless you ask for it.

- No ed25519 key yet: run `.\build-seed.ps1 -GenerateSshKey` once; it creates `%USERPROFILE%\.ssh\id_ed25519`.
- Prefer a particular key: `.\build-seed.ps1 -SshPublicKeyPath <path-to-file.pub>`.
- RSA-only keys are not accepted; the fleet standard is ed25519.

Connect using the remote account name:

```bash
ssh hios@<guest-ip>                       # your default key (~/.ssh/id_ed25519)
ssh -i ~/.ssh/<your-key> hios@<guest-ip>  # any other key you selected
```

An SSH config entry saves typing:

```text
Host hios-u2604-a01
    HostName hios-u2604-a01
    User hios
    IdentityFile ~/.ssh/id_ed25519
```

`HostName` can be the tailnet name or the guest IP.

## Prerequisites

- Windows with the Hyper-V role enabled, and an elevated PowerShell session.
- An Ubuntu 26.04 cloud image in VHDX form (the path is prompted; nothing is hard-coded).
- A Tailscale auth key created in the admin console with **single use**, **1-day expiry**, and **ephemeral off**.
- `openssl` available (Git Bash is fine) to generate the console password hash.

## Usage

```powershell
# 1. Plan only - no changes, safe to run first
.\build-seed.ps1 -DryRun
.\provision-vm.ps1 -DryRun

# 2. Build the seed (reuses an existing ed25519 key; add -GenerateSshKey if you have none)
.\build-seed.ps1

# 3. Create and start the VM (use the name printed by build-seed)
.\provision-vm.ps1 -VMName hios-u2604-a01
```

`build-seed.ps1` prompts, hidden, for the Tailscale auth key and the console password hash (`openssl passwd -6`). Secrets are written only into the seed VHDX. Pass `-SkipTailscale` to join the tailnet manually after first login, `-Timezone <Region/City>` to override the default, and `-Force` to rebuild an existing seed.

`provision-vm.ps1` prompts for the cloud-image path, reuses an external vSwitch that has a default route (asking you to choose if several qualify), and creates `hios-external` only when none qualifies. Pass `-SwitchName` to force a specific switch, `-NoStart` to leave the VM powered off, and `-Yes` to accept prompts non-interactively. Storage defaults to the Hyper-V host paths and can be overridden with `-VhdDir` / `-VMPath`.

Both scripts are idempotent: existing disks and VMs are reused rather than overwritten, and each run writes a transcript to `infra/logs/`.

## Verifying the Platform

```bash
ssh hios@<guest-ip>
cloud-init status --long
sudo tail -n 40 /var/log/lab-bootstrap.log
docker --version && docker compose version
node --version && uv --version
tailscale status
swapon --show
sudo ufw status verbose
timedatectl
df -h / && free -h
```

`PLATFORM BOOTSTRAP OK` at the end of the bootstrap log means every step completed. A tailnet join failure is deliberately non-fatal — a spent or expired key never bricks the machine; join manually with `sudo tailscale up --ssh --operator=hios`.

## Finding the VM

The scripts report the guest IPv4 through Hyper-V key-value pair integration. If no address appears, open the console in Hyper-V Manager and run `ip -4 addr` in the guest, or connect over the tailnet once it has joined: `ssh hios@hios-u2604-a01`.

## Notes and Known Pitfalls

- **Re-running cloud-init:** `instance-id` is the VM name, so rebuilding a seed for an existing VM does not re-run first-boot configuration. Provision a new VM (next free name) or change `instance-id` deliberately.
- **Permissions:** a rebuilt VHDX loses the per-VM SID access entry; without it `Start-VM` fails with `0x80070005`. Both scripts re-grant it.
- **NTFS compression** on the disk folder is unsupported for VHDX and is removed automatically; the sparse flag is cleared on the OS disk.
- **Swap discovery** matches the data disk by its exact byte size, so the swap disk must stay fixed at 4 GB.
- **Seed handling:** the seed VHDX contains a password hash and, until first boot, a spendable Tailscale key. Keep it private.

## Local-only Paths

`infra/seed/*` (except the two `*.example.yaml` templates) and `infra/logs/` are gitignored. Transcripts and real seeds stay on the machine that built them.
