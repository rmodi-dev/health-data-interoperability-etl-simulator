"""Unit test for the production dependency-closure audit."""

from hios.deps_audit import RUNTIME_REQUIRED, missing_runtime_packages


def test_missing_detection() -> None:
    complete = "\n".join(f"{name}==1.0" for name in sorted(RUNTIME_REQUIRED))
    assert missing_runtime_packages(complete) == []
    partial = "\n".join(
        f"{name}==1.0" for name in sorted(RUNTIME_REQUIRED) if name != "itsdangerous"
    )
    assert missing_runtime_packages(partial) == ["itsdangerous"]
    assert missing_runtime_packages("# comment\n\n-e .\n") == sorted(RUNTIME_REQUIRED)
