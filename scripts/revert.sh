#!/usr/bin/env bash
# Copied and adapted from scripts/revert.sh in pineops/signal90 at commit a4c206d.
# Undoes the last update: puts back the images the app and Caddy ran before it and the data from the backup
# scripts/update.sh made just before it (var/last-update names them). Everything entered in the app since that backup is lost; the data
# as it is now is kept first, in backups/restore-snapshots/ in the data folder. Run it as root:
#
#   sudo scripts/revert.sh [--yes] [--key <secret key file>] [--allow-held-changes]
#
# The data comes back through scripts/restore.sh, which asks for the backup's age secret key unless --key names a
# file holding it. Since the restored databases were written by the version before the update, no Alembic downgrade
# is needed: the older image finds the schema it knows. To go back while keeping what was entered since the update,
# use the downgrade steps in ROLLBACK.md instead. The previous image is taken from this machine, or pulled by its
# digest when it is no longer here, before anything stops. Caddy's previous image is put back when it is still on this
# machine; otherwise Caddy keeps the one it runs, which reads the same configuration. scripts/restore.sh refuses a
# restore that would remove or change items under legal hold; --allow-held-changes is passed on to it only when given
# here.
set -euo pipefail

SERVICE=drone-unit-manager

usage() {
  cat <<'EOF'
Usage: sudo scripts/revert.sh [--yes] [--key <secret key file>] [--allow-held-changes]
  --yes  Do not ask before going back.
  --key  A file holding the backup's age secret key. Default: scripts/restore.sh asks for it.
  --allow-held-changes
         Go back even if the backup would remove or change items under legal hold (passed to
         scripts/restore.sh, which records each in the audit log). Without it such a revert changes nothing.
EOF
}

die() {
  echo "revert: $*" >&2
  exit 1
}

# One field of var/last-update (lines of name=value).
record_field() {
  local file=$1 name=$2
  sed -n "s/^$name=//p" "$file" | head -n 1
}

# The image name the app's service runs, as Compose resolves it (the override file included).
app_image() {
  docker compose config 2>/dev/null | awk -v svc="  $SERVICE:" '
    /^  [^ ]/ { service = $0 }
    service == svc && $1 == "image:" { print $2; exit }
  '
}

main() {
  local yes=0 key="" allow_held=0
  while [[ $# -gt 0 ]]; do
    case "$1" in
      --yes | -y) yes=1 ;;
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
      *)
        usage >&2
        exit 2
        ;;
    esac
    shift
  done
  if [[ -n "$key" && "$key" != /* ]]; then key="$PWD/$key"; fi
  # The record is root's alone, and the restore runs as root.
  if [[ $EUID -ne 0 ]]; then die "run this as root (sudo scripts/revert.sh). Nothing was changed"; fi

  local dir
  dir=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
  local record="$dir/var/last-update"
  [[ -f "$record" ]] || die "there is no update to undo ($record is missing; scripts/update.sh writes it). Nothing was changed"
  [[ -f "$dir/scripts/restore.sh" ]] || die "$dir/scripts/restore.sh is missing. Nothing was changed"
  local backup previous_image previous_ref new_ref when caddy_image caddy_previous
  backup=$(record_field "$record" backup)
  previous_image=$(record_field "$record" previous_image)
  previous_ref=$(record_field "$record" previous_ref)
  new_ref=$(record_field "$record" new_ref)
  when=$(record_field "$record" date)
  caddy_image=$(record_field "$record" caddy_image)
  caddy_previous=$(record_field "$record" caddy_previous_image)
  if [[ -z "$backup" || "$backup" == none ]]; then
    die "the last update ran with --no-backup, so there is no backup to go back to. Nothing was changed. To go back keeping the data, see ROLLBACK.md"
  fi
  [[ -f "$backup" ]] || die "the backup made before the update, $backup, is missing. Nothing was changed. Copy it back from your offsite copies, then run this again"
  [[ "$previous_image" =~ ^sha256:[0-9a-f]{64}$ ]] || die "$record does not name the image from before the update. Nothing was changed"

  cd "$dir"
  local target
  target=$(app_image)
  [[ -n "$target" ]] || die "could not read the app's image name with docker compose config (check .env). Nothing was changed"
  # The previous image must be here before anything stops.
  if ! docker image inspect "$previous_image" >/dev/null 2>&1; then
    [[ "$previous_ref" == *@sha256:* ]] || die "the image from before the update ($previous_image) is no longer on this machine and has no registry digest to pull it by. Nothing was changed"
    echo "Pulling $previous_ref"
    docker pull "$previous_ref" || die "could not pull $previous_ref. Nothing was changed. Check this machine can reach the registry"
  fi

  echo "Install: $dir"
  echo "Goes back to ${previous_ref:-$previous_image} from $new_ref, and to the data in $backup (from the update of $when)."
  echo "Everything entered in the app since that backup is lost. The data as it is now is kept first, in"
  echo "backups/restore-snapshots/ in the data folder."
  if [[ $yes -ne 1 ]]; then
    local answer=""
    printf 'Go back? [y/N] '
    if ! read -r answer; then
      echo
      die "no answer; nothing was changed (use --yes to skip the question)"
    fi
    if [[ ! "$answer" =~ ^[Yy]([Ee][Ss])?$ ]]; then
      echo "Nothing was changed."
      return 0
    fi
  fi

  local -a restore_args=(--yes --no-start)
  [[ -z "$key" ]] || restore_args+=(--key "$key")
  [[ $allow_held -eq 0 ]] || restore_args+=(--allow-held-changes)
  bash "$dir/scripts/restore.sh" "${restore_args[@]}" "$backup" ||
    die "the data was not put back (the reason is above), so the image was not changed either. Fix it, then run this again"

  # Only now, with the older data in place: the older image never starts on the newer database.
  docker tag "$previous_image" "$target"
  if [[ "$caddy_previous" =~ ^sha256:[0-9a-f]{64}$ && -n "$caddy_image" && "$caddy_image" != none ]]; then
    if docker image inspect "$caddy_previous" >/dev/null 2>&1; then
      docker tag "$caddy_previous" "$caddy_image"
    else
      echo "Caddy's image from before the update is no longer on this machine; Caddy keeps the one it runs."
    fi
  fi
  echo "Starting the version from before the update (docker compose up -d --no-build --wait)."
  docker compose up -d --no-build --wait ||
    die "the data and the image are back, but the app did not start healthy. Check docker compose logs $SERVICE"
  # The undone update's record is kept aside, so it is not taken for one to undo again.
  mv -f "$record" "$dir/var/reverted-update"
  echo "Reverted. The data from before the revert is in backups/restore-snapshots/ in the data folder."
  if [[ -n "$key" ]]; then
    echo "Remove the secret key from this server again: shred -u $key"
  fi
}

main "$@"
exit $?
