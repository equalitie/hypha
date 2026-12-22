# Fork customizations (equalitie/hypha vs HyphaApp/hypha)

Inventory of what our fork changes on top of upstream, and how each change must survive a
sync. Keep it current: every sync ends by updating this file (see SKILL.md, step 8).
`scripts/fork_drift.sh` lists the files; this file says what they are for.

Last verified against upstream: f2e1bbb0c (Add reviewer tasks, #5111), sync of 2026-12-22.

## 1. Edited upstream files (git merges these, may conflict)

| File | What we changed | How to keep it |
|------|-----------------|----------------|
| `hypha/apply/review/options.py` | Labels of `DEFAULT_RATE_CHOICES` 0-5 rewritten for our program ("Not applicable", "Has little merit...", ... "Perfect as is, proceed!"). Values 0-5 and `NA = 99` unchanged. | Keep upstream's structure (names, new constants, new choice sets) and put our label texts back. If upstream makes rate choices configurable per form, port our labels into that mechanism (default/seed data) instead of the constant, and tell the user. |
| `hypha/apply/users/templates/two_factor/core/two_factor_required.html` | Extra `<p>` with a `blocktrans trimmed` support-contact paragraph for users stuck on 2FA setup, after the "security of your account" paragraph. | Keep upstream's version of the file and re-insert our paragraph in the same place. |

## 2. Branding assets (`hypha/static_src/images/favicons/`)

Our favicon set replaces upstream's: `favicon.ico`, `favicon.svg`, `favicon-16x16.png`,
`favicon-32x32.png`, `favicon-96x96.png`, `apple-touch-icon.png`, `mstile-150x150.png`,
`safari-pinned-tab.svg`, `web-app-manifest-192x192.png`, `web-app-manifest-512x512.png`,
`site.webmanifest`. We deleted `android-chrome-192x192.png` and `android-chrome-512x512.png`.

- Binary conflict on any of these: keep ours (`git checkout --ours -- <file>`).
- Upstream re-adds a file we deleted, or adds a new icon: ask the user (it would show
  Hypha's logo next to ours).
- Upstream changes the template that references favicons (grep `favicons/` in
  `hypha/templates/`): make sure every referenced file exists in our set.

## 3. Template overrides (`hypha/templates_custom/`)

`settings/base.py` puts `templates_custom` first in `TEMPLATES[0]["DIRS"]`, so
`templates_custom/<path>` wins over `<app>/templates/<path>`. Git never conflicts on these:
when upstream changes the original, our copy silently hides the change. Typical damage:
upstream renames a context variable and our copy renders an empty string.

Overrides with an upstream original (port upstream changes into our copy, keep our wording):

- `django/forms/widgets/multiple_input.html`
- `messages/email/`: `base.html`, `applicant_base.html`, `contract_uploaded.html`,
  `determination.html`, `invited_to_proposal.html`, `ready_for_invoicing.html`,
  `submission_confirmation.html`, `transition.html`
- `users/email_change/`: `confirm_email.txt`, `update_info_email.txt`
- `users/emails/`: `confirm_access.md`, `passwordless_login_email.md`,
  `passwordless_new_account_login.md`, `set_password.txt`, `set_password_subject.txt`
- `users/password_reset/email.txt`

Our wording style: "<org>'s Grant Programs & Opportunities website", sign-off with the org
name and our website, no "The X Team" line. Use the variables the mail context really
provides: `ORG_LONG_NAME`, `ORG_SHORT_NAME`, `ORG_EMAIL` (uppercase, from
`get_email_context` in `hypha/apply/users/utils.py`) and the preformatted `timeout`
("active for {{ timeout }}", never "{{ timeout }} minutes"). Lowercase `org_*` names
render empty.

History of fixes in the 2026-12-22 sync (upstream f2e1bbb0c):

- Ported `timeout_minutes` -> `{{ timeout }}` (#5074) and the `{% autoescape off %}`
  wrapper of plain-text e-mails (#5029).
- Fixed a pre-existing bug: our copies used lowercase `org_long_name`, `org_short_name`,
  `org_email` and `timeout_days`, which no code provides, so live e-mails showed
  "on the 's Grant Programs" and "active for  days". Now uppercase ORG_* and `timeout`.
- Moved `update_info_email.html` to `update_info_email.txt` (upstream renamed it in #5029)
  and added upstream's `unverified_email` paragraph.

Still open:

- `navigation/primarynav.html`, `users/emails/passwordless_login_no_account_found.md`:
  no upstream original exists. Likely dead overrides; confirm nothing includes them.

## 4. Things that are NOT customizations

- Duplicate fork-only commits in `git log original/main..main` (two copies of "Add mail
  templates", "Update rating choices...", etc.) come from an earlier re-apply of our
  changes. History noise only; trust `git diff <merge-base> main`, not the commit list.
- Locale files (`hypha/locale/**`), `uv.lock`, `package-lock.json`, `.test_durations`:
  always upstream's.
