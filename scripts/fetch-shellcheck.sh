#!/usr/bin/env bash
#
# Install the pinned shellcheck, so the local run and continuous integration use the
# same version. Version drift between the two is the usual cause of a lint failure
# that nobody can reproduce.
set -euo pipefail

main() {
  local destination="${1:-${HOME}/.local/bin}"
  local version
  version="$(pinned_version shellcheck)"

  if [[ -x "${destination}/shellcheck" ]] &&
    "${destination}/shellcheck" --version | grep --quiet "version: ${version}$"; then
    printf 'shellcheck %s already installed\n' "$version"
    return 0
  fi

  local platform staging
  platform="$(uname --machine)"
  staging="$(mktemp --directory)"
  # shellcheck disable=SC2064  # the path is expanded now, deliberately
  trap "rm --recursive --force '$staging'" RETURN

  local archive="shellcheck-v${version}.linux.${platform}.tar.xz"
  curl --location --silent --show-error --fail --output "${staging}/${archive}" \
    "https://github.com/koalaman/shellcheck/releases/download/v${version}/${archive}"
  tar --extract --xz --file "${staging}/${archive}" --directory "$staging"

  mkdir --parents "$destination"
  install --mode 0755 "${staging}/shellcheck-v${version}/shellcheck" "${destination}/shellcheck"
  printf '%s\n' "$("${destination}/shellcheck" --version | grep '^version:')"
}

pinned_version() {
  local tool="$1" version
  version="$(awk -v tool="$tool" '$1 == tool {print $2}' "$(git rev-parse --show-toplevel)/.tool-versions")"
  if [[ -z "$version" ]]; then
    printf 'no %s version pinned in .tool-versions\n' "$tool" >&2
    return 1
  fi
  printf '%s\n' "$version"
}

main "$@"
