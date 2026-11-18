#!/usr/bin/env bash
#
# Install the pinned tenv, which is how every Terraform version this tool reads
# through gets onto the machine.
#
# tenv is used rather than fetching Terraform archives directly because it verifies
# more: its default TENV_VALIDATION=signature checks the SHA256 sum *and* the
# HashiCorp PGP signature over SHA256SUMS, with no gpg needed on the host.
#
# tenv itself is verified here the only way a first install can be: against the
# checksums file published with the release. The signatures alongside it would need a
# trusted key this script does not yet have.
set -euo pipefail

readonly RELEASES="https://github.com/tofuutils/tenv/releases/download"

main() {
  local destination="${1:-${HOME}/.local/bin}"
  local version
  version="$(pinned_version tenv)"

  if [[ -x "${destination}/tenv" ]] &&
    "${destination}/tenv" version 2>/dev/null | grep --quiet "${version}"; then
    printf 'tenv %s already installed\n' "$version"
    return 0
  fi

  local archive checksums staging
  archive="tenv_v${version}_$(release_platform).tar.gz"
  checksums="tenv_v${version}_checksums.txt"
  staging="$(mktemp --directory)"
  # shellcheck disable=SC2064  # the path is expanded now, deliberately
  trap "rm --recursive --force '$staging'" RETURN

  printf 'downloading tenv %s for %s\n' "$version" "$(release_platform)"
  curl --location --silent --show-error --fail \
    --output "${staging}/${archive}" "${RELEASES}/v${version}/${archive}"
  curl --location --silent --show-error --fail \
    --output "${staging}/${checksums}" "${RELEASES}/v${version}/${checksums}"

  # --ignore-missing because the file lists every platform's archive and only one
  # was downloaded.
  (cd "$staging" && sha256sum --check --ignore-missing "$checksums")

  tar --extract --gzip --file "${staging}/${archive}" --directory "$staging" tenv
  mkdir --parents "$destination"
  install --mode 0755 "${staging}/tenv" "${destination}/tenv"
  printf 'installed %s\n' "$("${destination}/tenv" version | head -1)"
}

# tenv's release assets name the platform the way Go's toolchain does, which is not
# the way Terraform names it: x86_64 rather than amd64.
release_platform() {
  local operating_system machine
  operating_system="$(uname --kernel-name)"
  machine="$(uname --machine)"
  case "$machine" in
    amd64) machine="x86_64" ;;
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
