"""Interactive Flask CLI commands (create-admin, seed-local, init-indexes)."""

from __future__ import annotations

import getpass

import click
from flask import current_app
from pymongo.errors import DuplicateKeyError

from backend.db_indexes import ensure_indexes
from backend.extensions import get_db
from backend.security import (
    hash_password,
    is_valid_email,
    is_valid_username,
    normalize_email,
    normalize_username,
    utcnow,
    validate_password_strength,
)
from backend.services.audit_service import log_audit
from backend.services.problem_service import seed_sum_of_two_integers


def register_cli(app) -> None:
    @app.cli.command("init-indexes")
    def init_indexes_cmd():
        """Create all required MongoDB indexes idempotently."""
        ensure_indexes(get_db())
        click.echo("MongoDB indexes ensured.")

    @app.cli.command("create-admin")
    def create_admin_cmd():
        """Interactively create an administrator account (no default credentials)."""
        email = normalize_email(click.prompt("Admin email"))
        if not is_valid_email(email):
            raise click.ClickException("Invalid email address.")
        username = click.prompt("Admin username").strip()
        if not is_valid_username(username):
            raise click.ClickException("Username must be 3–32 characters (letters, digits, '.', '_', '-').")
        full_name = click.prompt("Full name", default=username).strip()
        password = getpass.getpass("Password (hidden): ")
        confirm = getpass.getpass("Confirm password (hidden): ")
        if password != confirm:
            raise click.ClickException("Passwords do not match.")
        pw_err = validate_password_strength(password)
        if pw_err:
            raise click.ClickException(pw_err)

        db = get_db()
        ensure_indexes(db)
        now = utcnow()
        doc = {
            "email": email,
            "email_norm": email,
            "username": username,
            "username_norm": normalize_username(username),
            "full_name": full_name,
            "display_name": full_name,
            "show_in_public_standings": False,
            "password_hash": hash_password(password),
            "role": "admin",
            "faculty_status": None,
            "status": "active",
            "email_verified": True,
            "created_at": now,
            "verified_at": now,
        }
        try:
            res = db.users.insert_one(doc)
        except DuplicateKeyError as exc:
            raise click.ClickException("An account with that email or username already exists.") from exc

        log_audit(db, res.inserted_id, "admin.cli_created", "user", res.inserted_id, {}, actor_role="admin")
        click.echo(f"Created admin account '{username}' ({email}).")

    @app.cli.command("seed-local")
    def seed_local_cmd():
        """Seed the local 'Sum of Two Integers' sample problem (refuses production)."""
        if current_app.config.get("APP_ENV") == "production":
            raise click.ClickException("Refusing to seed production database.")
        db = get_db()
        ensure_indexes(db)
        try:
            result = seed_sum_of_two_integers()
        except RuntimeError as exc:
            raise click.ClickException(str(exc)) from exc
        if result["seeded"]:
            click.echo(f"Seeded '{result['title']}' (id={result['problem_id']}).")
        else:
            click.echo(f"Already present: '{result['title']}' (id={result['problem_id']}).")

    @app.cli.command("bootstrap-admin")
    def bootstrap_admin_cmd():
        """Idempotently provision the initial admin account from BOOTSTRAP_ADMIN_* env vars."""
        from backend.services.auth_service import ensure_bootstrap_admin
        db = get_db()
        ensure_indexes(db)
        res = ensure_bootstrap_admin(db, current_app.config)
        click.echo(f"bootstrap-admin result: created={res['created']} reason={res['reason']}")

    @app.cli.command("seed-beginner-problems")
    @click.option("--admin", "admin_ident", default=None, help="Admin username or email that owns the seeded problems.")
    def seed_beginner_problems_cmd(admin_ident: str | None):
        """Idempotently add and publish the 5 Basic Programming beginner problems."""
        from backend.services.problem_service import seed_beginner_problems

        db = get_db()
        ensure_indexes(db)
        try:
            results = seed_beginner_problems(admin_identifier=admin_ident)
        except RuntimeError as exc:
            raise click.ClickException(str(exc)) from exc
        for item in results:
            verb = "Created & published" if item["created"] else "Already exists (skipped)"
            click.echo(f"{verb}: {item['title']} (id={item['problem_id']}, status={item['status']})")

