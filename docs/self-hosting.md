<!-- Copied and adapted from docs/self-hosting.md in pineops/signal90 at commit a4c206d (HTTPS modes, ports, shared Caddy, backup keys). -->
# Self-Hosting Guide

Running Drone Unit Manager on one Linux machine with Docker Compose, with Caddy in front of it, and on Unraid. Every
install runs Caddy as its reverse proxy: the app publishes no port of its own and is reached through Caddy alone.
Upgrading an install from before 4.0.0 (one container publishing port 3014): see `docs/upgrading.md`, "4.0.0:
moving behind Caddy".

## What you get

`docker compose up -d` starts two containers:

| Container | What it does |
| --------- | ------------ |
| `caddy` | The front door on ports 80 and 443. With a domain name it gets an HTTPS certificate automatically. |
| `drone-unit-manager` | The app: the web pages, the API, the scheduled jobs (backups, syncs, digests). |

The app keeps everything in one Docker volume, `dum-data`, mounted at `/app/data`: the database
(`drone_unit_manager.db`), the telemetry database (`telemetry.db`), uploaded files (`uploads/`) and the app's own
backups (`backups/`).

The two containers share a small network of their own, `edge` (a /29, `EDGE_SUBNET`), and are on no other. Caddy
has a fixed address on it (`CADDY_IP`, by default `172.30.28.2`). The app believes a client address sent in a
forwarding header only from that one address, so only Caddy can tell it who the visitor is: not the network's gateway
(`172.30.28.1`), which the host and anything reaching a published port connect from. Sign-in limits, address blocks
and the audit log all key on that address. The app's own outbound traffic (email, syncs) leaves through the same
network.

Every container starts with no Linux capabilities and cannot gain any. Caddy adds back only the right to listen on
ports 80 and 443; the app adds back only what its entrypoint needs to give `/app/data` to the app's user (99:100)
before it drops to that user for good. Each container keeps at most five 10 MB log files. The app has a 2 GB memory
limit.

## 1. Prepare the machine

- A Linux machine (Ubuntu Server 24.04 LTS or Debian 12 work well) with at least 2 CPU cores, 4 GB of memory and
  40 GB of disk. Flight telemetry is the largest part of the data; give the disk room for it.
- Docker Engine and the Docker Compose plugin 2.24.4 or later. Follow Docker's own install page for your
  distribution, then check `docker --version` and `docker compose version`.
- Who runs Docker: anyone in the `docker` group has the same power as root on this machine. Add only the people who
  run the server.
- `age` on the machine (`sudo apt install age`), for `scripts/restore.sh`.
- A fixed address on your network. For access from outside the building, either a domain name pointing to this
  machine with ports 80 and 443 reaching it from the internet, or a tunnel or load balancer that serves HTTPS for you.
- An email account the app can send from. Sign-in codes are emailed.

## 2. Download and configure

Put the files from the release in a folder of their own, for example `/opt/drone-unit-manager`: in a git clone, or
by copying `docker-compose.yml`, `.env.example`, `docker/caddy/` and `scripts/` from the release.

    cd /opt/drone-unit-manager
    cp .env.example .env
    chmod 600 .env

Fill in `.env`:

| Setting | What to put |
| ------- | ----------- |
| `SITE_DOMAIN` | Your domain name, for HTTPS (section 3). Use a name of its own, such as `dum.your-county.example`, not the agency's bare domain: browsers are told to use HTTPS for it and every name under it. Empty for the other two modes. |
| `PUBLIC_ORIGIN` | The address people type, with its scheme (section 3). Required. |
| `SECRETS_KEY` | `openssl rand -base64 32`. Required. Copy it to your password manager: a restore onto a new machine needs it. |
| `SECRET_KEY` | Leave it empty: the app makes one and keeps it in the data folder. |
| `TZ` | Your time zone, such as `America/Chicago`. |
| `CADDY_TRUSTED_PROXIES` | Only when a tunnel or load balancer is in front of Caddy (section 3). |
| `CADDY_CLIENT_IP_HEADERS` | Leave it unset, except for Cloudflare mode (section 3). |
| `EDGE_SUBNET`, `CADDY_IP`, `EDGE_IP_RANGE` | Leave them unset unless `172.30.28.0/29` clashes with your network or another install. Then set all three: another private /29, its second address, and its upper half (for `192.0.2.8/29`: `192.0.2.10` and `192.0.2.12/30`). Docker picks the app's address from `EDGE_IP_RANGE`, so it never takes Caddy's. |
| `TRUSTED_PROXIES` | Leave it unset: it follows `CADDY_IP` (as a /32). At startup the app logs a warning when it covers Docker's default bridge gateway (`172.17.0.1`), a private range wider than a /24, or a private range holding its own gateway, such as the whole edge network. |

No setting holds a default key: the app will not start without `PUBLIC_ORIGIN` and `SECRETS_KEY`.

## 3. HTTPS modes

Caddy picks its configuration from `SITE_DOMAIN` when it starts:

| Mode | When | Caddy | `PUBLIC_ORIGIN` |
| ---- | ---- | ----- | --------------- |
| Own domain | `SITE_DOMAIN` set | `docker/caddy/Caddyfile.https`: automatic certificate, every HTTP request (by IP address too) redirected to `https://` and the domain | `https://` and the domain |
| HTTPS from in front | A tunnel or a cloud load balancer serves HTTPS | `docker/caddy/Caddyfile.lan` (plain HTTP on port 80); `CADDY_TRUSTED_PROXIES` names the tunnel or load balancer | The `https://` address people use |
| Closed local network | No domain name at all | `docker/caddy/Caddyfile.lan`, plain HTTP on port 80 only | `http://` and the machine's address |

**Own domain.** DNS for the domain must point to this machine, and ports 80 and 443 must reach it from the
internet, so Caddy can get and renew its certificate. Browsers are told to use HTTPS only for the domain
(`Strict-Transport-Security`): the app sends the header on every response, and Caddy adds its own only to the error
pages it writes itself when the app cannot answer. Once a browser has seen it, it keeps it for the time it says, for
the name and every name under it. Never switch the name back to plain HTTP.

**HTTPS from in front.** Leave `SITE_DOMAIN` empty and set `PUBLIC_ORIGIN` to the `https://` address the tunnel or
load balancer serves. The provider must pass the browser's `Host` header through unchanged and send requests to
Caddy's port 80 (or the port in your override file). Caddy sees only the provider's address, the same for every
visitor, unless `CADDY_TRUSTED_PROXIES` lists it:

- A tunnel connector on this machine or your local network: the address it connects to Caddy from, for example
  `CADDY_TRUSTED_PROXIES=192.0.2.15/32`. Give the connector a fixed address so you can list it. Caddy's access log
  (`/data/access.log` in the `caddy-data` volume) shows the address each request came from.
  `CADDY_TRUSTED_PROXIES=private_ranges` is simpler but believes any device on your local network about the address
  it claims: such a device could get another address blocked, and the address it claims is what the audit log
  records. Use it only when every device on that network is trusted.
- A cloud load balancer or a proxy service with published ranges: those ranges, IPv4 and IPv6, separated by spaces.

From those addresses only, Caddy takes the visitor's address from `X-Forwarded-For`, read from the right past the
trusted proxies, and passes it to the app as `X-Forwarded-For`. It always removes `CF-Connecting-IP` and `X-Real-IP`,
so the app reads nothing else.

**Cloudflare mode.** Behind a Cloudflare Tunnel or Cloudflare's proxy, the visitor's address is in
`CF-Connecting-IP`. To read it, set both:

    CADDY_TRUSTED_PROXIES=192.0.2.15/32
    CADDY_CLIENT_IP_HEADERS=CF-Connecting-IP X-Forwarded-For

where `CADDY_TRUSTED_PROXIES` lists only the `cloudflared` connector's fixed address (a tunnel) or Cloudflare's
published IPv4 and IPv6 ranges (Cloudflare's proxy pointing at this machine). Never combine Cloudflare mode with any
other proxy, `private_ranges` or a load balancer: they pass on a `CF-Connecting-IP` the visitor made up, and Caddy
would believe it. Without Cloudflare mode, a Cloudflare tunnel still works; Caddy reads `X-Forwarded-For`, which
`cloudflared` also sets. Caddy restarts to read a change (`docker compose up -d caddy`).

**Closed local network.** Leave `SITE_DOMAIN` empty and set `PUBLIC_ORIGIN` to `http://` and the address people type
(for example `http://192.0.2.10`). Passwords and the emailed sign-in codes then cross the network unencrypted, the
sign-in cookie is not marked Secure, and the app logs a warning at every start. Use it only on a network where nobody
untrusted can see the traffic, or for a test machine. No self-signed or internal certificate is used.

**What Caddy does in every mode.** Its admin API is off. Requests larger than the app's largest upload (a 500 MiB
archive plus its form) are refused at the door. Responses are compressed. Its access log rolls at 50 MiB, keeps 10
files for at most 14 days, removes `Referer` and `Location`, and redacts any `token` query value and any reset,
confirmation or sign-in link code in a path (the app puts those codes after `#`, which browsers never send, so they
should never appear there). Security headers stay in the app.

**Ports 80 and 443 taken.** When the machine already uses them, publish Caddy on other ports in
`docker-compose.override.yml` beside `docker-compose.yml` (Compose reads it automatically; never change the ports in
`docker-compose.yml` itself, which a release may replace):

    services:
      caddy:
        ports: !override
          - "8380:80"

Leave `SITE_DOMAIN` empty and include the port in `PUBLIC_ORIGIN` (for example `http://192.0.2.10:8380`, or the
tunnel's `https://` address when a tunnel points at that port). Automatic HTTPS for a domain needs ports 80 and 443
from the internet.

## 4. First start

    cd /opt/drone-unit-manager
    docker compose up -d
    docker compose ps

`drone-unit-manager` should be "healthy" within a minute; Caddy starts only after it is. Open `PUBLIC_ORIGIN` in a
browser and complete the setup wizard (README, "First-Run Setup"). Then in the app:

1. Settings, Integrations: set up email and send a test email. Sign-in codes need it.
2. Settings, General, Backup & Restore: paste the backup public key (section 5).

If email is not working and nobody can sign in, an admin with access to the server can make a one-time sign-in
link: `docker compose exec drone-unit-manager python -m app.cli admin-signin <username>`.

## 5. Backups

A backup has two parts, kept in different places:

- **The data**: both databases and the upload folder, encrypted.
- **The keys**: `.env` (`SECRETS_KEY` above all) and the backup's age secret key. Keep them in a password manager,
  never beside the backups. Saved email and Skydio passwords inside a backup can be read only with the
  `SECRETS_KEY` in use when it was made, and the backup itself only with the age secret key.

**Once: the backup key pair.** On another computer, not the server: `age-keygen -pq=false -o dum-backup-key.txt`. It
prints the public key (it starts with `age1`, 62 characters). `-pq=false` asks for a classic key: without it,
age-keygen 1.4 and later make a post-quantum key (`age1pq1...`, about 2,000 characters), which the app refuses. An older
age-keygen that answers `flag provided but not defined: -pq` already makes classic keys: run it without `-pq=false`. Paste the public key in Settings, General, Backup & Restore, **Backup public
key**, and keep the file (the secret key) in the password manager. The server can then encrypt backups but not read
them.

**In the app.** The nightly backup (Settings, General, Backup & Restore) writes `dum-backup-*.zip.age` to
`/app/data/backups/app`, inside the data volume; Export Backup downloads one. These restore on the Setup page of a
fresh install, with the secret key (`docs/upgrading.md`, "Restoring a backup").

**Off the data volume: `scripts/backup.sh`.** A copy inside the volume is lost with it. `scripts/backup.sh` asks the
running app for an online copy of both databases and the upload folder, encrypted inside the container to the same
backup public key, and writes it to `/var/backups/drone-unit-manager/<YYYY-MM-DD>.tar.age`. Only that encrypted file
reaches `/var/backups/drone-unit-manager`; during the run the app keeps a plain copy of each database in a private
`.backup-*` folder in the data volume, removed as soon as it is in the archive. With no public key set in the app
(and no `--key` file) it refuses. A failed run publishes nothing and leaves an earlier backup for the same date as
it was. Run it once by hand to check it:

    sudo scripts/backup.sh

then nightly from root's crontab (`sudo crontab -e`), away from the app's own backup hour:

    30 1 * * * /opt/drone-unit-manager/scripts/backup.sh

`scripts/backup.sh --help` lists its options (`--out`, `--key`, `--install`, `--name`). Copy
`/var/backups/drone-unit-manager` to another machine or offsite storage, and delete old files on a schedule your
records policy allows. While it runs, the app needs free space in the data volume for a copy of both databases.

## 6. Updates

    cd /opt/drone-unit-manager
    sudo scripts/update.sh --dry-run
    sudo scripts/update.sh

It runs as root only, like `scripts/revert.sh`.

- It takes a backup with `scripts/backup.sh` first, as
  `/var/backups/drone-unit-manager/pre-update-<date>-<time>.tar.age`, and stops if that fails. `--backup-out` and
  `--backup-key` match the crontab line's `--out` and `--key`. `--no-backup` skips it; the update then cannot be
  undone with `scripts/revert.sh`.
- It records the image the app ran before (its local id and registry digest), Caddy's image before, and the backup in
  `var/last-update`, readable by root only.
- It pulls `ghcr.io/pineops/drone-unit-manager:latest` (or `--image`, such as a release tag `:4.0.0`). When the app
  already runs that image, it stops there and changes nothing: the record of the last real update stays the one
  `scripts/revert.sh` undoes. Otherwise it pulls Caddy's image again (`docker compose pull caddy`, newer patch
  releases of the same Caddy line), tags the app's exact digest with the name the Compose file runs, and restarts
  (`docker compose up -d --no-build --wait`). The app applies any database migration as it starts.
- It never changes `.env`, `docker-compose.override.yml` or any other file, never touches Docker volumes and never
  runs `docker compose down`. When a release changes `docker-compose.yml` or `docker/caddy/`, its notes say so: copy
  those files first (in a git clone, `git pull`), then run the update. After a change to `docker/caddy/`, run
  `docker compose restart caddy`.

**Undoing an update.** `scripts/revert.sh` puts back the app's image from before the last update, Caddy's (when it is
still on the machine), and the data from the backup that update took. Everything entered in the app since that backup is lost, so decide soon. The data as it is
at the revert is kept first in `backups/restore-snapshots/` in the data volume.

    sudo scripts/revert.sh

It asks for the backup's age secret key (paste it; it is not shown or stored), or reads it from `--key <file>`.
Because the data comes from before the update, no database downgrade is needed. To go back to an older version while
keeping what was entered since, follow the downgrade steps in `ROLLBACK.md` instead.

## 7. Restore

From a `scripts/backup.sh` backup, for example on a new machine after a disk failure:

1. Set up the machine and folder as in sections 1 and 2, with `.env` from the password manager. Its `SECRETS_KEY`
   must be the one in use when the backup was made.
2. Start the app once (`docker compose up -d`) so the volume exists.
3. Restore, pasting the backup's secret key when asked:

       sudo scripts/restore.sh /var/backups/drone-unit-manager/2026-11-24.tar.age

It decrypts and reads the backup through before it changes anything, so a wrong key or a damaged backup changes
nothing. Then it stops the app, writes the data as it is now to `backups/restore-snapshots/` in the data volume, and
stops if that fails. It replaces both databases and the upload folder, and starts the app, which brings an older
backup's database up to date.

To put a snapshot back by hand: stop the app (`docker compose stop drone-unit-manager`), extract the snapshot's
`drone_unit_manager.db`, `telemetry.db` and `uploads` into the data volume in place of the current ones (removing any
`-wal` and `-shm` files beside the databases), and start it.

After the restore everyone signs in again: the restored database comes back with no sessions, trusted devices,
one-time links (password reset, sign-in, email change) or waiting sign-in codes. Audit entries written since the backup
are not in the restored database; they stay in the snapshot, so keep it as the record. If the backup would remove or
change items under legal hold, the script lists them and stops before replacing anything, and nothing changes; run it
again with `--allow-held-changes` to restore anyway, and each item is recorded in the restored audit log (`--yes` does
not skip this check). The image must match the scripts: if it cannot run the restore steps, the script stops before
the app does and says to pull the matching image first.

A backup the app made itself (`.zip.age`) is restored on the Setup page of a fresh install instead: take a
`scripts/backup.sh` backup of the current data, remove the data volume, start the app and restore there
(`docs/upgrading.md`, "Restoring a backup", gives the exact steps).

## 8. Unraid

Unraid keeps the existing container template (`unraid-template.xml`). Caddy runs as a second container beside it, and
the two share a custom Docker network.

1. **The network.** In Settings, Docker, set "Preserve user defined networks" to Yes (Docker must be stopped to
   change it). Then in a terminal:

       docker network create --subnet 172.30.28.0/29 --ip-range 172.30.28.4/30 dum-edge

   Docker gives the app an address from the upper half (`--ip-range`), and Caddy gets the fixed `172.30.28.2` below.
   If that /29 clashes with your network, use another private /29, its second address for Caddy and its upper half
   for `--ip-range`.
2. **The app's container.** Edit the Drone Unit Manager container:
   - Network Type: `Custom : dum-edge`.
   - Remove the Web UI Port mapping, so the app is reached only through Caddy.
   - Trusted Proxies: `172.30.28.2/32` (Caddy's fixed address only, never the whole network: its gateway,
     `172.30.28.1`, is where Unraid itself connects from).
   - Public Origin: the address people will use (section 3).
   - Extra Parameters (advanced view), for the same hardening as Compose:
     `--restart unless-stopped --cap-drop ALL --cap-add CHOWN --cap-add DAC_OVERRIDE --cap-add FOWNER --cap-add SETUID --cap-add SETGID --security-opt no-new-privileges:true --log-opt max-size=10m --log-opt max-file=5`
3. **The Caddy container.** Copy `Caddyfile.https` and `Caddyfile.lan` from `docker/caddy/` in the release to
   `/mnt/user/appdata/dum-caddy/etc`. Then Add Container, with no template:
   - Name `dum-caddy`, Repository `caddy:2.11-alpine`, Network Type `Custom : dum-edge`.
   - Paths: `/mnt/user/appdata/dum-caddy/etc` to `/etc/caddy` (read only), `/mnt/user/appdata/dum-caddy/data` to
     `/data`, `/mnt/user/appdata/dum-caddy/config` to `/config`.
   - Variables: `DUM_UPSTREAM` = `DroneUnitManager:8000` (the app container's name and port), `SITE_DOMAIN` and
     `CADDY_TRUSTED_PROXIES` (and `CADDY_CLIENT_IP_HEADERS` for Cloudflare mode) as in section 3.
   - Ports: container port 80 (and 443 with a domain). Unraid's own web interface normally holds 80 and 443 on the
     host: either move it (Settings, Management Access) or map Caddy to other host ports, such as 8380, and follow
     "Ports 80 and 443 taken" in section 3.
   - Post Arguments: `caddy run --config /etc/caddy/Caddyfile.lan --adapter caddyfile` (use `Caddyfile.https` with a
     domain).
   - Extra Parameters: `--ip 172.30.28.2 --restart unless-stopped --cap-drop ALL --cap-add NET_BIND_SERVICE --security-opt no-new-privileges:true --log-opt max-size=10m --log-opt max-file=5`
   If Caddy logs "permission denied" for `/data` or `/config`, give those two folders to root:
   `chown -R 0:0 /mnt/user/appdata/dum-caddy/data /mnt/user/appdata/dum-caddy/config`.
4. Start the app container, then Caddy. Point the tunnel, if any, at Caddy's host port instead of 3014.

Updates on Unraid stay as before (Apply after a new tag, or change the Repository tag); take a backup from the app
first. `scripts/update.sh`, `revert.sh` and `backup.sh` are for Compose installs.

## 9. Cloud machines

The same Compose layout runs on a cloud virtual machine. Keep the containers away from the instance metadata service,
where the machine's cloud role and its credentials live: after the first start, and after a reboot if your firewall
tool clears Docker's rules, run

    sudo scripts/block-imds.sh

It adds one rule to Docker's `DOCKER-USER` chain dropping traffic from `EDGE_SUBNET` to `169.254.169.254`. Both
containers are on that network only, so the rule covers both; a service you add on another network in
`docker-compose.override.yml` is not covered. The app uses no cloud role. Cloud hosting otherwise has its own guide.

## Troubleshooting

| Problem | Check |
| ------- | ----- |
| The site does not load | `docker compose ps`; `docker compose logs caddy drone-unit-manager`. |
| The app never becomes healthy | `docker compose logs drone-unit-manager`. It names a missing `PUBLIC_ORIGIN` or `SECRETS_KEY`. |
| No HTTPS certificate | DNS for `SITE_DOMAIN` must point here, and ports 80 and 443 must reach this machine. `docker compose logs caddy`. |
| Everyone shares one address, or "Too many failed sign-ins from this network" for everyone | Behind a tunnel or load balancer, `CADDY_TRUSTED_PROXIES` must list it. `TRUSTED_PROXIES` must be unset or Caddy's address as a /32. The app logs a warning at start when `TRUSTED_PROXIES` covers `172.17.0.1`, a wide private range or a range holding its own gateway. |
| Settings, General shows "Forwarding headers came from ..." under **Server Warnings** | The named address is the peer that connected to the app and sent forwarding headers; `TRUSTED_PROXIES` does not name it, so the headers were ignored. Add it to `TRUSTED_PROXIES` (as a /32, then restart the app) only if it is your own reverse proxy (Caddy, or the proxy in front of the app on Unraid): until then every visitor behind it shares that address. If no proxy is in front of the app, a visitor sent the headers, they are being ignored, and nothing needs changing; never add a visitor's address. The warning clears at the next restart. |
| "Operation not permitted" from a container | Every service starts with no Linux capabilities; a service you added in `docker-compose.override.yml` may need its own `cap_add`. |
| The app was killed for memory | Raise `mem_limit` for `drone-unit-manager` in `docker-compose.override.yml`. |
| Health | `curl -fsS https://<your domain>/api/health`, or `docker compose exec drone-unit-manager curl -fsS http://localhost:8000/api/health`. |

## After installing: checklist

1. `docker compose config` prints the merged file with no errors.
2. `docker compose ps` shows only Caddy with published ports; the app has none.
3. With `SITE_DOMAIN` set, `curl -I http://<machine address>/` answers 301 with `Location: https://<domain>/`,
   and `curl -I https://<domain>/` carries `Strict-Transport-Security` once.
4. A forged header does not move the client address: `curl -H 'X-Forwarded-For: 203.0.113.9' -H 'CF-Connecting-IP:
   203.0.113.9' https://<domain>/api/health`, then sign in once with a wrong password; the Audit Log records your
   real address, not 203.0.113.9. In Cloudflare mode, send the same request straight to the machine's address, not
   through Cloudflare: the Audit Log still records the real address.
5. `docker compose exec drone-unit-manager grep NoNewPrivs /proc/1/status` prints `NoNewPrivs: 1`.
6. `sudo scripts/backup.sh` writes a `.tar.age` file, and `scripts/restore.sh` on a spare machine brings it back.
