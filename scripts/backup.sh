#!/usr/bin/env bash
# Copied and adapted from scripts/backup.sh in pineops/signal90 at commit a4c206d.
# Backs up a Drone Unit Manager Compose install: the app copies both databases online (it keeps running) and packs
# them with the upload folder into one tar, encrypted with age inside the container (python -m app.cli backup), and
# only once it is whole is it published as <out>/<YYYY-MM-DD>.tar.age. Nothing unencrypted is written on this machine.
# Run it as root, nightly from root's crontab.
#
#   scripts/backup.sh [--install <folder>] [--out <folder>] [--key <public key file>] [--name <name>]
#
# The backup is encrypted to the backup public key set in the app (Settings, General, Backup & Restore), or to the one
# in --key. With neither it refuses: there are no unencrypted backups. It holds drone_unit_manager.db, telemetry.db
# and uploads/, the layout of the app's restore snapshots; scripts/restore.sh puts it back. With --name the backup is
# published as <out>/<name>.tar.age instead of the date: scripts/update.sh names the one it makes before an update
# this way, so the nightly backup never replaces it.
# A failed run publishes nothing and leaves an earlier backup for the same date as it was. A run started while another
# is going waits for it (a lock on <out>/.lock).
set -euo pipefail

SERVICE=drone-unit-manager
AGE_HEADER="age-encryption.org/v1"

usage() {
  cat <<'EOF'
Usage: scripts/backup.sh [--install <folder>] [--out <folder>] [--key <public key file>] [--name <name>]
  --install  The install folder, where docker compose runs. Default: the folder above scripts/.
  --out      Where the encrypted backups go. Default: /var/backups/drone-unit-manager
  --key      A file holding the age public key to encrypt to (age1...). Default: the key set in the app.
  --name     Publish as <out>/<name>.tar.age instead of <out>/<YYYY-MM-DD>.tar.age (letters, digits, . _ and -).
EOF
}

die() {
  echo "backup: $*" >&2
  exit 1
}

# Set once it exists, so the exit trap removes only what this run made.
PARTIAL=""
cleanup() {
  if [[ -n "$PARTIAL" ]]; then rm -f -- "$PARTIAL"; fi
}

main() {
  local dir out=/var/backups/drone-unit-manager key="" name=""
  dir=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
  while [[ $# -gt 0 ]]; do
    case "$1" in
      --install | --out | --key | --name)
        local flag=$1 value=${2:-}
        [[ -n "$value" ]] || die "$flag needs a value"
        case "$flag" in
          --install) dir=$value ;;
          --out) out=$value ;;
          --name) name=$value ;;
          *) key=$value ;;
        esac
        shift
        ;;
      -h | --help)
        usage
        exit 0
        ;;
      *)
        usage >&2
        exit 2
        ;;
    esac
    shift
  done

  # A plain file name in the backups folder: no folders, no hidden files.
  if [[ -n "$name" && ! "$name" =~ ^[A-Za-z0-9][A-Za-z0-9._-]*$ ]]; then
    die "--name must be letters, digits, dots, dashes and underscores, starting with a letter or digit (got \"$name\"); nothing was backed up"
  fi
  local recipient=""
  if [[ -n "$key" ]]; then
    [[ -s "$key" ]] || die "no age public key at $key; nothing was backed up"
    recipient=$(grep -Eo '^age1[02-9ac-hj-np-z]{58}$' "$key" | head -n 1) || true
    [[ -n "$recipient" ]] || die "$key holds no age public key (a line starting age1); nothing was backed up"
  fi
  [[ -f "$dir/docker-compose.yml" ]] || die "$dir is not a Drone Unit Manager install (no docker-compose.yml); give the install folder with --install"
  command -v flock >/dev/null 2>&1 || die "flock is not installed (it comes with util-linux); nothing was backed up"
  [[ "$out" == /* ]] || out=$PWD/$out
  cd "$dir"

  # Everything this run writes is for root alone.
  umask 077
  mkdir -p "$out"
  trap cleanup EXIT
  exec 9>"$out/.lock"
  flock 9
  local day owner
  day=${name:-$(date +%Y-%m-%d)}

  # The app writes the backup as the data folder's owner, as it runs itself, so the working copies it makes there
  # never belong to root.
  owner=$(docker compose exec -T "$SERVICE" stat -c %u:%g /app/data) ||
    die "the app is not running (docker compose ps); start it, then back up. Nothing was backed up"
  [[ "$owner" =~ ^[0-9]+:[0-9]+$ ]] || die "could not read the data folder's owner (got \"$owner\"); nothing was backed up"

  PARTIAL=$(mktemp "$out/.$day.tar.age.XXXXXX")
  local -a backup_cmd=(python -m app.cli backup)
  [[ -z "$recipient" ]] || backup_cmd+=(--recipient "$recipient")
  docker compose exec -T --user "$owner" "$SERVICE" "${backup_cmd[@]}" > "$PARTIAL" ||
    die "the backup failed (the reason is above); no backup was published"
  [[ "$(head -c "${#AGE_HEADER}" "$PARTIAL")" == "$AGE_HEADER" ]] ||
    die "what the app wrote is not an age file; no backup was published"
  mv -f -- "$PARTIAL" "$out/$day.tar.age"
  PARTIAL=""
  # Only this backup: the folder may hold files the script did not make. umask 077 already made the file private.
  chmod go-rwx "$out/$day.tar.age"
  echo "Backup written: $out/$day.tar.age"
}

main "$@"
