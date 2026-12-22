#!/usr/bin/env bash
# Copied and adapted from scripts/restore.sh in pineops/signal90 at commit a4c206d.
# Brings a Drone Unit Manager Compose install back from a backup made by scripts/backup.sh (a .tar.age), for example
# after a disk failure or on a new machine (docs/self-hosting.md). To undo an update, use scripts/revert.sh instead.
# A backup the app made itself (Export Backup, or its nightly .zip.age) is not for this script: it is restored on the
# Setup page of a fresh install (docs/upgrading.md, "Restoring a backup"). Run it as root, with .env back in place
# (SECRETS_KEY must be the one in use when the backup was made):
#
#   sudo scripts/restore.sh [--yes] [--key <secret key file>] [--no-start] [--allow-held-changes] <backup file>
#
# Without --key it asks for the backup's age secret key and hands it to age through a pipe, so it never touches the
# disk. The backup is decrypted and read through first; until the app stops, a failure changes nothing. With the app
# stopped, the data as it is now (both databases and the upload folder) is written to
# backups/restore-snapshots/ in the data folder first, the layout the app uses for its own restore snapshots, and
# the restore stops if that fails. Then the databases and the upload folder are replaced and the app starts again
# (docker compose up -d), which brings an older backup's database up to date. --no-start leaves it stopped
# (scripts/revert.sh uses this). The restored database comes back with no sessions, trusted devices, one-time links
# (password reset, sign-in, email change) or emailed codes, so everyone signs in again. Audit entries written since
# the backup are not in the restored database; they stay in the snapshot. Before anything is replaced, items under
# legal hold that the restored data would drop or change (a held photo or document, a held photo's links, its
# flights' telemetry) stop the restore with nothing changed, unless --allow-held-changes is given; each is then
# recorded in the restored audit log. If the image lacks the restore steps these scripts use, it stops before the app does.
set -euo pipefail

SERVICE=drone-unit-manager

usage() {
  cat <<'EOF'
Usage: sudo scripts/restore.sh [--yes] [--key <secret key file>] [--no-start] [--allow-held-changes] <backup file>
  --yes       Do not ask before restoring.
  --key       A file holding the backup's age secret key. Default: ask for it (it is not shown or stored).
  --no-start  Leave the app stopped afterwards.
  --allow-held-changes
              Restore even if the backup would remove or change items under legal hold (each is then
              recorded in the audit log). Without it such a restore stops and changes nothing; --yes does not
              pass it.
EOF
}

die() {
  echo "restore: $*" >&2
  exit 1
}

# Run inside a one-off app container as root (with the data folder mounted at /app/data and the decrypted backup at
# /restore), while the app is stopped. Snapshot first, then replace. Every file ends up owned by the data folder's
# owner, as the app's entrypoint would leave it.
# shellcheck disable=SC2016 # expanded by the container's shell, not this one
SWAP='set -eu
d=/app/data
owner=$(stat -c %u:%g "$d")
snapdir="$d/backups/restore-snapshots"
mkdir -p "$snapdir"
chmod 700 "$snapdir"
snap="$snapdir/restore-snapshot-$(date +%Y%m%d-%H%M%S)-000000.tar"
set --
for f in drone_unit_manager.db drone_unit_manager.db-wal drone_unit_manager.db-shm \
         telemetry.db telemetry.db-wal telemetry.db-shm uploads; do
  if [ -e "$d/$f" ]; then set -- "$@" "$f"; fi
done
if [ "$#" -gt 0 ]; then
  (umask 077 && tar -C "$d" -cf "$snap.part" "$@")
  mv "$snap.part" "$snap"
  chown -R "$owner" "$snapdir"
  echo "The data as it was before this restore: $snap"
fi
rm -rf "$d/.restore-new"
mkdir "$d/.restore-new"
cp -a /restore/. "$d/.restore-new/"
# Sessions, trusted devices, one-time links and emailed codes in the backup end here: everyone signs in again.
python -m app.services.restore_sign_ins "$d/.restore-new/drone_unit_manager.db"
# Items under legal hold that the restored files would drop or change stop the restore here, before anything is
# replaced, unless --allow-held-changes was given; then each is recorded in the restored audit log.
held=0
python -m app.services.restore_holds "$d/drone_unit_manager.db" "$d/telemetry.db" \
  "$d/.restore-new/drone_unit_manager.db" "$d/.restore-new/telemetry.db" ${ALLOW_HELD_CHANGES:+--record} || held=$?
# Reading the live databases as root may have left files beside them; they go back to the data folder owner.
for f in drone_unit_manager.db drone_unit_manager.db-wal drone_unit_manager.db-shm \
         telemetry.db telemetry.db-wal telemetry.db-shm; do
  if [ -e "$d/$f" ]; then chown "$owner" "$d/$f"; fi
done
if [ "$held" -ne 0 ]; then
  rm -rf "$d/.restore-new"
  if [ "$held" -eq 3 ]; then rm -f "$snap"; fi
  exit "$held"
fi
mkdir -p "$d/.restore-new/uploads"
chown -R "$owner" "$d/.restore-new"
rm -f "$d"/drone_unit_manager.db "$d"/drone_unit_manager.db-wal "$d"/drone_unit_manager.db-shm
rm -f "$d"/telemetry.db "$d"/telemetry.db-wal "$d"/telemetry.db-shm
rm -rf "$d/uploads"
mv "$d/.restore-new/drone_unit_manager.db" "$d/.restore-new/telemetry.db" "$d/.restore-new/uploads" "$d/"
rm -rf "$d/.restore-new"'

main() {
  local yes=0 key="" start=1 backup="" allow_held=0
  while [[ $# -gt 0 ]]; do
    case "$1" in
      --yes | -y) yes=1 ;;
      --no-start) start=0 ;;
      --allow-held-changes) allow_held=1 ;;
      --key)
        [[ -n "${2:-}" ]] || die "--key needs a file"
        key=$2
        shift
        ;;
      -h | --help)
        usage
        exit 0
        ;;
      -*)
        usage >&2
        exit 2
        ;;
      *)
        [[ -z "$backup" ]] || die "give one backup file"
        backup=$1
        ;;
    esac
    shift
  done
  [[ -n "$backup" ]] || {
    usage >&2
    exit 2
  }

  local dir
  dir=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
  [[ -f "$dir/docker-compose.yml" ]] || die "$dir is not a Drone Unit Manager install (no docker-compose.yml). Nothing was changed"
  [[ -f "$dir/.env" ]] || die "put .env back in $dir from the password manager first (chmod 600 .env). Nothing was changed"
  [[ -f "$backup" ]] || die "there is no backup file $backup. Nothing was changed"
  [[ "$backup" == /* ]] || backup=$PWD/$backup
  command -v age >/dev/null 2>&1 || die "age is not installed on this machine (sudo apt install age). Nothing was changed"

  local secret=""
  if [[ -n "$key" ]]; then
    [[ -r "$key" ]] || die "cannot read the secret key file $key (run this as root). Nothing was changed"
    secret=$(grep -Eo '^AGE-SECRET-KEY-1[02-9AC-HJ-NP-Z]{58}$' "$key" | head -n 1) || true
  else
    printf 'The backup secret key (AGE-SECRET-KEY-1..., not shown): '
    IFS= read -rs secret || true
    echo
  fi
  [[ "$secret" =~ ^AGE-SECRET-KEY-1[02-9AC-HJ-NP-Z]{58}$ ]] || die "that is not an age secret key. Nothing was changed"

  local tmp
  tmp=$(mktemp -d)
  # shellcheck disable=SC2064 # expand now: tmp is local
  trap "rm -rf '$tmp'" EXIT
  chmod 700 "$tmp"
  mkdir "$tmp/restore"
  echo "Decrypting $backup"
  # The key reaches age through a pipe (printf is built in, so it is in no process list), never a file.
  age -d -i <(printf '%s\n' "$secret") "$backup" | tar -C "$tmp/restore" --no-same-owner -xf - ||
    die "could not decrypt $backup with that key (is it the key the backups are made for?). Nothing was changed"
  secret=""
  [[ -f "$tmp/restore/drone_unit_manager.db" && -f "$tmp/restore/telemetry.db" ]] ||
    die "$backup is not a scripts/backup.sh backup (no drone_unit_manager.db and telemetry.db). Nothing was changed"

  # The restore steps run from the image; scripts newer than the image would fail with the app already stopped.
  (cd "$dir" && docker compose run --rm --no-deps -T --entrypoint python "$SERVICE" \
    -c 'import app.services.restore_sign_ins, app.services.restore_holds') >/dev/null 2>&1 ||
    die "this install's image cannot run the restore steps in these scripts. Nothing was changed: pull the matching image first"

  echo "Install: $dir"
  echo "Restores both databases and the upload folder from $backup."
  echo "Everything entered in the app since that backup is lost. The data as it is now is kept first in"
  echo "backups/restore-snapshots/ in the data folder. Everyone signs in again afterwards."
  if [[ $yes -ne 1 ]]; then
    local answer=""
    printf 'Restore this backup? [y/N] '
    if ! read -r answer; then
      echo
      die "no answer; nothing was changed (use --yes to skip the question)"
    fi
    if [[ ! "$answer" =~ ^[Yy]([Ee][Ss])?$ ]]; then
      echo "Nothing was changed."
      return 0
    fi
  fi

  cd "$dir"
  echo "Stopping the app (docker compose stop $SERVICE)."
  docker compose stop "$SERVICE" || die "could not stop the app, so the restore stopped; nothing was changed. Check it with docker compose ps"
  local -a held_env=()
  [[ $allow_held -eq 0 ]] || held_env=(-e ALLOW_HELD_CHANGES=1)
  local swapped=0
  docker compose run --rm --no-deps -T --user 0 --entrypoint sh ${held_env[@]+"${held_env[@]}"} -v "$tmp/restore:/restore:ro" \
    "$SERVICE" -c "$SWAP" || swapped=$?
  if [[ $swapped -eq 3 ]]; then
    echo "Starting the app again on its own data (docker compose up -d)."
    docker compose up -d --wait || echo "restore: the app did not start healthy. Check docker compose logs $SERVICE" >&2
    die "the backup would remove or change the items under legal hold listed above. Nothing was changed. To restore anyway, run this again with --allow-held-changes; each item is then recorded in the audit log"
  fi
  [[ $swapped -eq 0 ]] ||
    die "the restore did not finish, and the app is stopped. If a snapshot was named above, the data as it was is in it (docs/self-hosting.md says how to put it back). Fix what stopped it, then run this again"

  if [[ $start -eq 1 ]]; then
    echo "Starting the app (docker compose up -d)."
    docker compose up -d --wait || die "the data is restored, but the app did not start healthy. Check docker compose logs $SERVICE"
    echo "Restored from $backup."
  else
    echo "Restored from $backup. The app is left stopped."
  fi
  if [[ -n "$key" ]]; then
    echo "Remove the secret key from this server again: shred -u $key"
  fi
}

main "$@"
exit $?
