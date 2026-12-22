#!/usr/bin/env python3
"""Build hypha_test_report.md and hypha_bugs_redmine.csv from a test run folder.

Input (in RUN_DIR):
  results.json  run info, scenario statuses, notes, not_checked
  bugs.jsonl    one defect per line (may be missing or empty)
  screenshots/  optional, files named like S2_step6_after.png

Usage:
  make_report.py RUN_DIR [--markup markdown|textile] [--category "Hypha staging"]
                         [--tracker Bug] [--status New]

The script masks secrets and real e-mail addresses it finds and prints a warning for
each, so the person running it can check the source records.
"""

import argparse
import csv
import json
import re
import sys
from pathlib import Path

SEVERITY = {
    "blocker": ("Блокирующий", "Immediate"),
    "major": ("Серьёзный", "High"),
    "minor": ("Незначительный", "Normal"),
    "cosmetic": ("Косметический", "Low"),
}
STATUS = {
    "passed": "Пройден",
    "failed": "Не пройден",
    "blocked": "Заблокирован",
    "skipped": "Не запускался",
}
TEST_DOMAINS = ("example.org", "example.com", "example.net")

warnings: list[str] = []

EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@([A-Za-z0-9-]+\.)+[A-Za-z]{2,}")
SECRET_PATTERNS = [
    # passwordless login, password reset and set-password links carry tokens
    (
        re.compile(
            r"https?://\S*/(?:auth|login|reset|password|activate|confirm|account)\S*"
            r"/[A-Za-z0-9_-]{2,}/[A-Za-z0-9_-]{10,}\S*"
        ),
        "[ссылка с токеном удалена]",
    ),
    (
        re.compile(r"(?i)\b(token|key|sig|signature|code|otp)=[^&\s\"']+"),
        r"\1=[удалено]",
    ),
    (
        re.compile(r"(?i)\b(sessionid|csrftoken|csrfmiddlewaretoken)\s*[=:]\s*\S+"),
        r"\1=[удалено]",
    ),
    (re.compile(r"(?i)(password|пароль)\s*[:=]\s*\S+"), r"\1: [удалено]"),
]


def is_test_address(addr: str) -> bool:
    domain = addr.rsplit("@", 1)[-1].lower()
    return domain in TEST_DOMAINS or domain.endswith(".test") or domain.endswith(
        ".example"
    )


def clean(text: str, where: str) -> str:
    if not text:
        return ""
    text = str(text)
    for pattern, repl in SECRET_PATTERNS:
        new = pattern.sub(repl, text)
        if new != text:
            warnings.append(f"{where}: замаскировано по шаблону {pattern.pattern[:40]}")
            text = new

    def mask_email(m: re.Match) -> str:
        if is_test_address(m.group(0)):
            return m.group(0)
        warnings.append(f"{where}: реальный e-mail заменён на [e-mail удалён]")
        return "[e-mail удалён]"

    return EMAIL_RE.sub(mask_email, text)


def clean_list(items, where):
    return [clean(x, where) for x in (items or []) if str(x).strip()]


def load(run_dir: Path):
    results_path = run_dir / "results.json"
    if not results_path.exists():
        sys.exit(f"нет {results_path}")
    results = json.loads(results_path.read_text(encoding="utf-8"))
    bugs = []
    bugs_path = run_dir / "bugs.jsonl"
    if bugs_path.exists():
        for n, line in enumerate(bugs_path.read_text(encoding="utf-8").splitlines(), 1):
            if not line.strip():
                continue
            try:
                bugs.append(json.loads(line))
            except json.JSONDecodeError as e:
                sys.exit(f"bugs.jsonl, строка {n}: не JSON ({e})")
    return results, bugs


def normalize_bug(bug: dict, run_dir: Path) -> dict:
    bid = bug.get("id") or "BUG-???"
    w = bid
    sev = bug.get("severity", "minor")
    if sev not in SEVERITY:
        warnings.append(f"{bid}: неизвестная серьёзность {sev!r}, взято minor")
        sev = "minor"
    account = str(bug.get("account") or "").strip()
    if account and "@" in account and not is_test_address(account):
        warnings.append(f"{bid}: account не на тестовом домене, заменён на роль")
        account = ""
    shots = []
    for name in bug.get("screenshots") or []:
        exists = (run_dir / "screenshots" / name).exists()
        shots.append((name, exists))
    title = clean(bug.get("title", ""), w).strip()
    if len(title) > 80:
        warnings.append(f"{bid}: заголовок длиннее 80 символов")
    return {
        "id": bid,
        "title": title,
        "scenario": str(bug.get("scenario", "")),
        "step": str(bug.get("step", "")),
        "role": clean(bug.get("role", ""), w),
        "account": account,
        "url": clean(bug.get("url", ""), w),
        "expected": clean(bug.get("expected", ""), w),
        "actual": clean(bug.get("actual", ""), w),
        "steps": clean_list(bug.get("steps"), w),
        "console": clean_list(bug.get("console"), w),
        "network": clean_list(bug.get("network"), w),
        "screenshots": shots,
        "time_utc": str(bug.get("time_utc", "")),
        "browser": clean(bug.get("browser", ""), w),
        "severity": sev,
    }


def bug_body(b: dict, markup: str) -> str:
    """Defect card without the title, for the report and the Redmine description."""
    textile = markup == "textile"
    bold = (lambda s: f"*{s}*") if textile else (lambda s: f"**{s}**")
    code = (lambda s: f"@{s}@") if textile else (lambda s: f"`{s}`")
    numbered = "# " if textile else None
    bullet = "* " if textile else "- "

    where = f"{b['scenario']}, шаг {b['step']}" if b["step"] else b["scenario"]
    role = b["role"] + (f" ({code(b['account'])})" if b["account"] else "")
    lines = [
        f"{bullet}{bold('Сценарий и шаг:')} {where}",
        f"{bullet}{bold('Роль:')} {role}",
        f"{bullet}{bold('URL:')} {b['url']}",
        f"{bullet}{bold('Серьёзность:')} {SEVERITY[b['severity']][0]}",
        "",
        f"{bold('Ожидалось:')} {b['expected']}",
        "",
        f"{bold('Фактически:')} {b['actual']}",
    ]
    if b["steps"]:
        lines += ["", bold("Шаги для воспроизведения:"), ""]
        for i, s in enumerate(b["steps"], 1):
            lines.append(f"{numbered}{s}" if numbered else f"{i}. {s}")
    if b["console"] or b["network"]:
        lines += ["", bold("Ошибки консоли и сети:"), ""]
        lines += [f"{bullet}консоль: {code(c)}" for c in b["console"]]
        lines += [f"{bullet}сеть: {code(n)}" for n in b["network"]]
    if b["screenshots"]:
        names = ", ".join(
            code(n) + ("" if ok else " (файл не сохранён)") for n, ok in b["screenshots"]
        )
        lines += ["", f"{bold('Скриншоты:')} {names}"]
    lines += ["", f"{bold('Время (UTC):')} {b['time_utc']}; {bold('браузер:')} {b['browser']}"]
    return "\n".join(lines)


def write_report(run_dir: Path, results: dict, bugs: list[dict]):
    scen = results.get("scenarios", [])
    counts = {k: sum(1 for s in scen if s.get("status") == k) for k in STATUS}
    by_sev = {k: sum(1 for b in bugs if b["severity"] == k) for k in SEVERITY}

    out = [
        f"# Отчёт о тестировании Hypha staging, прогон {results.get('run_id', '')}",
        "",
        f"- Дата: {results.get('date', '')}",
        f"- Адрес: {results.get('base_url', '')}",
        f"- Версия `stage`: {results.get('stage_commit', '')}",
        f"- Режим: {results.get('mode', '')}",
        f"- Браузер: {results.get('browser', '')}",
        "",
        "## Сводка",
        "",
        "Сценарии: "
        + ", ".join(f"{STATUS[k].lower()} {v}" for k, v in counts.items() if v),
        "",
        "Дефекты: "
        + (
            ", ".join(f"{SEVERITY[k][0].lower()} {v}" for k, v in by_sev.items() if v)
            or "нет"
        ),
        "",
        "## Сценарии",
        "",
        "| Сценарий | Статус | Комментарий |",
        "|---|---|---|",
    ]
    for s in scen:
        comment = clean(s.get("comment", ""), s.get("id", "")).replace("|", "\\|")
        comment = comment.replace("\n", " ")
        status = STATUS.get(s.get("status", ""), s.get("status", ""))
        out.append(f"| {s.get('id', '')}. {s.get('title', '')} | {status} | {comment} |")

    out += ["", "## Дефекты", ""]
    if not bugs:
        out.append("Дефектов не найдено.")
    for b in bugs:
        out += [f"### {b['id']}. {b['title']}", "", bug_body(b, "markdown"), ""]

    notes = clean_list(results.get("notes"), "notes")
    if notes:
        out += ["## Наблюдения и вопросы к настройкам", ""]
        out += [f"- {n}" for n in notes]
        out.append("")
    not_checked = clean_list(results.get("not_checked"), "not_checked")
    if not_checked:
        out += ["## Что не проверено", ""]
        out += [f"- {n}" for n in not_checked]
        out.append("")

    path = run_dir / "hypha_test_report.md"
    path.write_text("\n".join(out).rstrip() + "\n", encoding="utf-8")
    return path


def write_csv(run_dir: Path, results: dict, bugs: list[dict], args) -> Path:
    header = ["tracker", "subject", "description", "priority", "status"]
    if args.category:
        header.append("category")
    header.append("start_date")
    path = run_dir / "hypha_bugs_redmine.csv"
    with path.open("w", encoding="utf-8", newline="") as f:
        w = csv.writer(f, delimiter=",", quotechar='"', quoting=csv.QUOTE_MINIMAL)
        w.writerow(header)
        for b in bugs:
            row = [
                args.tracker,
                f"[{b['id']}] {b['title']}",
                bug_body(b, args.markup),
                SEVERITY[b["severity"]][1],
                args.status,
            ]
            if args.category:
                row.append(args.category)
            row.append(results.get("date", ""))
            w.writerow(row)
    return path


def main():
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("run_dir", type=Path)
    p.add_argument("--markup", choices=["markdown", "textile"], default="markdown")
    p.add_argument("--category", default="Hypha staging")
    p.add_argument("--tracker", default="Bug")
    p.add_argument("--status", default="New")
    args = p.parse_args()

    results, raw_bugs = load(args.run_dir)
    bugs = [normalize_bug(b, args.run_dir) for b in raw_bugs]
    ids = [b["id"] for b in bugs]
    dup = {i for i in ids if ids.count(i) > 1}
    if dup:
        warnings.append(f"повторяющиеся ID: {', '.join(sorted(dup))}")

    report = write_report(args.run_dir, results, bugs)
    csv_path = write_csv(args.run_dir, results, bugs, args)
    print(f"отчёт: {report}")
    print(f"Redmine CSV: {csv_path} ({len(bugs)} дефектов)")
    for msg in warnings:
        print(f"ВНИМАНИЕ: {msg}", file=sys.stderr)


if __name__ == "__main__":
    main()
