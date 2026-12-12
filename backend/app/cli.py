"""Administrative commands.

Usage (from backend/):
    python -m app.cli show-config
    python -m app.cli check-storage
    python -m app.cli bootstrap-admin --email admin@terramap.local
    python -m app.cli reset-password --email admin@terramap.local

Passwords are read from the terminal with getpass. They are never accepted
as command-line arguments, so they cannot leak into shell history.
"""

from __future__ import annotations

import argparse
import getpass
import sys

from app.core.config import get_settings
from app.core.errors import AppError
from app.modules.storage.factory import get_storage


def _read_password(prompt: str) -> str:
    first = getpass.getpass(prompt)
    second = getpass.getpass("Repeat password: ")
    if first != second:
        print("Passwords do not match.", file=sys.stderr)
        raise SystemExit(2)
    return first


def _session():
    from app.db.session import get_session_factory

    return get_session_factory()()


def cmd_show_config(_: argparse.Namespace) -> int:
    import json

    print(json.dumps(get_settings().describe(), indent=2))
    return 0


def cmd_check_storage(_: argparse.Namespace) -> int:
    storage = get_storage()
    ok = storage.verify_range_support()
    print(f"storage byte-range self-test: {'ok' if ok else 'FAILED'}")
    return 0 if ok else 1


def cmd_bootstrap_admin(args: argparse.Namespace) -> int:
    from app.modules.iam.service import bootstrap_admin

    settings = get_settings()
    if not settings.bootstrap_enabled:
        print(
            "Bootstrap is disabled. Set TERRAMAP_BOOTSTRAP_ENABLED=true for the first run.",
            file=sys.stderr,
        )
        return 2
    password = _read_password(f"Password for {args.email}: ")
    session = _session()
    try:
        actor = bootstrap_admin(
            session, email=args.email, password=password, settings=settings
        )
        session.commit()
    except AppError as exc:
        session.rollback()
        print(f"error: {exc.message}", file=sys.stderr)
        return 1
    finally:
        session.close()
    print(f"created admin {actor.email} ({actor.id})")
    print("Now set TERRAMAP_BOOTSTRAP_ENABLED=false and restart the API.")
    return 0


def cmd_reset_password(args: argparse.Namespace) -> int:
    from app.modules.iam.service import admin_reset_password

    settings = get_settings()
    password = _read_password(f"New password for {args.email}: ")
    session = _session()
    try:
        admin_reset_password(session, email=args.email, new_password=password, settings=settings)
        session.commit()
    except AppError as exc:
        session.rollback()
        print(f"error: {exc.message}", file=sys.stderr)
        return 1
    finally:
        session.close()
    print("password reset; all sessions for this user are revoked")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="terramap", description="TERRAMAP administration")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("show-config", help="print the non-secret configuration").set_defaults(
        func=cmd_show_config
    )
    sub.add_parser("check-storage", help="run the storage self-test").set_defaults(
        func=cmd_check_storage
    )

    bootstrap = sub.add_parser("bootstrap-admin", help="create the first administrator once")
    bootstrap.add_argument("--email", required=True)
    bootstrap.set_defaults(func=cmd_bootstrap_admin)

    reset = sub.add_parser("reset-password", help="offline administrative password reset")
    reset.add_argument("--email", required=True)
    reset.set_defaults(func=cmd_reset_password)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
