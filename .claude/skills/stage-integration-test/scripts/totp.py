#!/usr/bin/env python3
"""TOTP codes for the stage TEST accounts, from secrets kept in config.local.json.

Staging enforces 2FA for every role. When the agent sets up 2FA for a test account,
it stores that account's otpauth secret here and later computes the codes itself.
Only for test accounts on staging: never store a real person's or a production
secret here. config.local.json is git-ignored; treat it as a key to the test accounts.

  save   (--email ADDR | --account KEY) --otpauth -     read the otpauth:// URL from stdin
  code   (--email ADDR | --account KEY)                  print the current 6-digit code
  backup (--email ADDR | --account KEY) --add CODE ...   store backup codes
  backup (--email ADDR | --account KEY) --pop            print one backup code and drop it
  list                                                   which accounts have a secret

Secrets are never printed. `code` waits for the next time window when fewer than 5
seconds are left, so the code does not expire while it is being typed.
"""

import argparse
import base64
import hashlib
import hmac
import json
import os
import struct
import sys
import time
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

CONFIG = Path(
    os.environ.get("HYPHA_QA_CONFIG")
    or Path(__file__).resolve().parent.parent / "config.local.json"
)


def load():
    if not CONFIG.exists():
        sys.exit(f"{CONFIG} not found")
    return json.loads(CONFIG.read_text(encoding="utf-8"))


def store(cfg):
    tmp = CONFIG.with_suffix(".tmp")
    tmp.write_text(json.dumps(cfg, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.chmod(tmp, 0o600)
    tmp.replace(CONFIG)


def resolve_email(cfg, args):
    if args.email:
        return args.email.strip().lower()
    acc = cfg.get("accounts", {}).get(args.account)
    if not isinstance(acc, dict) or not acc.get("login"):
        sys.exit(f"no login for account {args.account!r} in config")
    return acc["login"].strip().lower()


def parse_otpauth(url: str) -> dict:
    u = urlparse(url.strip())
    if u.scheme != "otpauth" or u.netloc != "totp":
        sys.exit("not an otpauth://totp/ URL")
    q = {k: v[0] for k, v in parse_qs(u.query).items()}
    secret = q.get("secret", "").replace(" ", "").upper()
    if not secret:
        sys.exit("otpauth URL has no secret")
    algo = q.get("algorithm", "SHA1").upper()
    if algo not in ("SHA1", "SHA256", "SHA512"):
        sys.exit(f"unsupported algorithm {algo}")
    return {
        "secret": secret,
        "digits": int(q.get("digits", 6)),
        "period": int(q.get("period", 30)),
        "algorithm": algo,
        "label": unquote(u.path.lstrip("/")),
    }


def totp(entry: dict, at: float) -> str:
    secret = entry["secret"]
    key = base64.b32decode(secret + "=" * (-len(secret) % 8), casefold=True)
    counter = int(at // entry["period"])
    digest = hmac.new(key, struct.pack(">Q", counter), getattr(hashlib, entry["algorithm"].lower())).digest()
    offset = digest[-1] & 0x0F
    value = struct.unpack(">I", digest[offset : offset + 4])[0] & 0x7FFFFFFF
    return str(value % 10 ** entry["digits"]).zfill(entry["digits"])


def main():
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = p.add_subparsers(dest="cmd", required=True)
    for name in ("save", "code", "backup"):
        sp = sub.add_parser(name)
        g = sp.add_mutually_exclusive_group(required=True)
        g.add_argument("--email")
        g.add_argument("--account")
        if name == "save":
            sp.add_argument("--otpauth", required=True, help="'-' to read from stdin")
        if name == "backup":
            b = sp.add_mutually_exclusive_group(required=True)
            b.add_argument("--add", nargs="+")
            b.add_argument("--pop", action="store_true")
    sub.add_parser("list")
    args = p.parse_args()

    cfg = load()
    secrets = cfg.setdefault("totp", {})

    if args.cmd == "list":
        for email, e in sorted(secrets.items()):
            if email.startswith("_"):
                continue
            print(f"{email}: secret={'yes' if e.get('secret') else 'no'}, "
                  f"backup codes left={len(e.get('backup', []))}")
        return

    email = resolve_email(cfg, args)
    if args.cmd == "save":
        url = sys.stdin.read() if args.otpauth == "-" else args.otpauth
        entry = parse_otpauth(url)
        entry["backup"] = secrets.get(email, {}).get("backup", [])
        secrets[email] = entry
        secrets.setdefault(
            "_comment",
            "TOTP secrets of stage TEST accounts only (scripts/totp.py). Never real or production accounts.",
        )
        store(cfg)
        print(f"saved TOTP secret for {email} ({entry['digits']} digits, {entry['period']}s)")
        return

    entry = secrets.get(email)
    if args.cmd == "backup":
        if entry is None:
            entry = secrets[email] = {}
        if args.add:
            entry["backup"] = entry.get("backup", []) + [c.strip() for c in args.add if c.strip()]
            store(cfg)
            print(f"stored {len(args.add)} backup code(s) for {email}")
        else:
            codes = entry.get("backup", [])
            if not codes:
                sys.exit(f"no backup codes left for {email}")
            code = codes.pop(0)
            store(cfg)
            print(code)
        return

    if not entry or not entry.get("secret"):
        sys.exit(f"no TOTP secret for {email}: set up 2FA and run `save` first")
    now = time.time()
    left = entry["period"] - now % entry["period"]
    if left < 5:
        time.sleep(left + 0.5)
        now = time.time()
        left = entry["period"] - now % entry["period"]
    print(totp(entry, now))
    print(f"valid for {int(left)}s", file=sys.stderr)


if __name__ == "__main__":
    main()
