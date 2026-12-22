#!/usr/bin/env python3
"""Print a shell command that creates the test accounts on the stage server.

Run locally (no Django needed):

    python3 .claude/skills/stage-integration-test/scripts/make_accounts_command.py \
        [--config PATH] [--only staff,reviewer] [--skip-projects] [--reset-passwords]

It reads the accounts from config.local.json and prints a bash snippet with a
`python manage.py shell` heredoc. Copy the snippet to the stage server and run it in
the application's directory and environment. Nothing in this repo has to be deployed.

On the server the snippet:
- refuses to run unless the Wagtail site hostname, ALLOWED_HOSTS or
  WAGTAILADMIN_BASE_URL contains "stage" (QA_FORCE=1 overrides it);
- creates missing users with full name and exact groups (existing ones get their
  groups and name synced, never superuser);
- gives each new user a random password and prints it once; existing passwords are
  kept unless --reset-passwords was given;
- does everything in one transaction: any error leaves the database unchanged.

The snippet contains the account e-mails but no passwords.
"""

import argparse
import json
import pprint
import sys
from pathlib import Path

SKILL_DIR = Path(__file__).resolve().parent.parent
PROJECT_ROLES = {"finance", "approver", "contracting"}

SERVER_CODE = r'''
import os
import secrets

from django.contrib.auth.models import Group
from django.db import transaction
from wagtail.models import Site

from hypha.apply.users.models import User

from django.conf import settings

site = Site.objects.filter(is_default_site=True).first()
host = site.hostname if site else ""
# The Wagtail site record may carry the production hostname even on staging, so
# also look at the hosts this Django instance serves.
hosts = [host, *getattr(settings, "ALLOWED_HOSTS", []),
         str(getattr(settings, "WAGTAILADMIN_BASE_URL", "") or "")]
if not any("stage" in h for h in hosts) and os.environ.get("QA_FORCE") != "1":
    raise SystemExit(
        f"Refusing to run: no staging host in site hostname / ALLOWED_HOSTS / "
        f"WAGTAILADMIN_BASE_URL ({hosts!r}). Set QA_FORCE=1 only if you are sure "
        "this is staging."
    )

needed = {g for a in ACCOUNTS for g in a["groups"]}
existing = set(Group.objects.filter(name__in=needed).values_list("name", flat=True))
missing = needed - existing
if missing:
    raise SystemExit(f"Missing groups, nothing changed: {sorted(missing)}")

rows = []
with transaction.atomic():
    for a in ACCOUNTS:
        email = a["email"].strip()
        user = User.objects.filter(email__iexact=email).first()
        created = user is None
        if created:
            user = User.objects.create_user(email=email, full_name=a["full_name"])
        else:
            user.full_name = a["full_name"]
        notes = []
        if user.is_superuser:
            user.is_superuser = False
            notes.append("superuser removed")
        user.is_staff = "Staff Admin" in a["groups"]
        password = ""
        if created or RESET_PASSWORDS or not user.has_usable_password():
            password = secrets.token_urlsafe(15)
            user.set_password(password)
        user.is_active = True
        user.save()
        before = sorted(user.groups.values_list("name", flat=True))
        user.groups.set(Group.objects.filter(name__in=a["groups"]))
        after = sorted(a["groups"])
        if not created and before != after:
            notes.append(f"groups {before} -> {after}")
        rows.append((a["key"], email, "created" if created else "updated",
                     password or "(kept)", "; ".join(notes)))

print()
print(f"Site: {host}")
print(f"{'key':<14} {'status':<8} {'password':<22} email")
for key, email, status, password, notes in rows:
    print(f"{key:<14} {status:<8} {password:<22} {email}" + (f"  [{notes}]" if notes else ""))
print()
print("Save the passwords in the team password manager now; they are not stored anywhere else.")
print("If ENFORCE_TWO_FACTOR is on, each account sets up 2FA at first login.")
'''


def load_accounts(config_path: Path, only: set[str], skip_projects: bool):
    cfg = json.loads(config_path.read_text(encoding="utf-8"))
    out = []
    for key, acc in cfg.get("accounts", {}).items():
        if key.startswith("_") or not isinstance(acc, dict):
            continue
        if only and key not in only:
            continue
        if skip_projects and key in PROJECT_ROLES:
            continue
        email = (acc.get("login") or "").strip()
        if not email:
            print(f"skip {key}: empty login", file=sys.stderr)
            continue
        groups = [g.strip() for g in str(acc.get("groups", "")).split(",") if g.strip()]
        if not groups:
            sys.exit(f"{key}: no groups in config")
        if "Staff Admin" in groups and "Staff" not in groups:
            sys.exit(f"{key}: Staff Admin requires Staff as well")
        out.append(
            {
                "key": key,
                "email": email,
                "full_name": acc.get("full_name") or f"QA {key}",
                "groups": groups,
            }
        )
    if not out:
        sys.exit("no accounts selected")
    return out


def main():
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("--config", type=Path, default=SKILL_DIR / "config.local.json")
    p.add_argument("--only", default="", help="comma-separated account keys")
    p.add_argument("--skip-projects", action="store_true",
                   help="leave out finance, approver, contracting")
    p.add_argument("--reset-passwords", action="store_true",
                   help="give existing accounts a new random password too")
    args = p.parse_args()

    only = {k.strip() for k in args.only.split(",") if k.strip()}
    accounts = load_accounts(args.config, only, args.skip_projects)

    code = (
        f"ACCOUNTS = {pprint.pformat(accounts, sort_dicts=False, width=88)}\n"
        f"RESET_PASSWORDS = {args.reset_passwords!r}\n" + SERVER_CODE
    )
    print("# Run on the stage server, in the Hypha app directory and environment")
    print("# (same place where you would run `python manage.py migrate`). If `python` there")
    print("# is not the app's interpreter, use `uv run python`, the venv's python, or")
    print("# `docker compose exec -T <service> python manage.py shell` instead.")
    print("python manage.py shell <<'HYPHA_QA_ACCOUNTS'")
    print(code.strip())
    print("HYPHA_QA_ACCOUNTS")


if __name__ == "__main__":
    main()
