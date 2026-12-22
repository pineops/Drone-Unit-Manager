#!/usr/bin/env bash
# Copied and adapted from scripts/update.sh in pineops/signal90 at commit a4c206d.
# Updates a Drone Unit Manager Compose install to a newly published image: backs up first, pulls the image, pins it by
# digest, and restarts with Docker Compose. It changes no file of the install (.env, docker-compose.override.yml and
# the data stay as they are), never touches Docker volumes and never runs `docker compose down`.
#
#   sudo scripts/update.sh [--dry-run] [--yes] [--image <image>] [--backup-out <folder>]
#                          [--backup-key <public key file>] [--no-backup]
#
# Run it as root. Before anything changes it takes an encrypted backup with scripts/backup.sh, as
# <backup folder>/pre-update-<date>-<time>.tar.age, and stops if that fails. It records the images the app and Caddy
# ran before (the app's local id and, when it came from a registry, its digest; Caddy's local id) and that backup in
# var/last-update, readable by root only, so scripts/revert.sh can put them back. Then it pulls the new app image and
# Caddy's, tags that exact app digest with the name the Compose file runs, and starts both (docker compose up -d
# --no-build --wait). When the last update did not finish, its backup and the images before it stay the ones to go
# back to. When the app already runs the new image, it changes nothing and keeps the record of the last update.
#
# Only the images change. When a release changes docker-compose.yml or docker/caddy, its notes say so; copy those
# files from the release first (in a git clone: git pull), then run this.
set -euo pipefail

SERVICE=drone-unit-manager
PROXY=caddy
DEFAULT_IMAGE=ghcr.io/pineops/drone-unit-manager:latest

usage() {
  cat <<'EOF'
Usage: sudo scripts/update.sh [--dry-run] [--yes] [--image <image>] [--backup-out <folder>] [--backup-key <file>] [--no-backup]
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

# Writes var/last-update in one step: when the update ran, the app image before it (local id and registry digest, or
# "none"), the image it moves to, the backup made first (or "none"), whether it finished, and Caddy's image name and
# its local id before the update (or "none").
write_record() {
  local file=$1
  printf 'date=%s\nprevious_image=%s\nprevious_ref=%s\nnew_ref=%s\nbackup=%s\nstatus=%s\ncaddy_image=%s\ncaddy_previous_image=%s\n' \
    "$2" "$3" "$4" "$5" "$6" "$7" "$8" "$9" > "$file.new"
  mv -f "$file.new" "$file"
}

# The image name a service runs, as Compose resolves it (the override file included).
service_image() {
  docker compose config 2>/dev/null | awk -v svc="  $1:" '
    /^  [^ ]/ { service = $0 }
    service == svc && $1 == "image:" { print $2; exit }
  '
}

# The local id of the image a service's container runs, else of its image name, else nothing.
service_image_id() {
  local cid
  cid=$(docker compose ps -q "$1" 2>/dev/null || true)
  if [[ -n "$cid" ]]; then
    docker inspect -f '{{.Image}}' "$cid"
  else
    docker image inspect -f '{{.Id}}' "$2" 2>/dev/null || true
  fi
}

# A registry digest (name@sha256:...) of a local image: the one for repository $2 when it has one, else its first, or
# nothing for an image built here. An image pulled from two places has a digest for each.
repo_digest() {
  local digests match
  digests=$(docker image inspect -f '{{range .RepoDigests}}{{println .}}{{end}}' "$1" 2>/dev/null | awk 'NF' || true)
  match=$(awk -v want="$2@" 'index($0, want) == 1 { print; exit }' <<<"$digests")
  if [[ -z "$match" ]]; then match=$(head -n 1 <<<"$digests"); fi
  printf '%s' "$match"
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
  # The record is root's alone, and the backup runs as root.
  if [[ $EUID -ne 0 ]]; then die "run this as root (sudo scripts/update.sh); nothing was changed"; fi

  local dir
  dir=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
  [[ -f "$dir/docker-compose.yml" && -f "$dir/.env" ]] ||
    die "$dir does not look like a Drone Unit Manager install (it needs docker-compose.yml and .env); nothing was changed"
  if [[ $no_backup -ne 1 && ! -f "$dir/scripts/backup.sh" ]]; then
    die "$dir/scripts/backup.sh is missing, so no backup can be made first; nothing was changed. Run again with --no-backup to update without one"
  fi
  cd "$dir"

  local target previous_image previous_ref caddy_target caddy_previous
  target=$(service_image "$SERVICE")
  [[ -n "$target" ]] || die "could not read the app's image name with docker compose config (check .env); nothing was changed"
  previous_image=$(service_image_id "$SERVICE" "$target")
  [[ -n "$previous_image" ]] ||
    die "the app is not installed yet (no container and no $target image); start it with docker compose up -d first"
  previous_ref=$(repo_digest "$previous_image" "$(image_repo "$target")")
  caddy_target=$(service_image "$PROXY")
  caddy_previous=$(service_image_id "$PROXY" "$caddy_target")

  echo "Install: $dir"
  echo "Runs now: ${previous_ref:-$previous_image}"
  echo "Updates to: $image (pinned by its digest once pulled, and run as $target)"
  [[ -z "$caddy_target" ]] || echo "Pulls Caddy's image again: $caddy_target"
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
  local record="$dir/var/last-update" backup=none stamp when resumed=0
  mkdir -p "$dir/var"
  chmod 700 "$dir/var"
  rm -f "$record.prev"
  if [[ -f "$record" ]] && grep -qx 'status=started' "$record"; then
    echo "The last update did not finish: its backup and the images before it stay the ones scripts/revert.sh puts back."
    resumed=1
    when=$(record_field "$record" date)
    previous_image=$(record_field "$record" previous_image)
    previous_ref=$(record_field "$record" previous_ref)
    backup=$(record_field "$record" backup)
    caddy_previous=$(record_field "$record" caddy_previous_image)
  else
    # Kept aside until this update changes something, so a run that finds nothing new leaves the last record as it was.
    if [[ -f "$record" ]]; then cp -p "$record" "$record.prev"; fi
    when=$(date +%Y-%m-%dT%H:%M:%S%z)
    stamp=$(date +%Y-%m-%d-%H%M%S)
    if [[ $no_backup -eq 1 ]]; then
      echo "Not backing up first (--no-backup). scripts/revert.sh cannot undo this update."
    else
      local -a backup_args=(--install "$dir" --out "$backup_out" --name "pre-update-$stamp")
      [[ -z "$backup_key" ]] || backup_args+=(--key "$backup_key")
      echo "Backing up first (scripts/backup.sh)."
      bash "$dir/scripts/backup.sh" "${backup_args[@]}" || die "the backup failed, so the update stopped; nothing was changed. Fix the backup, or run again with --no-backup to update without one"
      backup="$backup_out/pre-update-$stamp.tar.age"
    fi
  fi

  echo "Pulling $image"
  docker pull "$image" || die "could not pull $image; the app was not changed. Check this machine can reach the registry"
  local new_ref new_id
  if [[ "$image" == *@sha256:* ]]; then
    new_ref=$image
  else
    new_ref=$(repo_digest "$image" "$(image_repo "$image")")
  fi
  [[ -n "$new_ref" ]] || die "could not read the digest of $image; the app was not changed"
  new_id=$(docker image inspect -f '{{.Id}}' "$new_ref")
  if [[ $resumed -eq 0 && "$new_id" == "$previous_image" ]]; then
    # Nothing to update: the record of the last real update stays the one scripts/revert.sh undoes.
    if [[ -f "$record.prev" ]]; then mv -f "$record.prev" "$record"; else rm -f "$record"; fi
    echo "The app already runs $new_ref; nothing was changed."
    [[ "$backup" == none ]] || echo "The backup made first stays: $backup"
    return 0
  fi
  if [[ -n "$caddy_target" ]]; then
    echo "Pulling $caddy_target"
    docker compose pull "$PROXY" || die "could not pull Caddy's image ($caddy_target); the app was not changed. Check this machine can reach the registry"
  fi

  # Recorded as started only now, just before the running app can change: a pull that failed leaves the record of
  # the last real update as it was, still the one scripts/revert.sh undoes.
  write_record "$record" "$when" "$previous_image" "${previous_ref:-none}" "$new_ref" "$backup" started \
    "${caddy_target:-none}" "${caddy_previous:-none}"

  # That exact digest, under the name Compose runs, so a later pull of the tag cannot change what runs.
  docker tag "$new_ref" "$target"
  echo "Restarting with $new_ref (docker compose up -d --no-build --wait)."
  docker compose up -d --no-build --wait ||
    die "the new version did not start healthy (docker compose logs $SERVICE). To go back: sudo scripts/revert.sh"
  write_record "$record" "$when" "$previous_image" "${previous_ref:-none}" "$new_ref" "$backup" finished \
    "${caddy_target:-none}" "${caddy_previous:-none}"
  rm -f "$record.prev"
  echo "Done. Check the app, then docker compose ps. To undo this update: sudo scripts/revert.sh"
}

main "$@"
exit $?
