#!/usr/bin/env bash
# Report how our fork differs from upstream Hypha and what an upstream merge will touch.
# Read-only: never changes the working tree, the index or any branch.
#
# Usage: fork_drift.sh [OURS] [UPSTREAM] [OLD_BASE]
#   OURS      our side of the merge          (default: HEAD)
#   UPSTREAM  upstream ref to merge          (default: original/main)
#   OLD_BASE  last upstream commit we merged (default: merge-base OURS UPSTREAM)
#
# Run it BEFORE `git merge`: after the merge the merge-base moves to UPSTREAM and the
# "what changed upstream since last sync" sections become empty. After the merge, pass
# the OLD_BASE printed by the first run explicitly.
set -euo pipefail

OURS=${1:-HEAD}
UPSTREAM=${2:-original/main}
OLD_BASE=${3:-$(git merge-base "$OURS" "$UPSTREAM")}
CUSTOM_DIR=hypha/templates_custom

short() { git rev-parse --short "$1"; }
hr() { printf '\n== %s\n' "$*"; }

echo "ours=$(short "$OURS")  upstream=$UPSTREAM@$(short "$UPSTREAM")  old_base=$(short "$OLD_BASE")"
echo "commits behind upstream: $(git rev-list --count "$OURS..$UPSTREAM")"

hr "Fork-only commits (not in upstream, merges excluded)"
git log --oneline --no-merges "$UPSTREAM..$OURS" || true

hr "Files our fork changes relative to upstream ($(short "$OLD_BASE")..ours)"
git diff --name-status -M "$OLD_BASE" "$OURS"

hr "Of those, files upstream ALSO changed since last sync (review these even if git merges them cleanly)"
comm -12 \
  <(git diff --name-only "$OLD_BASE" "$OURS" | sort) \
  <(git diff --name-only "$OLD_BASE" "$UPSTREAM" | sort) || true

hr "Upstream renames/deletes of files we changed"
ours_files=$(git diff --name-only "$OLD_BASE" "$OURS")
git diff --name-status -M "$OLD_BASE" "$UPSTREAM" | awk '$1 ~ /^(D|R)/' | while read -r st a b; do
  grep -qxF "$a" <<<"$ours_files" && echo "$st $a ${b:-}"
done || true

hr "Predicted merge conflicts (git merge-tree, nothing is written)"
if out=$(git merge-tree --write-tree --name-only --no-messages "$OURS" "$UPSTREAM" 2>/dev/null); then
  echo "(none: merge would be clean)"
else
  tail -n +2 <<<"$out" | sed '/^$/d'
fi

# Template overrides: Django picks hypha/templates_custom/<rel> before the app template
# <app>/templates/<rel>. Git never conflicts on these, so upstream changes to the original
# are silently masked by our copy.
hr "Template overrides in $CUSTOM_DIR (upstream original changed since last sync => port it)"
upstream_tree=$(git ls-tree -r --name-only "$UPSTREAM")
oldbase_tree=$(git ls-tree -r --name-only "$OLD_BASE")
git ls-tree -r --name-only "$OURS" -- "$CUSTOM_DIR" | grep -v '/\.gitkeep$' | while read -r f; do
  rel=${f#"$CUSTOM_DIR"/}
  orig=$(grep -E "(^|/)templates/${rel//./\\.}$" <<<"$upstream_tree" | grep -v "^$CUSTOM_DIR/" | head -1 || true)
  if [[ -z $orig ]]; then
    old=$(grep -E "(^|/)templates/${rel//./\\.}$" <<<"$oldbase_tree" | grep -v "^$CUSTOM_DIR/" | head -1 || true)
    if [[ -n $old ]]; then
      stem=${old%.*}
      cand=$(grep -E "^${stem//./\\.}\.[a-z]+$" <<<"$upstream_tree" | tr '\n' ' ' || true)
      renamed=$(git log --format= --name-status -M --diff-filter=R "$OLD_BASE..$UPSTREAM" \
        | awk -v p="$old" '$2 == p {print $3}' | tail -1)
      echo "GONE     $rel  (original $old removed upstream; renamed to: ${renamed:-?}; same stem now: ${cand:-none})"
      echo "         introduced by: $(git log --oneline -1 "$OLD_BASE..$UPSTREAM" -- "$old" ${renamed:+"$renamed"} || true)"
    else
      echo "ORPHAN   $rel  (no upstream original, our own template or a long-dead override)"
    fi
    continue
  fi
  stat=$(git diff --shortstat "$OLD_BASE" "$UPSTREAM" -- "$orig" | sed 's/^ *//')
  if [[ -n $stat ]]; then
    echo "CHANGED  $rel  <- $orig  ($stat)"
    echo "         by: $(git log --oneline "$OLD_BASE..$UPSTREAM" -- "$orig" | tr '\n' ';' | sed 's/;$//')"
    # Context variables our copy uses that the new upstream original no longer mentions:
    # the usual sign of a renamed variable, which renders as an empty string, not an error.
    vars() { grep -oE '\{\{ *[A-Za-z_][A-Za-z0-9_.]*' | sed -E 's/\{\{ *//; s/\..*//' | sort -u; }
    for v in $(comm -23 <(git show "$OURS:$f" | vars) <(git show "$UPSTREAM:$orig" | vars)); do
      if git grep -qw "$v" "$UPSTREAM" -- 'hypha/*.py'; then
        echo "         !  {{ $v }} not in upstream original (still used in upstream python: check the view's context)"
      else
        echo "         !! {{ $v }} not in upstream original and not in any upstream .py: renders EMPTY"
      fi
    done
  else
    echo "ok       $rel"
  fi
done
