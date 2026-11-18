#!/usr/bin/env bash
#
# Check commit messages against the repository's grammar.
#
# Three ways in, all reaching the same rules: as a commit-msg hook, over a range in
# the pull request gate, and by hand. Install it once with --install and a malformed
# message is caught before the commit exists rather than in review.
#
# The walk over a range lives here rather than in the package because this script
# already drives git. Keeping it out of the package is what lets the container ship
# without git at all.
set -euo pipefail

main() {
  cd "$(git rev-parse --show-toplevel)"

  case "${1-}" in
    --help) usage && return 0 ;;
    --install) install_hook && return 0 ;;
    "") lint_range "$(default_range)" ;;
    *)
      if [[ -f "$1" ]]; then
        run_tfschema lint-commits --message-file "$1"
      else
        lint_range "$1"
      fi
      ;;
  esac
}

usage() {
  cat <<'USAGE'
usage: lint-commits.sh [--install | <range> | <message file>]

  --install        install this script as the local commit-msg hook
  <range>          a revision range, for example origin/main..HEAD
  <message file>   a file holding one commit message
  (no argument)    everything on this branch that main does not have
USAGE
}

# Everything this branch adds, against the upstream default branch when it is known
# and the local one otherwise, so the check works in a fresh clone and in a fork.
default_range() {
  if git rev-parse --verify --quiet origin/main >/dev/null; then
    printf 'origin/main..HEAD\n'
  else
    printf 'main..HEAD\n'
  fi
}

# One message at a time, so every problem with every commit is reported rather than
# the run stopping at the first bad one.
lint_range() {
  local range="$1" reference failures=0 checked=0

  while read -r reference; do
    [[ -n "$reference" ]] || continue
    checked=$((checked + 1))
    if ! git log --format=%B --max-count=1 "$reference" | run_tfschema lint-commits \
      --message-file - ; then
      printf '  in %s\n' "${reference:0:9}"
      failures=$((failures + 1))
    fi
  done < <(git rev-list --reverse "$range")

  if ((checked == 0)); then
    printf '%s: no commits to check\n' "$range"
    return 0
  fi
  if ((failures > 0)); then
    printf '%d commit(s) in %s: %d with problems\n' "$checked" "$range" "$failures"
    return 1
  fi
  printf '%d commit(s) in %s: all conform\n' "$checked" "$range"
}

install_hook() {
  local hooks hook
  hooks="$(git rev-parse --git-path hooks)"
  hook="${hooks}/commit-msg"
  mkdir --parents "$hooks"
  cat >"$hook" <<'HOOK'
#!/usr/bin/env bash
# Installed by scripts/lint-commits.sh --install
set -euo pipefail
exec "$(git rev-parse --show-toplevel)/scripts/lint-commits.sh" "$1"
HOOK
  chmod +x "$hook"
  printf 'installed %s\n' "$hook"
}

# Named so it cannot shadow the installed command: a function called tfschema would
# satisfy `command -v tfschema` and then recurse into a program that is not there.
run_tfschema() {
  if type -P tfschema >/dev/null 2>&1; then
    tfschema "$@"
  else
    PYTHONPATH=src python3 -m tfschema "$@"
  fi
}

main "$@"
