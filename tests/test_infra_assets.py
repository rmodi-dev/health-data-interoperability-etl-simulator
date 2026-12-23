"""Static checks on the provisioning assets (no Hyper-V or network required)."""

from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).resolve().parents[1]
INFRA = REPO_ROOT / "infra"


def test_seed_templates_carry_required_tokens() -> None:
    user_data = (INFRA / "seed" / "user-data.example.yaml").read_text(encoding="utf-8")
    meta_data = (INFRA / "seed" / "meta-data.example.yaml").read_text(encoding="utf-8")
    assert user_data.startswith("#cloud-config")
    for token in (
        "__SSH_PUBLIC_KEY__",
        "__TS_AUTHKEY__",
        "__CONSOLE_PASSWORD_HASH__",
        "__VM_NAME__",
        "__TIMEZONE__",
    ):
        assert token in user_data
    assert "__VM_NAME__" in meta_data
    assert "\t" not in user_data


def test_seed_template_declares_mgmt_netplan_dropin() -> None:
    raw = (INFRA / "seed" / "user-data.example.yaml").read_text(encoding="utf-8")
    parsed = yaml.safe_load(raw)
    paths = [w["path"] for w in parsed["write_files"]]
    assert "/etc/netplan/99-hios-mgmt.yaml" in paths
    for token in ("__MGMT_MAC__", "__MGMT_IP__", "__MGMT_PREFIX__"):
        assert token in raw
    # The drop-in must not carry a gateway: the default route stays on the DHCP NIC.
    block = raw.split("/etc/netplan/99-hios-mgmt.yaml", 1)[1]
    assert "gateway" not in block


def test_seed_disables_cloud_init_after_bootstrap() -> None:
    """Single-use seed model: removal is only safe once cloud-init is disabled."""
    raw = (INFRA / "seed" / "user-data.example.yaml").read_text(encoding="utf-8")
    assert "/etc/cloud/cloud-init.disabled" in raw


def test_build_seed_accepts_ed25519_keys() -> None:
    script = (INFRA / "build-seed.ps1").read_text(encoding="utf-8")
    assert "ssh-keygen -t ed25519" in script
    assert "ssh-ed25519" in script
    assert "CIDATA" in script


def test_build_seed_reuses_any_existing_key() -> None:
    """No project-specific key is required: SSH authenticates by key, not by name."""
    script = (INFRA / "build-seed.ps1").read_text(encoding="utf-8")
    assert "Get-Ed25519PublicKeys" in script
    assert ".ssh" in script
    assert "id_ed25519" in script


def test_build_seed_discovers_and_probes_mgmt_address() -> None:
    script = (INFRA / "build-seed.ps1").read_text(encoding="utf-8")
    assert "Get-LanContext" in script
    assert "Test-IpFree" in script
    assert "Get-NetNeighbor" in script
    assert "$MgmtIp" in script
    assert "GetAddressBytes" in script


def test_provision_adds_mgmt_nic_and_cleans_seed_by_default() -> None:
    script = (INFRA / "provision-vm.ps1").read_text(encoding="utf-8")
    assert "Read-Host" in script
    assert "Get-VMSwitch" in script
    assert "New-VMSwitch" in script
    assert "hios-u2604-" in script
    assert "C:\\Downloads" not in script
    assert "PLATFORM BOOTSTRAP OK" in script
    assert "Add-VMNetworkAdapter" in script
    assert "Get-SeedNetplanValues" in script
    assert "KeepSeed" in script
    assert "Remove-VMHardDiskDrive" in script
    assert "cloud-init.disabled" in script
    assert "Get-GuestTargets" in script
    assert "Get-TailnetPeerIp" in script


def test_seed_bootstrap_waits_for_dns() -> None:
    """First-boot resolver race: bootstrap must not install packages before DNS works."""
    raw = (INFRA / "seed" / "user-data.example.yaml").read_text(encoding="utf-8")
    assert "Wait for DNS" in raw
    assert "getent hosts" in raw


def test_seed_keeps_docker_networking_intact() -> None:
    """systemd-networkd must not own Docker's links, and ufw must allow forwarding."""
    raw = (INFRA / "seed" / "user-data.example.yaml").read_text(encoding="utf-8")
    assert "/etc/systemd/network/10-docker-unmanaged.network" in raw
    assert "Name=docker0 br-* veth*" in raw
    assert "Unmanaged=yes" in raw
    assert "ufw default allow routed" in raw
    # Docker's iptables chains must be re-inserted after ufw rebuilds its own.
    assert raw.index("ufw --force enable") < raw.index("systemctl restart docker")
