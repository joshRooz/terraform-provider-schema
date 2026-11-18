#!/usr/bin/env bash
#
# Install the pinned actionlint, so the local run and continuous integration check
# the workflows the same way. Version drift between the two is the usual cause of a
# lint failure that nobody can reproduce.
#
# actionlint is what a workflow has instead of a compiler: it parses the YAML, checks
# the expression syntax and the action inputs, and runs shellcheck over every `run:`
# block. This repository shipped a workflow that was not valid YAML at all, for weeks,
# because nothing ever parsed it.
set -euo pipefail

readonly RELEASES="https://github.com/rhysd/actionlint/releases/download"

main() {
  local destination="${1:-${HOME}/.local/bin}"
  local version
  version="$(pinned_version actionlint)"

  if [[ -x "${destination}/actionlint" ]] &&
    "${destination}/actionlint" --version 2>/dev/null | head -1 | grep --quiet "^${version}$"; then
    printf 'actionlint %s already installed\n' "$version"
    return 0
  fi

  local archive checksums staging
  archive="actionlint_${version}_$(release_platform).tar.gz"
  checksums="actionlint_${version}_checksums.txt"
  staging="$(mktemp --directory)"
  # shellcheck disable=SC2064  # the path is expanded now, deliberately
  trap "rm --recursive --force '$staging'" RETURN

  printf 'downloading actionlint %s for %s\n' "$version" "$(release_platform)"
  curl --location --silent --show-error --fail \
    --output "${staging}/${archive}" "${RELEASES}/v${version}/${archive}"
  curl --location --silent --show-error --fail \
    --output "${staging}/${checksums}" "${RELEASES}/v${version}/${checksums}"

  # --ignore-missing because the file lists every platform's archive and only one was
  # downloaded.
  (cd "$staging" && sha256sum --check --ignore-missing "$checksums")

  tar --extract --gzip --file "${staging}/${archive}" --directory "$staging" actionlint
  mkdir --parents "$destination"
  install --mode 0755 "${staging}/actionlint" "${destination}/actionlint"
  printf 'installed actionlint %s\n' "$("${destination}/actionlint" --version | head -1)"
}

# actionlint's release assets name the platform the way Go's toolchain does.
release_platform() {
  local operating_system machine
  operating_system="$(uname --kernel-name | tr '[:upper:]' '[:lower:]')"
  machine="$(uname --machine)"
  case "$machine" in
    x86_64) machine="amd64" ;;
    aarch64) machine="arm64" ;;
  esac
  printf '%s_%s\n' "$operating_system" "$machine"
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
