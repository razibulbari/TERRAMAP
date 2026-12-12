"""Identity: users, roles, sessions, API keys.

Revision ID: 0003
Revises: 0002
"""

from __future__ import annotations

from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE user_account (
            id              uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            email           varchar(320) NOT NULL UNIQUE,
            password_hash   text NOT NULL,
            display_name    varchar(200),
            is_active       boolean NOT NULL DEFAULT true,
            is_service      boolean NOT NULL DEFAULT false,
            failed_attempts integer NOT NULL DEFAULT 0,
            locked_until    timestamptz,
            last_login_at   timestamptz,
            created_at      timestamptz NOT NULL DEFAULT now(),
            updated_at      timestamptz NOT NULL DEFAULT now()
        )
        """
    )

    op.execute(
        """
        CREATE TABLE role (
            name        varchar(32) PRIMARY KEY,
            description text,
            created_at  timestamptz NOT NULL DEFAULT now(),
            CONSTRAINT role_name_valid
                CHECK (name IN ('viewer','analyst','curator','admin'))
        )
        """
    )

    op.execute(
        """
        CREATE TABLE user_role (
            user_id    uuid NOT NULL REFERENCES user_account(id) ON DELETE CASCADE,
            role_name  varchar(32) NOT NULL REFERENCES role(name) ON DELETE CASCADE,
            granted_at timestamptz NOT NULL DEFAULT now(),
            PRIMARY KEY (user_id, role_name)
        )
        """
    )

    op.execute(
        """
        CREATE TABLE auth_session (
            id           uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            user_id      uuid NOT NULL REFERENCES user_account(id) ON DELETE CASCADE,
            token_digest varchar(64) NOT NULL UNIQUE,
            created_at   timestamptz NOT NULL DEFAULT now(),
            expires_at   timestamptz NOT NULL,
            revoked_at   timestamptz,
            user_agent   varchar(400),
            ip_address   varchar(64)
        )
        """
    )
    op.execute("CREATE INDEX ix_auth_session_user_id ON auth_session (user_id)")

    op.execute(
        """
        CREATE TABLE api_key (
            id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            name        varchar(120) NOT NULL,
            key_digest  varchar(64) NOT NULL UNIQUE,
            scope       varchar(32) NOT NULL DEFAULT 'viewer',
            created_by  uuid REFERENCES user_account(id) ON DELETE SET NULL,
            created_at  timestamptz NOT NULL DEFAULT now(),
            expires_at  timestamptz,
            revoked_at  timestamptz
        )
        """
    )


def downgrade() -> None:
    for table in ("api_key", "auth_session", "user_role", "role", "user_account"):
        op.execute(f"DROP TABLE IF EXISTS {table}")
