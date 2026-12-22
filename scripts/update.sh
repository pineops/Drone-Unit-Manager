#!/usr/bin/env bash
# Copied and adapted from scripts/update.sh in pineops/signal90 at commit a4c206d.
# Updates a Drone Unit Manager Compose install to a newly published image: backs up first, pulls the image, pins it by
# digest, and restarts with Docker Compose. It changes no file of the install (.env, docker-compose.override.yml and
# the data stay as they are), never touches Docker volumes and never runs `docker compose down`.
#
#   scripts/update.sh [--dry-run] [--yes] [--image <image>] [--backup-out <folder>] [--backup-key <public key file>]
#                     [--no-backup]
#
# Before anything changes it takes an encrypted backup with scripts/backup.sh (as root, through sudo when needed), as
# <backup folder>/pre-update-<date>-<time>.tar.age, and stops if that fails. It records the image the app ran before
# (its local id and, when it came from a registry, its digest) and that backup in var/last-update, readable by root
# only, so scripts/revert.sh can put both back. Then it pulls the new image, tags that exact digest with the name the
# Compose file runs, and starts it (docker compose up -d --no-build --wait). When the last update did not finish, its
# backup and the image before it stay the ones to go back to.
#
# Only the image changes. When a release changes docker-compose.yml or docker/caddy, its notes say so; copy those
# files from the release first (in a git clone: git pull), then run this.
set -euo pipefail

SERVICE=drone-unit-manager
DEFAULT_IMAGE=ghcr.io/pineops/drone-unit-manager:latest

usage() {
  cat <<'EOF'
Usage: scripts/update.sh [--dry-run] [--yes] [--image <image>] [--backup-out <folder>] [--backup-key <file>] [--no-backup]
  --dry-run     Show what would happen, change nothing.
  --yes         Do not ask before updating.
  --image       The image to update to. Default: ghcr.io/pineops/drone-unit-manager:latest
                (a release tag such as :4.0.0, or an image pinned @sha256:..., also works).
  --backup-out  Where the backup made before the update goes. Default: /var/backups/drone-unit-manager
  --backup-key  A file holding the age public key that backup is encrypted to. Default: the key set in the app.
  --no-backup   Do not back up first. scripts/revert.sh can then not undo the update.
EOF
}

die() {
  echo "update: $*" >&2
  exit 1
}

# One field of var/last-update (lines of name=value).
record_field() {
  local file=$1 name=$2
  sed -n "s/^$name=//p" "$file" | head -n 1
}

# Writes var/last-update in one step: when the update ran, the image before it (local id and registry digest, or
# "none"), the image it moves to, the backup made first (or "none"), and whether it finished.
write_record() {
  local file=$1
  printf 'date=%s\nprevious_image=%s\nprevious_ref=%s\nnew_ref=%s\nbackup=%s\nstatus=%s\n' \
    "$2" "$3" "$4" "$5" "$6" "$7" > "$file.new"
  mv -f "$file.new" "$file"
}

# The image name the app's service runs, as Compose resolves it (the override file included).
app_image() {
  docker compose config 2>/dev/null | awk -v svc="  $SERVICE:" '
    /^  [^ ]/ { service = $0 }
    service == svc && $1 == "image:" { print $2; exit }
  '
}

# The first registry digest (name@sha256:...) of a local image, or nothing for one built here.
repo_digest() {
  docker image inspect -f '{{range .RepoDigests}}{{println .}}{{end}}' "$1" 2>/dev/null | awk 'NF { print; exit }'
}

# The image's name without its tag or digest: ghcr.io/owner/name from ghcr.io/owner/name:tag. A registry port
# (host:5000/name) is kept, since the tag is only what follows the last colon after the last slash.
image_repo() {
  local ref=${1%%@*} last
  last=${ref##*/}
  if [[ "$last" == *:* ]]; then ref=${ref%:*}; fi
  printf '%s' "$ref"
}

main() {
  local dry_run=0 yes=0 no_backup=0 image=$DEFAULT_IMAGE backup_out=/var/backups/drone-unit-manager backup_key=""
  while [[ $# -gt 0 ]]; do
    case "$1" in
      --dry-run) dry_run=1 ;;
      --yes | -y) yes=1 ;;
      --no-backup) no_backup=1 ;;
      --image | --backup-out | --backup-key)
        local flag=$1 value=${2:-}
        [[ -n "$value" ]] || die "$flag needs a value"
        case "$flag" in
          --image) image=$value ;;
          --backup-out)
            # Recorded for scripts/revert.sh, which may run from another folder, so made absolute.
            [[ "$value" == /* ]] || value="$PWD/$value"
            backup_out=$value
            ;;
          *) backup_key=$value ;;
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
  [[ "$image" =~ ^[a-z0-9][a-z0-9.-]*(:[0-9]+)?(/[a-z0-9._-]+)+(:[A-Za-z0-9._-]+|@sha256:[0-9a-f]{64})?$ ]] ||
    die "--image must be an image name such as $DEFAULT_IMAGE (got \"$image\"); nothing was changed"
  if [[ -n "$backup_key" && "$backup_key" != /* ]]; then backup_key="$PWD/$backup_key"; fi

  local dir
  dir=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
  [[ -f "$dir/docker-compose.yml" && -f "$dir/.env" ]] ||
    die "$dir does not look like a Drone Unit Manager install (it needs docker-compose.yml and .env); nothing was changed"
  if [[ $no_backup -ne 1 && ! -f "$dir/scripts/backup.sh" ]]; then
    die "$dir/scripts/backup.sh is missing, so no backup can be made first; nothing was changed. Run again with --no-backup to update without one"
  fi
  cd "$dir"

  local target cid previous_image previous_ref
  target=$(app_image)
  [[ -n "$target" ]] || die "could not read the app's image name with docker compose config (check .env); nothing was changed"
  cid=$(docker compose ps -q "$SERVICE" 2>/dev/null || true)
  if [[ -n "$cid" ]]; then
    previous_image=$(docker inspect -f '{{.Image}}' "$cid")
  else
    previous_image=$(docker image inspect -f '{{.Id}}' "$target" 2>/dev/null) ||
      die "the app is not installed yet (no container and no $target image); start it with docker compose up -d first"
  fi
  previous_ref=$(repo_digest "$previous_image")

  echo "Install: $dir"
  echo "Runs now: ${previous_ref:-$previous_image}"
  echo "Updates to: $image (pinned by its digest once pulled, and run as $target)"
  [[ $no_backup -eq 1 ]] || echo "Backs up both databases and the upload folder first (scripts/backup.sh, into $backup_out)."
  if [[ $dry_run -eq 1 ]]; then
    echo "Dry run: nothing was changed."
    return 0
  fi
  if [[ $yes -ne 1 ]]; then
    local answer=""
    printf 'Update now? [y/N] '
    if ! read -r answer; then
      echo
      die "no answer; nothing was changed (use --yes to skip the question)"
    fi
    if [[ ! "$answer" =~ ^[Yy]([Ee][Ss])?$ ]]; then
      echo "Nothing was changed."
      return 0
    fi
  fi

  # The backup and the record come before anything changes, so scripts/revert.sh can undo the update. After an update
  # that did not finish, the app may already be part way to the new version, so the backup and image saved before that
  # one stay the ones to go back to.
  local record="$dir/var/last-update" backup=none stamp when
  mkdir -p "$dir/var"
  chmod 700 "$dir/var"
  if [[ -f "$record" ]] && grep -qx 'status=started' "$record"; then
    echo "The last update did not finish: its backup and the image before it stay the ones scripts/revert.sh puts back."
    when=$(record_field "$record" date)
    previous_image=$(record_field "$record" previous_image)
    previous_ref=$(record_field "$record" previous_ref)
    backup=$(record_field "$record" backup)
  else
    when=$(date +%Y-%m-%dT%H:%M:%S%z)
    stamp=$(date +%Y-%m-%d-%H%M%S)
    if [[ $no_backup -eq 1 ]]; then
      echo "Not backing up first (--no-backup). scripts/revert.sh cannot undo this update."
    else
      local -a backup_args=(--install "$dir" --out "$backup_out" --name "pre-update-$stamp")
      [[ -z "$backup_key" ]] || backup_args+=(--key "$backup_key")
      echo "Backing up first (scripts/backup.sh)."
      local ok=1
      if [[ $EUID -eq 0 ]]; then
        bash "$dir/scripts/backup.sh" "${backup_args[@]}" || ok=0
      else
        sudo bash "$dir/scripts/backup.sh" "${backup_args[@]}" || ok=0
      fi
      [[ $ok -eq 1 ]] || die "the backup failed, so the update stopped; nothing was changed. Fix the backup, or run again with --no-backup to update without one"
      backup="$backup_out/pre-update-$stamp.tar.age"
    fi
  fi
  write_record "$record" "$when" "$previous_image" "${previous_ref:-none}" pending "$backup" started

  echo "Pulling $image"
  docker pull "$image" || die "could not pull $image; the app was not changed. Check this machine can reach the registry"
  local new_ref new_id
  if [[ "$image" == *@sha256:* ]]; then
    new_ref=$image
  else
    new_ref=$(repo_digest "$image" | grep -F "$(image_repo "$image")@" || true)
    [[ -n "$new_ref" ]] || new_ref=$(repo_digest "$image")
  fi
  [[ -n "$new_ref" ]] || die "could not read the digest of $image; the app was not changed"
  new_id=$(docker image inspect -f '{{.Id}}' "$new_ref")
  write_record "$record" "$when" "$previous_image" "${previous_ref:-none}" "$new_ref" "$backup" started
  if [[ "$new_id" == "$previous_image" ]]; then
    echo "The app already runs $new_ref."
  fi

  # That exact digest, under the name Compose runs, so a later pull of the tag cannot change what runs.
  docker tag "$new_ref" "$target"
  echo "Restarting with $new_ref (docker compose up -d --no-build --wait)."
  docker compose up -d --no-build --wait ||
    die "the new version did not start healthy (docker compose logs $SERVICE). To go back: sudo scripts/revert.sh"
  write_record "$record" "$when" "$previous_image" "${previous_ref:-none}" "$new_ref" "$backup" finished
  echo "Done. Check the app, then docker compose ps. To undo this update: sudo scripts/revert.sh"
}

main "$@"
exit $?
