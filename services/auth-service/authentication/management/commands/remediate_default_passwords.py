"""
One-off incident remediation: fix accounts whose password was silently set to
a stale/wrong "default password" value.

Background (2026-12): STUDENT_DEFAULT_PASSWORD, ADMIN_DEFAULT_PASSWORD and
SUPERADMIN_DEFAULT_PASSWORD in production's auth-service/.env had drifted away
from their documented values to random strings, with nothing else in the
system (docs, IT-portal UI, frontend text) aware of the change. Every account
created or password-reset while the wrong value was live ended up with that
wrong value as its real password, while IT staff and students kept assuming
the documented default -- producing "invalid credentials" for those accounts
specifically, not fixed by a normal reset (which just re-applies whatever is
currently live).

Restoring the env var alone does not fix accounts that already got the wrong
value baked in as their actual (hashed) password -- this command finds and
fixes exactly those accounts, and no others.

This command never hardcodes a real password value in source. The "wrong"
value to search for is entered interactively (hidden input, not an argument,
not logged, not committed) each time it's run; the "correct" value is always
read live from the role's *_DEFAULT_PASSWORD setting, never baked in here.

Usage (run once per role):
    # Safe by default: reports what WOULD change, writes nothing.
    python manage.py remediate_default_passwords --role student

    # Apply the fix for real.
    python manage.py remediate_default_passwords --role student --execute
"""
import getpass
import logging

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError

User = get_user_model()
logger = logging.getLogger(__name__)

ROLE_SETTINGS = {
    "student": "STUDENT_DEFAULT_PASSWORD",
    "admin": "ADMIN_DEFAULT_PASSWORD",
    "super_admin": "SUPERADMIN_DEFAULT_PASSWORD",
}


class Command(BaseCommand):
    help = (
        "Find accounts of one role whose current password matches a known-wrong "
        "default password value (entered interactively) and reset them to the "
        "role's live correct default. Dry-run unless --execute is passed. "
        "See module docstring for incident background."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--role",
            choices=list(ROLE_SETTINGS),
            required=True,
            help="Which account role to scan: student, admin, or super_admin.",
        )
        parser.add_argument(
            "--execute",
            action="store_true",
            help="Actually apply the fix. Without this flag, only reports what would change.",
        )

    def handle(self, *args, **options):
        role = options["role"]
        execute = options["execute"]
        setting_name = ROLE_SETTINGS[role]
        correct_value = getattr(settings, setting_name)

        wrong_value = getpass.getpass(
            f"Known-wrong password value to search for, role={role} (hidden input): "
        )
        if not wrong_value:
            raise CommandError("A wrong-value to search for is required.")
        if wrong_value == correct_value:
            raise CommandError(
                f"The value you entered matches the current live {setting_name}. "
                f"Nothing to remediate -- did you mean to enter the OLD/wrong value?"
            )

        mode = "EXECUTE (writing changes)" if execute else "DRY RUN (no changes will be made)"
        self.stdout.write(self.style.WARNING(f"=== remediate_default_passwords role={role} -- {mode} ===\n"))

        queryset = User.objects.filter(role=role).order_by("id")
        examined = 0
        affected = []

        for user in queryset.iterator(chunk_size=200):
            examined += 1
            if user.check_password(wrong_value):
                affected.append(user)

        self.stdout.write(f"examined={examined} affected={len(affected)}")
        for user in affected:
            identifier = user.student_id or user.email
            self.stdout.write(f"    - {identifier} (id={user.id}, is_active={user.is_active})")

        if execute and affected:
            for user in affected:
                old_token_version = user.token_version
                user.set_password(correct_value)
                user.force_password_change = True
                user.token_version += 1
                user.save(update_fields=["password", "force_password_change", "token_version", "updated_at"])
                logger.warning(
                    "SECURITY AUDIT: remediate_default_passwords reset password for "
                    "role=%s identifier=%s id=%s -- token_version %s -> %s "
                    "(stale default-password drift incident, 2026-12).",
                    role, user.student_id or user.email, user.id,
                    old_token_version, user.token_version,
                )

        self.stdout.write("")
        if execute:
            self.stdout.write(self.style.SUCCESS(
                f"Done. Examined {examined} {role} accounts, fixed {len(affected)}. "
                f"Fixed accounts must change their password on next login "
                f"(force_password_change=True) and all their prior sessions/tokens were invalidated."
            ))
        else:
            self.stdout.write(self.style.WARNING(
                f"Dry run complete. Examined {examined} {role} accounts, "
                f"{len(affected)} would be fixed. Re-run with --execute to apply."
            ))
