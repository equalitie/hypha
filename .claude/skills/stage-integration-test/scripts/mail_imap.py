#!/usr/bin/env python3
"""Read the stage test mailbox over IMAP, read-only, for the integration tests.

Settings come from config.local.json -> mail.imap (host, port, ssl, user, folder).
The password is taken from the HYPHA_QA_IMAP_PASSWORD environment variable, or else
from mail.imap.password in config.local.json. It is never printed.

The mailbox is opened read-only and bodies are fetched with BODY.PEEK, so nothing is
marked as read or changed for the people who also use this mailbox.

Commands (all print plain text for the agent):

  wait   --to ADDR [--subject TEXT] [--since 10m|ISO] [--timeout 180] [--links]
         Wait for the newest message to ADDR (exact address, case-insensitive,
         plus part included) newer than --since. Prints its summary, the empty-
         substitution check and, with --links, the links in it.
  list   [--to ADDR] [--since 60m]      Summaries of recent messages.
  show   UID [--links]                  Summary and text body of one message.
  check  UID [--expect TEXT ...]        Only the empty-substitution check.
  diag                                  Folders, counts, dates; no addresses or subjects.
  selftest                              Send ONE letter to <user>+selftest@ via mail.smtp, wait.

Exit codes: 0 found/ok, 1 not found or check failed, 2 configuration or IMAP error.

Links from mail (login, password reset, activation) are secrets: open them in the
browser, never write them into results.json, bugs.jsonl, reports or chat. Without
--links they are printed as [link] with only the path's first segment.
"""

import argparse
import email
import email.policy
import imaplib
import json
import os
import re
import smtplib
import sys
import time
from datetime import UTC, datetime, timedelta
from email.message import EmailMessage
from email.utils import format_datetime, getaddresses, make_msgid, parsedate_to_datetime
from html.parser import HTMLParser
from pathlib import Path

CONFIG = Path(
    os.environ.get("HYPHA_QA_CONFIG")
    or Path(__file__).resolve().parent.parent / "config.local.json"
)
SCAN_LAST = 300  # how many newest messages of the SINCE window to look at

# Signs that a template variable rendered empty or was not rendered at all.
EMPTY_SUBST = [
    (re.compile(r"(?i)\bthe\s+['\u2019]s\b"), "organization name empty before 's"),
    (re.compile(r"(?i)\b(on|at|from|to|of)\s+['\u2019]s\b"), "name empty before 's"),
    (re.compile(r"(?i)\bactive for\s+(days|minutes|hours)?\s*[.,]"), "timeout empty"),
    (re.compile(r"(?i)\bfor\s{2,}(days|minutes|hours)\b"), "number empty before unit"),
    (re.compile(r"\{\{|\}\}|\{%|%\}"), "unrendered template tag"),
    (re.compile(r"\bNone\b"), "None rendered"),
    (re.compile(r"(?i)\b(dear|hi|hello)\s+,"), "empty name in greeting"),
    (re.compile(r"\[\s*\]|\(\s*\)"), "empty brackets"),
    (re.compile(r"https?://(?:/|\s|$)"), "URL without host"),
]
URL_RE = re.compile(r"https?://[^\s<>\"')\]]+")


class _Text(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts, self.links, self._skip = [], [], 0

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style"):
            self._skip += 1
        if tag == "a":
            href = dict(attrs).get("href")
            if href:
                self.links.append(href)
        if tag in ("br", "p", "div", "tr", "li", "h1", "h2", "h3"):
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in ("script", "style") and self._skip:
            self._skip -= 1

    def handle_data(self, data):
        if not self._skip:
            self.parts.append(data)


def html_to_text(html: str):
    p = _Text()
    p.feed(html)
    text = re.sub(r"[ \t]+\n", "\n", "".join(p.parts))
    return re.sub(r"\n{3,}", "\n\n", text).strip(), p.links


def die(msg, code=2):
    print(f"ERROR: {msg}", file=sys.stderr)
    sys.exit(code)


def load_settings():
    if not CONFIG.exists():
        die(f"{CONFIG} not found")
    mail = json.loads(CONFIG.read_text(encoding="utf-8")).get("mail", {})
    if mail.get("method") != "imap":
        die("mail.method is not 'imap' in config.local.json: mail steps are Blocked")
    imap = mail.get("imap") or {}
    for key in ("host", "user"):
        if not imap.get(key):
            die(f"mail.imap.{key} is empty in config.local.json")
    password = os.environ.get("HYPHA_QA_IMAP_PASSWORD") or imap.get("password")
    if not password:
        die("no IMAP password: set HYPHA_QA_IMAP_PASSWORD or mail.imap.password")
    return imap, password


def imap_smtp(user):
    mail = json.loads(CONFIG.read_text(encoding="utf-8")).get("mail", {})
    return mail.get("smtp") or {}


def connect(imap, password):
    port = int(imap.get("port") or (993 if imap.get("ssl", True) else 143))
    try:
        if imap.get("ssl", True):
            conn = imaplib.IMAP4_SSL(imap["host"], port, timeout=30)
        else:
            conn = imaplib.IMAP4(imap["host"], port, timeout=30)
            conn.starttls()
        conn.login(imap["user"], password)
        typ, _ = conn.select(imap.get("folder") or "INBOX", readonly=True)
        if typ != "OK":
            die(f"cannot open folder {imap.get('folder') or 'INBOX'}")
    except (imaplib.IMAP4.error, OSError) as e:
        # Never echo the password; IMAP error texts do not contain it.
        die(f"IMAP: {e}")
    return conn


def parse_since(value: str | None) -> datetime:
    if not value:
        return datetime.now(UTC) - timedelta(minutes=30)
    m = re.fullmatch(r"(\d+)([smhd])", value.strip())
    if m:
        unit = {"s": "seconds", "m": "minutes", "h": "hours", "d": "days"}[m.group(2)]
        return datetime.now(UTC) - timedelta(**{unit: int(m.group(1))})
    dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)


def recipients(msg) -> set[str]:
    fields = []
    for h in ("To", "Cc", "Delivered-To", "X-Original-To", "Envelope-To"):
        fields += msg.get_all(h, [])
    return {addr.lower() for _, addr in getaddresses([str(f) for f in fields]) if addr}


def msg_date(msg) -> datetime | None:
    try:
        dt = parsedate_to_datetime(str(msg.get("Date")))
        return dt if dt.tzinfo else dt.replace(tzinfo=UTC)
    except (TypeError, ValueError):
        return None


def fetch(conn, uids, what):
    out = {}
    for uid in uids:
        typ, data = conn.uid("FETCH", uid, f"({what})")
        if typ != "OK":
            continue
        raw = b"".join(part[1] for part in data if isinstance(part, tuple))
        out[uid.decode() if isinstance(uid, bytes) else uid] = email.message_from_bytes(
            raw, policy=email.policy.default
        )
    return out


def candidates(conn, since: datetime):
    day = since.astimezone(UTC).strftime("%d-%b-%Y")
    typ, data = conn.uid("SEARCH", None, "SINCE", day)
    if typ != "OK":
        die("IMAP SEARCH failed")
    uids = data[0].split()[-SCAN_LAST:]
    headers = fetch(conn, uids, "BODY.PEEK[HEADER]")
    rows = []
    for uid, msg in headers.items():
        dt = msg_date(msg)
        if dt and dt >= since:
            rows.append((dt, uid, msg))
    rows.sort(key=lambda r: r[0], reverse=True)
    return rows


def bodies(msg):
    text, html, links = "", "", []
    part = msg.get_body(preferencelist=("plain",))
    if part:
        text = part.get_content()
    part = msg.get_body(preferencelist=("html",))
    if part:
        html = part.get_content()
        html_text, hrefs = html_to_text(html)
        links = [h for h in hrefs if h.lower().startswith(("http://", "https://"))]
        if not text:
            text = html_text
    links += URL_RE.findall(text)
    seen, uniq = set(), []
    for link in links:
        link = link.rstrip(".,;")
        if link not in seen:
            seen.add(link)
            uniq.append(link)
    return text, html, uniq


def mask_link(link: str) -> str:
    m = re.match(r"(https?://[^/]+)(/[^/?#]*)?", link)
    return f"[link {m.group(1)}{m.group(2) or ''}/...]" if m else "[link]"


def mask_text(text: str) -> str:
    return URL_RE.sub(lambda m: mask_link(m.group(0)), text)


def check(text: str, html: str, expect: list[str]):
    problems = []
    # Mask links before cutting context, so no piece of a token is ever printed.
    plain = mask_text(text + "\n" + (html_to_text(html)[0] if html else ""))
    for pattern, label in EMPTY_SUBST:
        hits = list(pattern.finditer(plain))
        if hits:
            m = hits[0]
            ctx = plain[max(0, m.start() - 30) : m.end() + 30].replace("\n", " ")
            more = f" (+{len(hits) - 1} more)" if len(hits) > 1 else ""
            problems.append(f"{label}: ...{ctx}...{more}")
    for needed in expect:
        if needed.lower() not in plain.lower():
            problems.append(f"expected text missing: {needed!r}")
    return problems


def summary(uid, msg):
    dt = msg_date(msg)
    when = dt.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ") if dt else "?"
    to = ", ".join(sorted(recipients(msg)))
    return f"uid={uid} date={when} from={msg.get('From')} to={to} subject={msg.get('Subject')!r}"


def print_links(links, show):
    if not links:
        print("links: none")
        return
    if show:
        print("links (secrets: open them, never record them):")
        for link in links:
            print(f"  {link}")
    else:
        print("links: " + ", ".join(mask_link(x) for x in links) + "  (use --links to see them)")


def cmd_wait(conn, args):
    since = parse_since(args.since)
    target = args.to.lower()
    deadline = time.monotonic() + args.timeout
    while True:
        for _, uid, head in candidates(conn, since):
            if target not in recipients(head):
                continue
            if args.subject and args.subject.lower() not in str(head.get("Subject", "")).lower():
                continue
            msg = fetch(conn, [uid.encode()], "BODY.PEEK[]")[uid]
            text, html, links = bodies(msg)
            print(summary(uid, msg))
            problems = check(text, html, args.expect)
            print("check: ok" if not problems else "check: PROBLEMS")
            for p in problems:
                print(f"  - {p}")
            print_links(links, args.links)
            return 0 if not problems else 1
        if time.monotonic() >= deadline:
            print(f"NOT FOUND: no message to {args.to} since "
                  f"{since.strftime('%Y-%m-%dT%H:%M:%SZ')} within {args.timeout}s")
            return 1
        time.sleep(min(10, max(1, deadline - time.monotonic())))
        conn.noop()
        conn.select(args.folder, readonly=True)  # refresh the view of new mail


def cmd_list(conn, args):
    rows = candidates(conn, parse_since(args.since or "60m"))
    target = (args.to or "").lower()
    n = 0
    for _, uid, head in rows:
        if target and target not in recipients(head):
            continue
        print(summary(uid, head))
        n += 1
    print(f"{n} message(s)")
    return 0 if n else 1


def cmd_show(conn, args):
    msgs = fetch(conn, [args.uid.encode()], "BODY.PEEK[]")
    if args.uid not in msgs:
        die(f"uid {args.uid} not found", 1)
    msg = msgs[args.uid]
    text, _, links = bodies(msg)
    print(summary(args.uid, msg))
    print("-" * 60)
    print(text if args.links else mask_text(text))
    print("-" * 60)
    print_links(links, args.links)
    return 0


def cmd_check(conn, args):
    msgs = fetch(conn, [args.uid.encode()], "BODY.PEEK[]")
    if args.uid not in msgs:
        die(f"uid {args.uid} not found", 1)
    text, html, _ = bodies(msgs[args.uid])
    problems = check(text, html, args.expect)
    print(summary(args.uid, msgs[args.uid]))
    print("check: ok" if not problems else "check: PROBLEMS")
    for p in problems:
        print(f"  - {p}")
    return 0 if not problems else 1


def cmd_diag(conn, args):
    """Mailbox structure only: folders, counts, dates. No addresses or subjects."""
    typ, folders = conn.list()
    print("folders:")
    for line in folders or []:
        raw = line.decode(errors="replace") if isinstance(line, bytes) else str(line)
        m = re.search(r'"([^"]+)"\s*$|(\S+)\s*$', raw)
        name = (m.group(1) or m.group(2)) if m else raw
        typ, st = conn.status(f'"{name}"', "(MESSAGES UNSEEN)")
        print(f"  {name}: {st[0].decode(errors='replace') if typ == 'OK' else 'n/a'}")
    conn.select(args.folder, readonly=True)
    typ, data = conn.uid("SEARCH", None, "ALL")
    uids = data[0].split() if typ == "OK" else []
    print(f"{args.folder}: {len(uids)} message(s) in total")
    for days in (1, 7, 30):
        day = (datetime.now(UTC) - timedelta(days=days)).strftime("%d-%b-%Y")
        typ, d = conn.uid("SEARCH", None, "SINCE", day)
        print(f"  server SINCE {day} ({days}d): {len(d[0].split()) if typ == 'OK' else 'n/a'}")
    user_local = args.user.split("@")[0].lower()
    print("newest messages (uid, Date header, INTERNALDATE, recipients):")
    for uid in uids[-10:]:
        typ, d = conn.uid("FETCH", uid, "(INTERNALDATE BODY.PEEK[HEADER])")
        meta = b"".join(x[0] for x in d if isinstance(x, tuple)).decode(errors="replace")
        raw = b"".join(x[1] for x in d if isinstance(x, tuple))
        msg = email.message_from_bytes(raw, policy=email.policy.default)
        dt = msg_date(msg)
        internal = re.search(r'INTERNALDATE "([^"]+)"', meta)
        rcpt = recipients(msg)
        plus = sum(1 for a in rcpt if a.startswith(user_local + "+"))
        print(f"  {uid.decode()}: date={'ok ' + dt.strftime('%Y-%m-%d %H:%M %z') if dt else 'UNPARSED'}"
              f" internal={internal.group(1) if internal else '?'}"
              f" recipients={len(rcpt)} plus-addressed={plus}")
    return 0


def cmd_selftest(conn, args):
    """Send one letter from the mailbox to <user>+selftest@ over its SMTP, wait for it.

    Checks that the mailbox can send, receives plus addresses, and that IMAP sees new
    mail. Sends exactly one message, to the mailbox itself.
    """
    smtp = args.smtp
    if not smtp.get("host"):
        die("mail.smtp.host is empty in config.local.json")
    local, domain = args.user.split("@", 1)
    to = f"{local}+selftest@{domain}"
    started = datetime.now(UTC) - timedelta(seconds=5)
    msg = EmailMessage()
    msg["From"] = args.user
    msg["To"] = to
    msg["Subject"] = f"[QA selftest {started.strftime('%Y%m%d-%H%M%S')}] plus-address delivery check"
    msg["Date"] = format_datetime(datetime.now(UTC))
    msg["Message-ID"] = make_msgid(domain=domain)
    msg.set_content("Automatic check of the stage test mailbox. No action needed.")
    port = int(smtp.get("port") or 587)
    try:
        if smtp.get("ssl"):
            server = smtplib.SMTP_SSL(smtp["host"], port, timeout=30)
        else:
            server = smtplib.SMTP(smtp["host"], port, timeout=30)
            if smtp.get("starttls", True):
                server.starttls()
        server.login(smtp.get("user") or args.user, args.password)
        server.send_message(msg)
        server.quit()
    except (smtplib.SMTPException, OSError) as e:
        die(f"SMTP: {e}")
    print(f"sent 1 message to {to} via {smtp['host']}:{port}")
    args.to, args.subject, args.links, args.expect = to, "QA selftest", False, []
    args.since = started.isoformat()
    return cmd_wait(conn, args)


def main():
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = p.add_subparsers(dest="cmd", required=True)
    w = sub.add_parser("wait")
    w.add_argument("--to", required=True)
    w.add_argument("--subject")
    w.add_argument("--since", help="10m, 2h or ISO time (UTC); default 30m")
    w.add_argument("--timeout", type=int, default=180)
    w.add_argument("--links", action="store_true")
    w.add_argument("--expect", action="append", default=[],
                   help="text that must be in the mail, e.g. the organization name")
    li = sub.add_parser("list")
    li.add_argument("--to")
    li.add_argument("--since")
    s = sub.add_parser("show")
    s.add_argument("uid")
    s.add_argument("--links", action="store_true")
    c = sub.add_parser("check")
    c.add_argument("uid")
    c.add_argument("--expect", action="append", default=[])
    sub.add_parser("diag", help="folders, counts and dates only, no addresses")
    st = sub.add_parser("selftest", help="send one letter to <user>+selftest@ and wait")
    st.add_argument("--timeout", type=int, default=120)
    args = p.parse_args()

    imap, password = load_settings()
    args.folder = imap.get("folder") or "INBOX"
    args.user = imap["user"]
    args.password = password
    args.smtp = imap_smtp(imap["user"])
    conn = connect(imap, password)
    try:
        return {"wait": cmd_wait, "list": cmd_list, "show": cmd_show, "check": cmd_check,
                "diag": cmd_diag, "selftest": cmd_selftest}[
            args.cmd
        ](conn, args)
    finally:
        try:
            conn.logout()
        except Exception:
            pass


if __name__ == "__main__":
    sys.exit(main())
