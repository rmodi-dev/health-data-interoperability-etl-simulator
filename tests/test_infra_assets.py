"""Static checks on the provisioning assets (no Hyper-V or network required)."""

from pathlib import Path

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


def test_provision_prompts_for_image_and_reuses_switch() -> None:
    script = (INFRA / "provision-vm.ps1").read_text(encoding="utf-8")
    assert "Read-Host" in script
    assert "Get-VMSwitch" in script
    assert "New-VMSwitch" in script
    assert "hios-u2604-" in script
    assert "C:\\Downloads" not in script
