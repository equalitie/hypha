---
name: sync-upstream
description: Update our Hypha fork (equalitie/hypha) from upstream HyphaApp/hypha while keeping every fork customization (review rating labels, 2FA contact text, favicons, e-mail template overrides in hypha/templates_custom). Use it whenever someone wants to pull, merge, sync or update from upstream / the main Hypha repo / original/main / HyphaApp, bring in new Hypha releases or fixes, or asks how far behind upstream we are, even if they don't say "sync" (e.g. "обнови hypha с основного репо", "подтяни апстрим", "смержи original/main", "сколько мы отстаём от HyphaApp"). Also use it to audit which of our overrides upstream has made stale, and to promote a verified stage to main after a sync ("накати stage на main", "stage проверили, выкатываем").
---

# Sync our Hypha fork with upstream

Our repo `origin` = equalitie/hypha is a fork of `original` = HyphaApp/hypha. We merge
upstream into a dated branch cut from `stage`, keep our customizations, check what git
cannot see, and open a PR into `stage`. Only after the team has checked the result on the
stage environment is `stage` promoted to `main` (step 9). The inventory of our customizations and how to keep each one is in
`references/fork-customizations.md`; read it before resolving anything.

The hard part is not merge conflicts (there are usually few or none) but **template
overrides**: `hypha/templates_custom/` shadows upstream templates, so when upstream changes
an original, git merges cleanly and our stale copy silently wins. A renamed context
variable then renders as an empty string in live e-mails. Step 5 exists for this.

Talk to the user in the language they use. Report findings; don't paste whole diffs.

## 1. Preconditions

```bash
git status --porcelain            # must be empty; if not, stop and ask
git remote get-url original || git remote add original https://github.com/HyphaApp/hypha
git fetch origin && git fetch original main
```

Do not stash or discard the user's uncommitted work to get a clean tree; ask them.

## 2. Create the sync branch from `stage`

Our release flow is: `sync-upstream-DATE` -> PR into **`stage`** -> deployed to the stage
environment and checked by the team -> `stage` promoted to **`main`** (step 9). Upstream
never goes into `main` directly, so a broken sync is caught on stage, not in production.

```bash
DATE=$(date +%F)
git switch -c sync-upstream-$DATE origin/stage
git rev-list --left-right --count origin/main...origin/stage   # "<main-only> <stage-only>"
```

If `origin/main` has commits that `stage` lacks (hotfixes made on `main`), merge them in
first, so the PR brings `stage` level with `main` and the later promotion is clean:

```bash
git merge --no-ff origin/main -m "Merge origin/main into sync-upstream-$DATE"
```

When `git diff origin/stage origin/main` is empty, the main-only commits are just merge
commits; merging them is harmless and keeps step 9 a fast-forward. If `stage` has commits
not yet on `main`, someone is mid-release: tell the user and ask whether to sync on top of
that or wait.

No existing branch is modified here, so no backup branch is needed. If a
`sync-upstream-$DATE` branch already exists, ask before reusing or renaming it.

## 3. Pre-merge report (run BEFORE merging)

```bash
.claude/skills/sync-upstream/scripts/fork_drift.sh HEAD original/main | tee "$SCRATCH/drift-before.txt"
```

Use the session scratchpad for `$SCRATCH`. Write down `old_base` from the first line: after
the merge the merge-base moves and you need it to rerun the report
(`fork_drift.sh HEAD original/main <old_base>`).

The report gives: commits behind, our changed files, files both sides changed, predicted
conflicts (`git merge-tree`, writes nothing), and the status of every template override
(`ok` / `CHANGED` / `GONE` / `ORPHAN`, with `!!` on variables that will render empty).

Show the user a short summary (N upstream commits, notable upstream PRs from
`git log --oneline HEAD..original/main`, predicted conflicts, overrides to port) before
merging. This is the moment they can say "not now".

## 4. Merge

```bash
git merge --no-ff original/main -m "Merge remote-tracking branch 'original/main' into sync-upstream-$DATE"
```

Merge, don't rebase: `main`/`stage` are shared and already carry merge history; a rebase
would rewrite pushed commits.

Resolve conflicts by category:

- **Our customizations** (listed in the reference file): take upstream's version of the
  file as the starting point, then re-apply our intent (our labels, our paragraph, our
  icons). Upstream refactors win on structure, we win on content. If our change no longer
  makes sense in the new structure, stop and ask rather than guess.
- **Generated / vendored files**: `uv.lock`, `package-lock.json`, `.test_durations`,
  `hypha/locale/**`: `git checkout --theirs -- <file>`. If `pyproject.toml` or
  `package.json` also conflicted, regenerate the lock (`uv lock`, `npm install
  --package-lock-only`) instead.
- **Everything else**: upstream's version (`--theirs`). We don't carry other changes; if
  you find one not listed in the reference file, ask the user whether it is intentional
  and add it to the inventory.

Finish with `git commit` (keep the default merge message). Never use `-X ours` or
`-X theirs` on the whole merge: each silently drops one side's changes.

## 5. Port upstream changes into template overrides

Rerun the report with the saved `old_base`. For each line:

- `CHANGED <rel> <- <orig>`: run `git diff <old_base> original/main -- <orig>` and apply the
  same change to `hypha/templates_custom/<rel>`, keeping our wording. Pay attention to
  renamed context variables, new `{% load %}`/`{% autoescape %}` wrappers, new blocks the
  base template expects, and URLs/paths in links.
- `!!` variable lines: the variable will render empty. If upstream renamed it (e.g.
  `timeout_minutes` -> preformatted `timeout` in #5074), switch to the new name and adapt
  the sentence ("active for {{ timeout }}", not "{{ timeout }} minutes"). If our copy never
  had a valid variable (known case: lowercase `org_long_name`/`org_email`, `timeout_days`),
  list it for the user as a pre-existing bug and ask before fixing: it changes live e-mail
  text.
- `GONE`: upstream renamed or replaced the original (e.g. `.html` -> `.txt`). Our override
  no longer applies. Propose moving our wording to the new path, after reading the new
  original; ask before deleting the old file.
- `ORPHAN`: no upstream original. Check with `git grep` whether anything renders it; report
  dead ones, don't delete unasked.

## 6. Check our customizations survived

Go through every row of `references/fork-customizations.md` and confirm it in the merged
tree, e.g.:

```bash
git diff original/main HEAD --stat     # should be only our files, nothing unexpected
grep -n "Perfect as is" hypha/apply/review/options.py
```

Anything in that diff that is not in the inventory came from a bad resolution: fix it.

## 7. Verify

Run what the environment allows and say what you could not run:

```bash
uv run python manage.py check
uv run python manage.py makemigrations --check --dry-run
uv run pytest hypha/apply/review hypha/apply/users hypha/apply/activity -q
```

Then, if time and a database allow, `make py-test`. If upstream bumped Python or Node
(`.python-version`, `.nvmrc`, `pyproject.toml` `requires-python`), tell the user: the
deploy environment has to follow. Also mention new migrations from upstream
(`git diff --name-only <old_base> original/main -- '*/migrations/*'`) since deploy must run
them.

Optionally render a changed e-mail override to be sure it is not blank, with
`django.template.loader.render_to_string` in `manage.py shell` and a realistic context.

## 8. Update the inventory, commit, hand over

- Update `references/fork-customizations.md`: new upstream base hash in "Last verified",
  any customization added, moved or dropped, resolved/remaining stale overrides. Commit
  that together with the template ports, separately from the merge commit (e.g. "Port
  upstream template changes into templates_custom overrides").
- Ask before pushing and before opening the PR; both are visible to the team. Then:

```bash
git push -u origin sync-upstream-$DATE
gh pr create --repo equalitie/hypha --base stage --head sync-upstream-$DATE
```

PR body: upstream range (`<old_base>..<new upstream hash>`), notable upstream changes,
conflicts and how they were resolved, overrides ported, open questions, what was and was
not tested, deploy notes (migrations, Python/Node versions, new env settings from upstream
`hypha/settings/` diffs).

Never push to `main` or `stage` directly and never force-push them. Stop here: the sync
is done when the PR into `stage` is open. Tell the user what to check on the stage
environment after it is merged and deployed (at least: login and 2FA page with our
contact paragraph, a review form with our rating labels, favicons, and one e-mail of each
ported override type, such as password set/reset and a submission confirmation), plus
any upstream feature from this range they care about. These checks are automated by the
`stage-integration-test` skill (smoke mode, scenario S12 covers our customizations):
suggest running it once the PR is deployed.

## 9. Promote `stage` to `main` (only after stage is verified)

Do this only when the user says stage was checked and is fine; it is a separate request,
often days later. Ask again before pushing or opening the PR. If a
`stage-integration-test` report exists for this stage version (`qa-runs/*/`), mention
its open blocking or major defects; if there is none, ask whether stage was tested.

```bash
git fetch origin
git rev-list --left-right --count origin/main...origin/stage   # expect "0 N"
git log --oneline origin/main..origin/stage                    # what goes to production
```

- `0 N` (main is an ancestor of stage): open a PR `stage` -> `main`:
  `gh pr create --repo equalitie/hypha --base main --head stage`, body = list of the
  sync PRs and fixes included, deploy notes (migrations, Python/Node versions, new env
  settings) copied from the sync PR.
- `main` has commits `stage` lacks: a hotfix landed on `main` after the sync. Don't
  promote blindly: merge `origin/main` into a branch off `stage`, PR that into `stage`,
  let it be rechecked, then promote.
- Fixes found during stage testing go as PRs into `stage` (not `main`), so `stage` stays
  the single source of what gets promoted.

## Audit only

If the user only asks how far behind we are or what is stale, run step 1 (fetch only) and
`fork_drift.sh HEAD original/main`, summarize, and stop. Nothing is changed.
