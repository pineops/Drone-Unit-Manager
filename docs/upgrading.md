# Upgrading

## Release checks: image scan and database step

The release build scans the image and stops before publishing if it finds a
fixable HIGH or CRITICAL package issue. If a build is blocked, read the scan
output in the run log. Either update the named package (rebuild, or bump the
base image or dependency) or have the owner decide whether to accept it, and
record that decision before re-running. Issues with no fix available do not
block.

Behind a reverse proxy or tunnel, set `TRUSTED_PROXIES` before upgrading (see
"Reverse Proxy" in the README). The login lock counts failures per address, so
without it every visitor shares the proxy's address.

## 4.1.0: what changes on upgrade

- **Unencrypted backups no longer restore.** The restore refuses a plain
  `.zip` backup (one made before 4.0.0) with a message saying so. To restore
  one, encrypt it first to the backup public key, on a computer with
  [age](https://age-encryption.org):
  `age -r <backup public key> -o old-backup.zip.age old-backup.zip`. Then
  restore `old-backup.zip.age` with the matching secret key as usual. Delete
  the unencrypted copy afterwards.
- **One account per email address.** Before upgrading, give every account
  its own address on the Users page (addresses are compared without case,
  for the letters A to Z). If two accounts still share one, the upgrade
  stops at migration 0025 and the container does not start; the container
  log names the user ids. Migration 0024 (the id counter repair) is already
  applied by then and stays applied. To recover:
  1. With the container stopped, run the 4.1.0 image once on the same data
     folder and environment, in place of its normal start:
     `docker run --rm --user <PUID>:<PGID> --env-file <env file> -v <data folder>:/app/data -w /app --entrypoint alembic <4.1.0 image> downgrade 0023_flight_soft_delete`
     (use the volume and environment your container normally runs with).
     Undoing 0024 changes no data.
  2. Start 4.0.0 again, give each listed account its own address on the
     Users page, then upgrade to 4.1.0 again.

  Afterwards, an address another account has is refused when an admin
  creates or edits a user. A backup whose accounts share an address does not
  restore on 4.1.0; the restore names the user ids and changes nothing.
  Restore it on 4.0.0, fix the addresses, and take a new backup.
- **Flight plan times are stored in UTC.** Existing plan times are read as
  the unit's local time (the display time zone in Settings) and converted.
  They show the same on screen. An API client that sends a time with no
  offset is taken as local time, as before. Plan times in a backup from
  before 4.1.0 are converted the same way when it is restored, using the
  backup's display time zone.
- **A password reset revokes the account's API keys.** This covers the
  emailed link and an admin's reset. Changing your own password keeps them.
- **A maintenance record or schedule with documents filed under it cannot
  be deleted.** Delete each of its documents, then have an administrator
  purge them from Recently deleted. A document on legal hold cannot be
  purged.
- **API keys get their own permissions.** Each key now holds permissions
  from the role list in place of its read-only switch and areas. The upgrade
  gives every existing key what it reached before: each area it named (all
  areas but the audit log, when it named none) becomes that area's
  permissions, view permissions only for a read-only key. Some requests now
  need a second permission they did not check before, because a key's value
  counts on the route too: an export needs the view permission for what it
  exports, generating a report needs the view permission for everything the
  report draws on (a key that had only the Reports area gets neither), and
  the audit log CSV needs **Export CSV** as well as the audit log's view. A read-only key loses pages that check a change permission,
  such as recently deleted flights and documents. Search moved from the old
  Operations area to Reports and exports, and weather, ADS-B and place search
  now need the Flights or Flight plans view permission. Changing flight
  purposes and refreshing a flight from Skydio now need the Settings area. Check each key on Settings, API Tokens after the upgrade. Users,
  sign-in security, settings and backups are new opt-ins, off for every
  existing key. A backup from before 4.1.0 restores its keys the same way.
- **Export Backup runs in the background.** The page shows its progress and
  a **Download** button when it is ready, and refreshing the page no longer
  loses it. The finished file waits in `backups/exports` in the data folder
  until the next export or a restart. Scripts can keep using
  `GET /api/backup/export`, which still streams the backup.
- **Sign in with a username or the account's email address.** Text with an
  @ is taken as an email address (capitals do not matter) and never as a
  username. The sign-in limits count against the account however it is
  named. A new username cannot contain @. An existing account whose username
  has an @ signs in with its email address.
- **A completed password reset clears the account's failed sign-in counts**,
  so the new password is not refused for failures made with the old one.

## 4.0.0: what changes on upgrade

4.0.0 is a security release. Sign-in, sessions, email, backups, stored secrets
and the way the app is deployed all change. Read this whole section before
upgrading, and do the steps under "Before you upgrade" first. Going back to
3.7.2 is under "Rollback" at the end of this section.

### Before you upgrade

1. **Set `PUBLIC_ORIGIN` and `SECRETS_KEY`.** 4.0.0 will not start without
   either.
   - **Unraid with auto-update: the container stops at this release until
     both are set.** An existing Unraid container does not pick up new
     template fields by itself, so an auto-update to 4.0.0 leaves it
     stopped. Before the update reaches it, edit the container and add both
     as variables (Add another Path, Port, Variable, Label or Device; type
     Variable): `PUBLIC_ORIGIN` and `SECRETS_KEY`. Or turn auto-update off
     for this container and set its Repository to the 3.7.2 image listed in
     `ROLLBACK.md` until you are ready (3.7.2 was published before the
     repository move, so `ghcr.io/pineops` has no 3.7.2 tag). If it has
     already stopped, add the two variables and start it: no data is changed
     while it is stopped.
   - **`PUBLIC_ORIGIN`** is the address people type to reach the app, scheme
     and host only, for example `https://dum.example.gov` (on Unraid, the new
     **Public Origin** field). Behind a proxy or tunnel, it is the proxy's
     https address, not the container's. With `http://` the app starts but
     logs a warning: the sign-in cookie cannot be marked Secure. Signing in
     from any other address (for example the server's IP) is refused with a
     message naming the configured one.
   - **`SECRETS_KEY`** encrypts the SMTP password and the Skydio token in the
     database. Make one with `openssl rand -base64 32` and set it as
     `SECRETS_KEY` (on Unraid, the new masked **Secrets Key** field), or put
     it in a file outside the data folder and set `SECRETS_KEY_FILE` to that
     file's path. Keep a copy where you keep other passwords: without it,
     those settings cannot be read and must be entered again. Staging and
     production use different keys.
2. **Make email work: an address for every user, and SMTP over TLS or port
   465.** Signing in now needs a 6-digit code emailed to the account's
   address, for every role by default.
   - On the Users tab, check that every active user has an address. A user
     without one cannot sign in after the upgrade until an admin adds one.
     After the upgrade, Settings, General, **Email Readiness** lists anyone
     still missing one. From now on, setup and **Add User** require an
     address.
   - The app will not send the SMTP username and password over an
     unencrypted connection. In Integrations, Email (SMTP), turn on **Use
     TLS**, or use port 465. A server that offers no STARTTLS is refused,
     never used in plain text. The SMTP server's certificate must be valid
     for its host name. Changing the SMTP host or username without entering
     a new password clears the saved one.
   - Choose **Send Test Email** before upgrading. If email stops after the
     upgrade, the health page says why (see "If email is not working" below).
3. **Make a backup key pair.** Backups are now always encrypted with
   [age](https://age-encryption.org). On another computer, run
   `age-keygen -pq=false -o dum-backup-key.txt`. `-pq=false` asks for a
   classic key: without it, age-keygen 1.4 and later make a post-quantum key
   (its public key starts with `age1pq1` and runs to about 2,000 characters),
   which the app refuses. An older age-keygen that answers
   `flag provided but not defined: -pq` already makes classic keys: run it
   without `-pq=false`. The file holds the secret key; the public key (it
   starts with `age1`, 62 characters) is printed. After the upgrade, paste
   the public key in Settings, General, Backup & Restore, **Backup public
   key**. Keep the secret key file off the server, somewhere you can reach if
   the server is lost: without it no backup can be restored.
4. **Know that every address starts unconfirmed, and digests pause until it
   is confirmed.** After the upgrade no address counts as confirmed. The
   first sign-in code entered confirms the address, and so does a
   confirmation link (an admin can send one from **Edit user**). Digests and
   flight requirement emails go only to confirmed addresses, so they stop for
   each user until that user confirms: a pilot or viewer let in with the
   password alone gets none until they open a confirmation link.
   - **Supervisors and admins: save the digest address again.** An address
     set under Email Digest, **Send to another address**, starts unconfirmed
     and gets no digest until it opens its link. Open Settings, General,
     Email Digest and choose **Save Preferences**: a link goes to that
     address. The card shows **Waiting for confirmation** until it is opened.
   - **Pilots without a login get no requirement emails.** Requirement
     emails go to the confirmed address of the pilot's linked, active user
     account. The email on a pilot record is no longer used for them.
5. **Right after the upgrade, sign in once as each admin**, so their
   addresses are confirmed and a password reset by email works for them.
6. **Move behind Caddy.** Follow "4.0.0: moving behind Caddy" below.

**If email is not working, use a one-time sign-in link.** On the server, run
`docker exec -it <container> python -m app.cli admin-signin <username>`
(with Compose, `docker compose exec drone-unit-manager python -m app.cli
admin-signin <username>`) for an active administrator. It prints a link that
works once, within 15 minutes, skips the code and is recorded in the audit
log. Fix email from Settings once signed in.

### What changes for users

**Signing in and sessions**

- **Everyone signs in again.** Sign-ins move from a token kept in the browser
  to a server session in an HttpOnly cookie. Sign-ins from before the upgrade
  stop working; each person sees the sign-in screen once.
- **Sign-in codes.** The code goes to the account's address. Admins and
  supervisors always need it; pilots and viewers can be let in with the
  password alone (Settings, General, **Sign-in Security**).
- **Trusted devices.** After entering a code, a person can tick "Trust this
  device" to skip the code there for 30 days (Settings can change it, 0 turns
  it off). Sign out other devices, an admin's Sign out of all devices, and a
  password change or reset all forget every trusted device. Sign out other
  devices also limits the browser it is chosen on to the normal 12 hours.
- **The server ends idle sessions.** A session ends after the **Idle lock**
  time without a request (30 minutes unless an admin changed it), and after
  12 hours whatever happens. An open page that is being used keeps itself
  signed in.
- **Log out signs out this browser only.** Other devices stay signed in.
  Settings, General has a **Signed-in Devices** card to see and sign out the
  others. Admins can sign a user out everywhere from **Edit user**.
- **Account changes end other sign-ins.** Changing your own password keeps
  this browser signed in and signs you out on every other device. Confirming a
  new address for your own account does the same, keeping the browser you open
  the link in if you are signed in there. An admin's password
  reset, role or active status change, or address change for another user
  signs that person out everywhere.
- **Accounts not used for 90 days lock.** The count starts at the upgrade, so
  nobody is locked by it on the first day. A locked account is unlocked by a
  password reset (Forgot your password, or an admin's reset). The days are in
  Settings, General, **Sign-in Security**; 0 turns the lock off.
- **Forgot your password.** The sign-in page links to it. A reset link goes
  only to a confirmed address and works once, within 1 hour. Asking again
  sends another link that ends when the first does, so nobody can cancel a
  link by asking for more. Links carry their code after "#", so it never
  reaches a server or proxy log.
- **Sign-in limits are kept in the database.** Five password attempts for one
  account from one address, right or wrong, refuse that address for 15
  minutes. Ten wrong passwords for an account from anywhere mark it: its next
  sign-in needs the code, whatever its role or device, until a sign-in with a
  code or a password reset; they never lock the owner out. An address with 15
  wrong passwords in 15 minutes is blocked for 15 minutes, then 1 hour, then
  24 hours. Private and local addresses are never blocked; an admin can trust
  an office's public address and lift a block early under **Sign-in
  Security**. Behind a proxy, `TRUSTED_PROXIES` must be set, or every visitor
  shares the proxy's address. While forwarding headers arrive from a peer
  that `TRUSTED_PROXIES` does not name, Settings, General shows a **Server
  Warnings** card naming that peer's address.
- **Changing an email address.** A changed address takes effect only when the
  new address opens the confirmation link sent to it; the old address is
  told. If another account has that address confirmed by the time the link
  is opened, the link is refused and nothing changes. A sign-in code does not
  confirm an address another account already has confirmed. Changing your
  own address needs your current password.
- **Changes must come from the app's own address.** A change made with the
  sign-in cookie from any other origin is refused with 403. API tokens are
  not affected.
- **Photo links are plain links.** Photos load with the sign-in cookie and the
  same permission checks as the rest of the app; the signed, expiring links
  are gone. A copied photo link does nothing for someone who is not signed in.

**Backups and restore**

- **Scheduled backups stop until the key is set.** With no backup public key
  they refuse to run, raise a critical alert and show on the health page.
  Export Backup stays off until the key is saved. New backups are named
  `dum-backup-*.zip.age` (scheduled) and `drone_unit_manager_backup_*.zip.age`
  (downloads).
- **Existing backups.** Unencrypted `.zip` backups made before the upgrade
  still restore on 4.0.0 (from 4.1.0 they must be encrypted first; see
  4.1.0 above). Scheduled ones stay in `/app/data/backups/app` and are no
  longer counted or rotated: once encrypted backups are running, delete the
  old `.zip` files, since they hold every setting and password hash in the
  clear. Downloaded `.zip` backups elsewhere should be deleted or kept
  somewhere as safe as the database.
- **Restoring takes the secret key.** The restore form (Setup page) takes the
  encrypted file and the secret key (`AGE-SECRET-KEY-1...`) together. The key
  is used for that restore only and is never stored or logged. A wrong key
  changes nothing. API tokens cannot restore. "Restoring a backup" below
  gives the steps for each kind of install.
- **A restore signs everyone out.** Backups never hold sessions. After any
  restore (the Setup page, `scripts/restore.sh` or `scripts/revert.sh`) there
  are no sessions, trusted devices, password reset links, sign-in links,
  email-change links or waiting sign-in codes: everyone, the person who ran
  the restore included, signs in again.
- **A restore saves a snapshot first.** Before replacing anything, a restore
  writes both databases and the upload folder to
  `/app/data/backups/restore-snapshots/restore-snapshot-*.tar`; the newest 3
  are kept. If the snapshot cannot be written, nothing is restored. To go back
  to a snapshot, stop the container, extract the tar, put
  `drone_unit_manager.db`, `telemetry.db` and `uploads` back in the data
  folder (removing any `-wal` and `-shm` files beside the databases), and
  start it.
- **Restoring onto a machine with a different `SECRETS_KEY` loses the saved
  secrets.** The SMTP password and the Skydio token in a backup open only
  with the `SECRETS_KEY` in use when it was made. Restored under another key,
  they cannot be read, so no sign-in code can be emailed and the one-time
  sign-in link is the only way in. On the server, run the `admin-signin`
  command (see "If email is not working" above) for an active administrator
  from the restored data, and open the printed link within 15 minutes. Then,
  in Integrations, enter the SMTP password again and choose **Send Test
  Email**, and enter the Skydio token again. Settings, General, **Server
  Warnings** names every saved secret that still cannot be read. To avoid
  all this, restore with the old key in place.
- **The audit log is append-only.** Database triggers refuse any change to or
  deletion of a recorded audit entry. Only a restore lifts them, inside its
  own transaction, to detach this install's entries from the user ids it
  replaces; they are back before it commits.
- **`scripts/restore.sh` and `scripts/revert.sh` drop audit entries written
  since the backup from the live log.** They put whole database files back,
  so the audit log becomes the backup's copy: every entry written between the
  backup and the restore is gone from the Audit Log page. A copy stays in the
  snapshot the script writes first (`backups/restore-snapshots/` in the data
  folder); keep that snapshot as the record. They do not drop or change items
  under legal hold unless run with `--allow-held-changes` (see "Restoring a
  backup", Legal holds). The Setup page restore is different: it adds the
  backup's entries to the install's own. The scripts and the image must
  match: pull the 4.0.0 image before running the 4.0.0 `scripts/restore.sh`.

**API tokens**

- **API tokens keep working, and follow their owner.** Scripts that send
  `Authorization: Bearer dum_...` need no change. Any other bearer value is
  now refused. Disabling the admin who made a token, or changing them to
  another role, revokes all their tokens in the same save, with an audit
  entry for each; restoring the account does not bring them back. Every
  request also checks that the owner is still an active admin (401
  otherwise), which covers tokens of accounts changed before the upgrade.
- **Tokens of an unused account stop until it is unlocked.** An owner who has
  not signed in within the inactivity period gets 401 on every token too: the
  token request itself checks the dates and locks the account, as a sign-in
  attempt would. The tokens are not revoked: they work again once the
  account is unlocked (a password reset).
- **Some actions need a signed-in admin.** Releasing a legal hold and purging
  deleted flights, documents or photos refuse tokens with 403. Flight imports
  (`/api/export/flights/import`, `/api/export/excel/import`) need the Flights
  area; a token with only Reports & Dashboard now gets 403 there.

**Evidence, flights and outside services**

- **Releasing a legal hold needs an admin and a reason.** Supervisors still
  place holds. The reason goes on the audit entry. A photo on hold can no
  longer be detached from its flights and incidents (409).
- **Deleting a flight moves it to Deleted.** A deleted flight leaves every
  list, total, report and export but keeps its telemetry and links, and can
  be restored from **Deleted** on the Flights page. Only a signed-in admin
  purges, and not while a linked photo is on legal hold. Bulk delete takes at
  most 100 flights.
- **Outside services have switches.** Settings, General, **Outside Services**
  has one switch each for address lookup, map backgrounds, aviation weather,
  forecast weather and ADS-B. All start on, so nothing changes until an admin
  turns one off. The user manual lists what each receives. The daily address
  backfill now also fills takeoff addresses a sync or import left empty, so
  the first run after the upgrade may look up older flights too, one a second.

**For admins: changing the secrets key**

Stop the app. Put both keys in a file readable only by you, for example
`rotate.env` with the lines `SECRETS_KEY=<new key>` and
`SECRETS_KEY_OLD=<old key>`, and run the command once in a throwaway
container on the same data folder, as the user that owns it (99:100 on
Unraid):

    docker run --rm --user 99:100 -v <data folder>:/app/data \
      --env-file rotate.env --entrypoint python <image> \
      -m app.cli rotate-secrets-key

With Docker Compose, put the new key in `.env` as `SECRETS_KEY`, then
`SECRETS_KEY_OLD=<old key> docker compose run --rm -e SECRETS_KEY_OLD
--entrypoint python drone-unit-manager -m app.cli rotate-secrets-key`.
It moves every secret setting to the new key, or changes nothing if one
will not open. Then start the app with `SECRETS_KEY` set to the new key, and
delete `rotate.env`. If the key is lost, the health page names the settings
to enter again.

### Rollback

Five migrations run on start, in this order:

- 0019 adds the `sessions` table.
- 0020 adds the sign-in tables and columns.
- 0021 encrypts the stored SMTP password and Skydio token with `SECRETS_KEY`.
- 0022 adds the triggers that make the audit log append-only.
- 0023 adds `flights.deleted_at` and `flights.deleted_by_id`.

An older image cannot undo them. To go back to 3.7.2, follow "Roll production
back to 3.7.2 (from 4.0.0)" in `ROLLBACK.md`: while 4.0.0 still works, take a
backup, enter again any setting Settings, General says `SECRETS_KEY` does not
open, and restore or purge every deleted flight; then run the downgrades
inside 4.0.0 from 0023 back to 0019 with the same `SECRETS_KEY`, and switch
the image. 3.7.2 cannot open the encrypted
`.zip.age` backups 4.0.0 writes.

## 4.0.0: moving behind Caddy

From 4.0.0 every install runs Caddy in front of the app, and the app
publishes no port of its own. Caddy gets the HTTPS certificate (or serves
plain HTTP behind a tunnel or on a closed local network), and it is the only
thing allowed to tell the app a visitor's address. `docs/self-hosting.md`
describes the layout and the three HTTPS modes. The steps below move an
existing single container that published port 3014. Do the 4.0.0 steps above
first (`PUBLIC_ORIGIN`, `SECRETS_KEY`, email, the backup key pair), and take a
backup from the app before you start.

**Docker Compose.** Your data stays where it is, as long as you run Compose
from the same folder (it names the volume after the folder) and the data
mount carries over, as below.

1. Find where the data is. In the install folder, run `docker compose config`
   and look at the app service's `volumes:`. The shipped file names the
   service `drone-unit-manager` and mounts the `dum-data` volume at
   `/app/data`. An install made from the old README example names it `app`
   and mounts a folder, such as `./data` (shown as a full path). Note which.
2. Stop the old app: `docker compose stop`. Nothing is removed.
3. Copy the release's `docker-compose.yml`, `.env.example`, `docker/caddy/`
   and `scripts/` into the folder, over the old files. Keep `.env`.
4. Write `docker-compose.override.yml` in the folder now, before anything
   starts, when either applies (one file can hold both):
   - The data is in a folder (step 1). Carry that mount over, or the app
     starts on an empty `dum-data` volume:

         services:
           drone-unit-manager:
             volumes: !override
               - ./data:/app/data

   - Ports 80 and 443 on this machine are taken, for example by a reverse
     proxy on the host. Give Caddy other ports; with a proxy on the same
     machine, publish them on 127.0.0.1 only:

         services:
           caddy:
             ports: !override
               - "127.0.0.1:8380:80"

   Run `docker compose config` again: the app's volume and Caddy's ports must
   be the ones you meant.
5. In `.env`:
   - Remove `PORT`; nothing reads it now.
   - Set `SITE_DOMAIN` for your own domain, or leave it empty behind a tunnel,
     a host reverse proxy or on a closed local network, and set
     `PUBLIC_ORIGIN` to match (see "HTTPS modes" in `docs/self-hosting.md`).
   - Remove `TRUSTED_PROXIES`, so it follows Caddy's fixed address. If it
     named your tunnel, put that address in `CADDY_TRUSTED_PROXIES` instead.
     A reverse proxy on the host that reaches Caddy through
     `127.0.0.1:8380` arrives from the edge network's gateway: set
     `CADDY_TRUSTED_PROXIES=172.30.28.1/32` (Caddy's access log shows the
     address it really connects from). That proxy must keep the browser's
     `Host` header and add the visitor's address to `X-Forwarded-For`.
   - If `SECRET_KEY` is `change-me-in-production`, make it empty. The app keeps
     using the key it saved in the data folder.
6. `docker compose up -d --remove-orphans`. The app is recreated without its
   port (an old `app` container is removed), and Caddy starts once the app is
   healthy.
7. Point the tunnel or the host reverse proxy at Caddy (port 80, or the port
   in your override file) instead of 3014.
8. Check: `docker compose ps` shows ports only on `caddy`; the site opens at
   `PUBLIC_ORIGIN` with your existing data; signing in with a wrong password
   records your own address in the Audit Log, not the tunnel's, the proxy's
   or `172.17.0.1`.

**Unraid or plain `docker run`.** Keep the container and its appdata. Create
the custom network, move the app onto it without its port, and add the Caddy
container at its fixed address, as in "Unraid" in `docs/self-hosting.md`. Set
Trusted Proxies to Caddy's address alone (`172.30.28.2/32`). An install whose
Trusted Proxies is `172.17.0.1` (a tunnel reaching the app through Docker's
default bridge) logs a startup warning until it moves: that address is also where every other container on
the default bridge comes from, so any of them could set the client address.

**Going back to one container.** See "Go back to the single-container layout"
in `ROLLBACK.md`. It does not change the version or the data.

## 3.7.2: what changes on upgrade

- **No new migration.** To go back to 3.7.1, change the Repository tag.
- **Public health check says only up or down.** `/api/health` returns
  `{"status":"ok"}`, or `{"status":"unhealthy"}` with HTTP 503 when a database
  cannot be reached. It no longer shows the version, the databases, backup and
  sync warnings or whether the API docs are served: an unauthenticated visitor
  could read them. The Docker health check and uptime monitors that check the
  status code are unaffected.
- **Admin health details.** `/api/health/details` returns the full report for
  an admin login or admin API token. Settings, General shows admins the
  version at the bottom; use it instead of curl to tell production from
  staging.
- **API Documentation card.** Shown to admins only, when the docs are on.

## 3.7.1: what changes on upgrade

3.7.0 was tagged but never deployed, so a 3.6.0 installation upgrades straight
to 3.7.1 and gets everything under "3.7.0" below as well.

- **No new migration.** 3.7.1 adds nothing beyond migration 0018 from 3.7.0.
  To go back to 3.6.0, see `ROLLBACK.md`.
- **Flights list.** A sortable **Distance** column (meters below 1 km,
  kilometers with one decimal above). **Location** shows the landing address
  when the takeoff address is empty.
- **Analytics.** The Flight Locations map zooms to fit all markers.
- **Compliance.** The Flight Requirements tab has a **Past missed periods**
  list across all pilots, filterable by requirement, with Excuse and
  Un-excuse for users with the excuse permission. Rolling requirements are not
  in it (their lapses stay on the pilot page).
- **Interface.** The page header shows the page name on every page, including
  detail pages; old `/currency` links open Compliance, Flight Requirements;
  Home and End keys work on the Compliance tabs; Fleet has no empty Actions
  column for users who cannot manage the fleet; the certification matrix puts
  the bulk-renewal checkbox beside its status icon, only on certifications
  with an expiry date; coordinates on the flight page show 7 decimals.

## 3.7.0: what changes on upgrade

- **Migration 0018 runs on start.** It adds the rolling requirement tables
  (`flight_requirement_lapses`, `flight_requirement_excusals`), each user's
  dashboard and analytics layout, and each aircraft's hourly operating cost.
  It drops `currency_rules` and `currency_rule_models` with their rows. To go
  back to 3.6.0, see `ROLLBACK.md`.
- **Currency is removed.** Rules, status, reminders, the dashboard tile, the
  pilot card, the Settings card and the Compliance section are gone. Flight
  Requirements take its place. Write down any currency rule you still need
  before upgrading and recreate it as a rolling requirement afterwards.
- **Currency API removed.** The `/api/currency` routes and the API token area
  entry are gone; calls return 404. The permission row "Certifications and
  currency" is now "Certifications" (keys unchanged).
- **Rolling requirements.** A new Rolling window period ("the last N days,
  weeks or months"). Each pilot is Current, Lapsed, Not yet due or Excused
  (until a date), checked daily; every lapse is saved with its start and end.
- **Score change.** Flight requirements take currency's 15 points in the
  compliance score: a pilot costs points when they missed the latest closed
  period of an active requirement or are lapsed on a rolling one now (a pilot
  counts once). Nothing is deducted while no requirement is active. The other
  parts of the score are unchanged.
- **Page move.** Flight Requirements and the requirement settings are tabs of
  the Compliance page (Overview, Flight Requirements, Setup). The sidebar has
  one Compliance entry; `/requirements` and `/settings?tab=requirements` open
  the Flight Requirements tab.
- **Background distance fill.** About four minutes after the first start, a
  background job fills distance, landing coordinates and landing time from
  stored telemetry for existing flights, then looks up landing addresses at
  one per second (about 35 to 40 minutes for a large history). Typed values are
  never replaced. It then runs daily, so a new flight gets its landing address
  the next day.
- **Hourly rates to set.** Flight cost estimates need an Hourly Operating Cost
  on each aircraft (Fleet, edit vehicle). Until one is set, flights without a
  typed cost show no cost.
- **Interface.** The desktop page header stays in place while pages scroll;
  the Dashboard and Analytics can be arranged per user (admins can save a unit
  default); the Flights selection bar is always shown to reviewers;
  Certifications has Matrix, By pilot and By urgency views.

## 3.6.0: what changes on upgrade

- **Migrations run on start.** 0016 moves each currency rule's vehicle model
  into a list; 0017 adds the Flight Requirements tables. Existing data is
  unchanged. To go back to 3.5.0, see `ROLLBACK.md` (requirement data is lost).
- **Currency rules pick models from the fleet.** The free-text model field is
  replaced by toggles, a rule can cover several models, and supervisors can
  manage currency rules (the Certifications and currency: Manage permission).
- **Currency API change for scripts.** Rules use `vehicle_models` (a list) in
  place of `vehicle_model`, in requests, responses and the currency status. A
  write that still sends `vehicle_model` is refused with 422.
- **Flight Requirements.** Fixed-period flight assignments with their own
  Settings tab, dashboard tile, pilot card, score, calendar deadlines, CSV and
  report. New permission rows: Flight requirements View (all roles), Manage and
  Excuse (supervisors by default). The compliance score is unchanged.
- **Requirement emails are off by default.** Turn on Send requirement emails in
  Settings, Flight Requirements, once SMTP is set up. The digest section is
  opt-in for each user.
- **A new daily job** closes requirement periods and, if emails are on, sends
  reminders and miss emails.
- **API tokens.** The Pilots area now also covers `/api/requirements`.
- **Before the upgrade:** rename any vehicle whose model is misspelled, so the
  model toggles show one entry per real model.

## 3.5.0: what changes on upgrade

- **Migrations run on start.** 0014 rebuilds every table so ids are never
  reused; 0015 drops the geofences table and its rows. To go back to 3.4.2,
  see `ROLLBACK.md`.
- **Geofences are removed.** The feature had an API but no screen.
- **Backups hold everything.** A backup now includes password hashes, API
  tokens, the SMTP password and the Skydio token, so a restore brings the whole
  install back. The file is not encrypted: store and share it like a password.
- **Restoring over a running install needs a typed confirmation.** Send the
  form field `confirm_restore` with the exact text `REPLACE ALL DATA` to
  `POST /api/backup/import`. Without it the restore is refused
  with 409. Everyone is signed out afterwards; passwords still work.
- **`CORS_ORIGINS` defaults to empty.** The app serves its own pages, so a
  production install needs none. Set it only for a page on another origin.
- **Login lock per address.** 10 failed sign-ins in 15 minutes lock that
  address out of the account; 50 across all addresses lock the account for
  15 minutes; a successful sign-in clears that address's count.
- **User manual rewritten.** Topics and One page views, with pictures. Every
  user can now change their own password under Settings, General.

## Restoring a backup

There are two supported ways to restore, by kind of backup. API tokens cannot
restore, and Settings has no restore screen.

**A `scripts/backup.sh` backup (`.tar.age`) on a Docker Compose install.**
Use `scripts/restore.sh` (`docs/self-hosting.md`, section 7):

1. Put `.env` back in the install folder if it is not there. Its
   `SECRETS_KEY` must be the one in use when the backup was made.
2. Run `sudo scripts/restore.sh <backup file>` and paste the backup's age
   secret key when asked.
3. It writes a snapshot of the current data first. If the backup would
   remove or change items under legal hold (see "Legal holds" below), it
   lists them and stops with nothing changed; run it again with
   `--allow-held-changes` to restore anyway, and each item is recorded in the
   audit log. `--yes` does not skip this check. Then it replaces both
   databases and the upload folder, and starts the app. Sign in again.

**A backup the app made (`.zip.age`, from Export Backup or the nightly
backup), on any install.** Restore it on the Setup page of a fresh install:
start the app on an empty data folder, then restore there.

1. Keep the current data: on Unraid, stop the container and rename its data
   folder (for example `/mnt/user/appdata/drone-unit-manager` to
   `drone-unit-manager-old`), then create an empty folder with the old name.
   With Compose, run `sudo scripts/backup.sh` first, then
   `docker compose stop drone-unit-manager` and
   `docker compose rm -f drone-unit-manager`. Then, for the shipped
   `dum-data` volume, `docker volume rm <name>`, where `docker volume ls`
   shows the name (it ends in `_dum-data`). For a folder mounted at
   `/app/data` instead (a `docker-compose.override.yml` such as
   `./data:/app/data`), removing the container leaves the folder full:
   rename it (`sudo mv data data-old`) and create an empty one with the old
   name, owned like the old one
   (`sudo mkdir data && sudo chown --reference=data-old data`).
2. Keep `SECRETS_KEY` the one in use when the backup was made.
3. Start the app (`docker compose up -d`, or start the container). With no
   users it prints an install token in the log and writes it to
   `install_token.txt` in the data folder.
4. Open the app at its `PUBLIC_ORIGIN` address. On the setup screen choose
   **Restore from a backup instead?**, choose the `.zip.age` file, paste the
   backup's age secret key and the install token, and choose
   **Restore Backup**.
5. Sign in. Keep the old data folder (or the backup from step 1) until you
   have checked the restored data: it is the only copy of anything entered
   since the backup, including audit entries and items placed under legal
   hold since then.

Either way everyone signs in again afterwards (see "A restore signs everyone
out" under 4.0.0).

**Legal holds.** The restore API on a running install
(`POST /api/backup/import`) accepts only a signed-in admin's browser session,
not an API token, and needs the typed confirmation `REPLACE ALL DATA`. If the
restore would remove or change a photo or document under legal hold, it is
refused with a list of the held items and nothing changes. A held photo's
flight and incident links, and the telemetry of its flights, count as part of
it: a link that differs from the backup's, a linked flight or incident the
backup does not carry, or (when the backup carries telemetry) a linked
flight's telemetry that differs, lists the photo too. To go ahead, the form
field `confirm_holds` must be the exact text `RESTORE HELD ITEMS`. Each held
item the restore removed or changed gets its own audit entry. A held item the
backup carries unchanged needs no confirmation.

`scripts/restore.sh` (and `scripts/revert.sh` through it) makes the same
comparison between the live database files and the restored ones before it
replaces anything. It lists the held items and stops with nothing changed,
unless `--allow-held-changes` is given; then each held item gets a
`restore_held_item` entry in the restored audit log. The Setup page restore
starts from an empty install, so it has nothing to compare: when the old
data folder holds items under legal hold, keep it for as long as the holds
apply.

The audit entries in a backup are added to this install's own, marked as
imported. One summary entry records the backup date, how many were added,
what was restored and the snapshot written first; a second entry
(`import_finish`) records the telemetry and file steps, including one that
failed. Backups from before the audit log recorded usernames restore the same
way. `scripts/restore.sh` is different: see "`scripts/restore.sh` and
`scripts/revert.sh` drop audit entries written since the backup" under 4.0.0.

## 3.1.10: the container fixes its data folder's ownership

From 3.1.10 the container starts as root only long enough to give the data
directory to the app's user, then drops to that user before the app starts. The
app itself still never runs as root. A data folder that is deleted and recreated,
or copied in as root, no longer stops the container: there is no manual `chown`.

The user is chosen with two variables, `PUID` and `PGID`, defaulting to `99` and
`100` (Unraid's `nobody:users`). Only files not already owned by that user are
changed, so a start does not rewrite a large data folder.

To use it, **remove `--user 99:100` from Extra Parameters** (the templates in the
repository no longer carry it). Leaving `--user` in place keeps the behaviour
described below: the container runs as that user from the start and the folder
must already be writable by it. `PUID=0` keeps root deliberately.

## To v3: the container no longer runs as root

Every version up to and including 2.2.0 ran the application as `root` inside the
container. From v3 it runs as an ordinary user, `app` (uid 1000, gid 1000).

Nothing outside `/app/data` is written at runtime, so this is the only thing
that changes: **the mapped host directory has to be writable by the user the
container runs as.** On an existing install that directory is owned by `root`,
because the container that created it was root, so it needs one of the two steps
below before the container will start.

The entrypoint checks this first and stops with an explicit message rather than
failing somewhere further in, so a container that exits immediately after an
upgrade is almost certainly this. Check the log.

### Unraid

`appdata` is conventionally owned by `nobody:users`, uid 99 gid 100. Add this to
the container's **Extra Parameters** (both templates in the repository already
carry it):

```
--user 99:100
```

Then hand the existing directory to that user, once, from the Unraid terminal:

```bash
chown -R 99:100 /mnt/user/appdata/drone-unit-manager
```

`--user` overrides the image's own user, so the uid the image was built with
stops mattering.

### Docker Compose or plain Docker

Either give the directory to uid 1000:

```bash
chown -R 1000:1000 /path/to/your/data
```

or run as whichever user already owns it:

```yaml
services:
  app:
    user: "1000:1000"   # or whatever `stat -c '%u:%g' /path/to/your/data` says
```

### Staying on root

Adding `--user 0:0` keeps the old behaviour. It is a valid escape hatch during a
migration, but it gives up what the change is for: a container escape from a
root process is an escape as root on the host.

## Checking it worked

```bash
docker exec <container> id
```

should print the uid the data directory is owned by, and

```bash
curl -s http://<host>:<port>/api/health
```

should return `{"status":"ok"}`. A container that starts but returns
`{"status":"unhealthy"}` (HTTP 503) cannot reach a database, which is usually a
data directory the process can read but cannot write.

The public endpoint says only up or down. To confirm the version and see
warnings (stale backup or sync, stopped scheduler, unwritable upload folders),
sign in as an admin: Settings, General shows the version at the bottom, and
`/api/health/details` returns the full report.
