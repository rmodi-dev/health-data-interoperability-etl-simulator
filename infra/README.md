# VM infrastructure

Hyper-V provisioning for the project's Ubuntu 26.04 lab VM. The provisioning scripts and cloud-init seed templates are added with the infrastructure stage; this directory's layout is:

```
infra/
├── build-seed.ps1        # builds cloud-init seed (prompts for Tailscale auth key)
├── provision-vm.ps1      # creates the VM (prompts for the cloud-image VHDX path)
├── README.md
├── seed/                 # real seeds are local-only; *.example.yaml templates are tracked
└── logs/                 # provisioning transcripts; local-only
```

Conventions: VM names follow `hios-u2604-a01…a99`, then `b01…` (next free name is chosen automatically); the VM user is `hios` with an ed25519 SSH key; an existing external vSwitch with internet connectivity is reused, otherwise one is created; the Ubuntu cloud-image VHDX path and the Tailscale auth key (single-use, 1-day expiry, non-ephemeral) are prompted at run time and never hard-coded. Real seeds and logs are gitignored.
