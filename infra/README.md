# VM Infrastructure

Hyper-V provisioning for the project's Ubuntu 26.04 lab VM. Two PowerShell scripts build a cloud-init seed and create the machine; the guest configures itself on first boot. Nothing here is required to run the Python package — it exists so the platform is reproducible.

## What gets built

A Generation 2 VM named `hios-u2604-aNN` (next free name; `a01…a99`, then `b01…`), 8 GB static RAM, 4 vCPU, a 64 GB dynamic OS disk grown by cloud-init, a fixed 4 GB disk used for encrypted swap, and a small FAT disk labelled `CIDATA` carrying the cloud-init seed. The guest user is `hios`; console login is available as a break-glass path.

First boot installs Docker CE, Node.js, uv, and Tailscale, sets up encrypted swap, and enables a firewall that allows SSH on the LAN and everything else over the tailnet. Application ports are expected to bind to `127.0.0.1` only.

## Reachability

| Path                      | Address                                   | Available when                           |
| ------------------------- | ----------------------------------------- | ---------------------------------------- |
| LAN (phone, laptop, host) | management IP, e.g. `192.168.0.250`     | VM up; works even if the tailnet is down |
| Anywhere                  | tailnet hostname, e.g. `hios-u2604-a02` | tailnet joined                           |
| Host console              | Hyper-V console + break-glass password    | always (SSH broken or network dead)      |

The management NIC is a second, bridged adapter on the same external vSwitch as the primary NIC. It carries a static address in the LAN subnet, discovered from the host routing table at seed-build time and probed for occupancy before use. It has no gateway and no DNS of its own, so the default route — and therefore bootstrap, internet and tailnet traffic — stays on the DHCP-configured primary NIC.

The NIC is hot-added **after** the guest reports `PLATFORM BOOTSTRAP OK`. cloud-init writes its netplan file once, at first boot, from the interfaces it sees; adding the second NIC later means that file only ever describes the primary NIC, and the static configuration arrives as a separate drop-in (`/etc/netplan/99-hios-mgmt.yaml`) matched by the MAC the scripts assign. No config merge is involved.

### About "safe" static addresses

Subnet and gateway discovery are exact. Occupancy probing (ping to trigger ARP, then read the neighbour table) is exact *at build time* and catches devices that ignore ICMP. No client-side method can guarantee the router will never lease the address later; the scripts therefore probe the top of the subnet (home DHCP pools rarely reach it), and you can pin a router-reserved address with `-MgmtIp`, which skips probing. Reserving the MAC at your router remains the belt-and-braces option.

## SSH keys

The guest account is `hios`. SSH authenticates by key, so your local username and your key's filename do not need to match anything — an ed25519 key you already use is enough. `build-seed.ps1` scans `%USERPROFILE%\.ssh` for `*.pub` files holding an ed25519 key, uses the single match automatically, and asks you to choose when there are several. Nothing is generated unless you ask for it.

- No ed25519 key yet: run `.\build-seed.ps1 -GenerateSshKey` once; it creates `%USERPROFILE%\.ssh\id_ed25519`.
- Prefer a particular key: `.\build-seed.ps1 -SshPublicKeyPath <path-to-file.pub>`.
- RSA-only keys are not accepted; the fleet standard is ed25519.

Connect using the remote account name:

```bash
ssh hios@<mgmt-ip>                    # from any LAN device
ssh hios@hios-u2604-aNN               # from anywhere on the tailnet
ssh -i ~/.ssh/<your-key> hios@<addr>  # if you selected a non-default key
```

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
.\provision-vm.ps1 -VMName hios-u2604-a02   # detaches + deletes the seed once bootstrap is confirmed
```

`build-seed.ps1` prompts, hidden, for the Tailscale auth key and the console password hash (`openssl passwd -6`). Secrets are written only into the seed VHDX. Pass `-SkipTailscale` to join the tailnet manually after first login, `-Timezone <Region/City>` to override the default, `-MgmtIp <addr>` to pin the management address, and `-Force` to rebuild an existing seed.

`provision-vm.ps1` prompts for the cloud-image path, reuses an external vSwitch that has a default route (asking you to choose if several qualify), and creates `hios-external` only when none qualifies. It waits for the bootstrap marker over SSH before hot-adding the management NIC; pass `-SkipMgmtNic` to defer that, `-NoStart` to leave the VM powered off, and `-Yes` to accept prompts non-interactively. Pass `-KeepSeed` to retain the seed for debugging. Storage defaults to the Hyper-V host paths and can be overridden with `-VhdDir` / `-VMPath`.

Both scripts are idempotent: existing disks and VMs are reused rather than overwritten, and each run writes a transcript to `infra/logs/`.

## Verifying the platform

```bash
ssh hios@<mgmt-ip>
cloud-init status --long
sudo tail -n 40 /var/log/lab-bootstrap.log
ip -br addr                      # expect hiosmgmt0 with the static address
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

The scripts report the guest IPv4 through Hyper-V key-value pair integration, then the static management IP once the second NIC is up. If neither appears, open the console in Hyper-V Manager and run `ip -4 addr` in the guest, or connect over the tailnet once it has joined.

## Notes and known pitfalls

- **Re-running cloud-init:** `instance-id` is the VM name, so rebuilding a seed for an existing VM does not re-run first-boot configuration. Provision a new VM (next free name) or change `instance-id` deliberately.
- **Permissions:** a rebuilt VHDX loses the per-VM SID access entry; without it `Start-VM` fails with `0x80070005`. Both scripts re-grant it.
- **NTFS compression** on the disk folder is unsupported for VHDX and is removed automatically; the sparse flag is cleared on the OS disk.
- **Swap discovery** matches the data disk by its exact byte size, so the swap disk must stay fixed at 4 GB.
- **Seed cleanup:** by default the seed VHDX is detached and deleted once the guest confirms bootstrap *and* carries `/etc/cloud/cloud-init.disabled` (written by the bootstrap at the end of first boot). That disable file is what makes removal safe; without it the step refuses and keeps the seed. Pass `-KeepSeed` to retain the seed for debugging. Re-running provisioning after cleanup is supported: a missing seed on an existing VM is treated as "already cleaned".
- **First-boot DNS race:** on some first boots the resolver is not ready when cloud-init runs the bootstrap; the bootstrap now waits up to 300 s for DNS before installing packages. If it still fails, re-run `/usr/local/sbin/lab-bootstrap.sh` manually once networking has settled.
- **Seed handling:** the seed VHDX contains a password hash and, until first boot, a spendable Tailscale key. Keep it private.

## Local-only paths

`infra/seed/*` (except the two `*.example.yaml` templates) and `infra/logs/` are gitignored. Transcripts and real seeds stay on the machine that built them.
