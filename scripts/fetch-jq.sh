#!/usr/bin/env bash
#
# Install the pinned jq, which is how `--format json` becomes useful inside the
# container: a query is written against the document rather than piped back out to
# a machine that may not have jq either.
#
# A single static binary, pinned to the patch and verified against the checksums file
# published with the release. jq is not a runtime dependency of tfschema — nothing in
# the package shells out to it — so it is here for the person at the terminal and for
# a continuous integration job, not for the tool.
set -euo pipefail

readonly RELEASES="https://github.com/jqlang/jq/releases/download"

main() {
  local destination="${1:-${HOME}/.local/bin}"
  local version
  version="$(pinned_version jq)"

  if [[ -x "${destination}/jq" ]] &&
    "${destination}/jq" --version 2>/dev/null | grep --quiet "${version}$"; then
    printf 'jq %s already installed\n' "$version"
    return 0
  fi

  local binary checksums staging
  binary="jq-linux-$(release_architecture)"
  checksums="sha256sum.txt"
  staging="$(mktemp --directory)"
  # shellcheck disable=SC2064  # the path is expanded now, deliberately
  trap "rm --recursive --force '$staging'" RETURN

  printf 'downloading jq %s for %s\n' "$version" "$(release_architecture)"
  curl --location --silent --show-error --fail \
    --output "${staging}/${binary}" "${RELEASES}/jq-${version}/${binary}"
  curl --location --silent --show-error --fail \
    --output "${staging}/${checksums}" "${RELEASES}/jq-${version}/${checksums}"

  # --ignore-missing because the file lists every platform's binary and only one was
  # downloaded. Without it, sha256sum fails on the ones that are absent.
  (cd "$staging" && sha256sum --check --ignore-missing "$checksums")

  mkdir --parents "$destination"
  install --mode 0755 "${staging}/${binary}" "${destination}/jq"
  printf 'installed jq %s\n' "$("${destination}/jq" --version)"
}

# jq's release assets name the architecture the way Go's toolchain does, which is
# what a container build already reports for the platform it is building.
release_architecture() {
  local machine
  machine="$(uname --machine)"
  case "$machine" in
    x86_64) machine="amd64" ;;
    aarch64) machine="arm64" ;;
  esac
  printf '%s\n' "$machine"
}

pinned_version() {
  local tool="$1" version root
  root="$(git rev-parse --show-toplevel 2>/dev/null || printf '.')"
  version="$(awk -v tool="$tool" '$1 == tool {print $2}' "${root}/.tool-versions")"
  if [[ -z "$version" ]]; then
    printf 'no %s version pinned in .tool-versions\n' "$tool" >&2
    return 1
  fi
  printf '%s\n' "$version"
}

main "$@"
