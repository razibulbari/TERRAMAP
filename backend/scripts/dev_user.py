"""Create or update a local development account.

Development utility only. It is not part of the application runtime and it
refuses to run outside the local environment.

Usage:
    python scripts/dev_user.py --email analyst@terramap.local --roles viewer,curator
"""

from __future__ import annotations

import argparse
import getpass
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import select  # noqa: E402

from app.core.config import get_settings  # noqa: E402
from app.core.security import hash_password, validate_password_strength  # noqa: E402
from app.db.session import get_session_factory  # noqa: E402
from app.modules.iam.models import Role, User, UserRole  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--email", required=True)
    parser.add_argument("--roles", default="viewer")
    parser.add_argument(
        "--password-stdin",
        action="store_true",
        help="read the password from stdin instead of the terminal (for scripted local setup)",
    )
    args = parser.parse_args()

    settings = get_settings()
    if settings.environment != "local":
        print("refused: this utility only runs with TERRAMAP_ENVIRONMENT=local", file=sys.stderr)
        return 2

    password = sys.stdin.readline().strip() if args.password_stdin else getpass.getpass("Password: ")
    problems = validate_password_strength(password, settings.password_min_length)
    if problems:
        print("; ".join(problems), file=sys.stderr)
        return 2

    roles = [role.strip() for role in args.roles.split(",") if role.strip()]
    session = get_session_factory()()
    try:
        for name in ("viewer", "analyst", "curator", "admin"):
            if session.get(Role, name) is None:
                session.add(Role(name=name, description=name))
        session.flush()

        user = session.scalars(
            select(User).where(User.email == args.email.strip().lower())
        ).first()
        if user is None:
            user = User(email=args.email.strip().lower(), password_hash=hash_password(password))
            session.add(user)
            session.flush()
        else:
            user.password_hash = hash_password(password)

        for role in roles:
            exists = session.scalars(
                select(UserRole).where(
                    UserRole.user_id == user.id, UserRole.role_name == role
                )
            ).first()
            if exists is None:
                session.add(UserRole(user_id=user.id, role_name=role))
        session.commit()
    finally:
        session.close()

    print(f"account ready: {args.email} roles={','.join(roles)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
