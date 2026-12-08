"""Auth administration CLI: `uv run python -m hios.auth bootstrap-admin`."""

from __future__ import annotations

import getpass
import sys

from hios.auth.bootstrap import ensure_admin
from hios.auth.service import AuthError
from hios.db.session import build_engine, build_session_factory, session_scope

USAGE = "usage: python -m hios.auth bootstrap-admin"


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if len(args) != 1 or args[0] != "bootstrap-admin":
        print(USAGE)
        return 2
    email = input("Admin email: ").strip()
    if not email:
        print("email is required")
        return 1
    password = getpass.getpass("Password (leave blank if the account already exists): ")
    if password:
        confirm = getpass.getpass("Confirm password: ")
        if password != confirm:
            print("passwords do not match")
            return 1
    try:
        with session_scope(build_session_factory(build_engine())) as session:
            user, action = ensure_admin(session, email=email, password=password or None)
    except AuthError as exc:
        print(f"error: {exc}")
        return 1
    print(f"{action}: {user.email} (role={user.role})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
