# Rollback reference

## Release images

Production runs a pinned version tag on Unraid, not `:latest`.
Which version it runs is recorded in the owner's own notes, not here, so this
file changes only when a release is cut: each release PR adds its row below and
a "Roll production back" section for the release before it.
3.4.x and later read `TRUSTED_PROXIES`, set to the tunnel's address
(`172.17.0.1` on this host). 3.3.0 ignores that variable, so it can stay on a rollback.

The repository moved to github.com/pineops/Drone-Unit-Manager on 2026-12-17.
Releases after 3.7.2 publish to `ghcr.io/pineops/drone-unit-manager`. The
images below were built before the move and stay at `ghcr.io/jongaydos`.

| Version | Tag | Commit | Image | Extra Parameters |
| --- | --- | --- | --- | --- |
| 4.0.0 | `v4.0.0` | set when tagged | `ghcr.io/pineops/drone-unit-manager:4.0.0` (digest recorded after the tag build) | Unraid: network `dum-edge`, no published port, and the hardening flags in `docs/self-hosting.md` section 8; Compose: `docker-compose.yml` |
| 3.7.2 | `v3.7.2` | set when tagged | `ghcr.io/jongaydos/drone-unit-manager:3.7.2` (digest recorded after the tag build) | `--restart unless-stopped` |
| 3.7.1 | `v3.7.1` | set when tagged | `ghcr.io/jongaydos/drone-unit-manager:3.7.1` (digest recorded after the tag build) | `--restart unless-stopped` |
| 3.7.0 | `v3.7.0` | 0c776f4 | `ghcr.io/jongaydos/drone-unit-manager:3.7.0` (digest recorded after the tag build) | `--restart unless-stopped` |
| 3.6.0 | `v3.6.0` | 0e7dd41 | `ghcr.io/jongaydos/drone-unit-manager@sha256:3bdf543fdb7096c7f1bd602bad6d453fa64f02fa234cd0958e2d70b38fb728ed` | `--restart unless-stopped` |
| 3.5.0 | `v3.5.0` | 8e7b98b | `ghcr.io/jongaydos/drone-unit-manager@sha256:1bfe877604c0f45708e4c6abce8bcb73945ad162cd5fb6e7d1e59441d18ef0bb` | `--restart unless-stopped` |
| 3.4.2 | `v3.4.2` | 5b15043 | `ghcr.io/jongaydos/drone-unit-manager@sha256:36c52e7b1d20c14a9cfe76e24631fada57282d8968fcc5d44a9909aed20a712b` | `--restart unless-stopped` |
| 3.4.1 | `v3.4.1` | 8b3caaf | `ghcr.io/jongaydos/drone-unit-manager@sha256:283a2bc634643221f3b2d98035cd100f82009435f8decfb6862b2e47901b76c5` | `--restart unless-stopped` |
| 3.0.17 (before the 3.x migrations) | `v3.0.17` | 42d83e9 | `ghcr.io/jongaydos/drone-unit-manager@sha256:264f129219b17672bea90b6b3f9e04182dc9979fc6c7a3e198762d97c3055eb5` | `--restart unless-stopped --user 99:100` |

A version's image tag (`:3.3.0`) exists only after its `vX.Y.Z` git tag is
pushed and the release build has finished. Check it on ghcr.io before changing
production's Repository; an Apply to a missing tag removes the running container
and then fails to pull.

## Roll back to 4.0.0 (from 4.1.0)

4.1.0 adds five migrations (0024 to 0028). 4.0.0 cannot undo them, so run
the downgrade inside 4.1.0, before switching the image back.

1. Take a backup in the app (Settings, General, Backup & Restore, Export
   Backup, then Download), and copy the data folder as well. A 4.1.0 backup
   restores only on 4.1.0 or later.
2. With the 4.1.0 image still running, step the schema back to 4.0.0's last
   revision in one command:

        docker exec -w /app <container> alembic downgrade 0023_flight_soft_delete

3. Check it reported each step, newest first, ending with
   `Running downgrade 0024_repair_id_counters -> 0023_flight_soft_delete`.
4. Switch the image to 4.0.0 (its row in the table above) and start it. Check
   that Settings, General shows "Drone Unit Manager 4.0.0" at the bottom.

What each downgrade does:

- **0028 (API key permissions)** rebuilds each key's read-only switch and
  areas from its permissions. A key with any permission in an area gets the
  whole area back, which can be more than it had in 4.1.0. A key with only
  sensitive areas or operating authorities reaches nothing. Review every key
  on Settings, API Tokens after the switch, and revoke what is too wide.
- **0027 (three themes)** changes nothing. 4.0.0 shows its default theme to
  accounts on White Sandstone.
- **0026 (flight plan times in UTC)** converts plan times back to the unit's
  local time, using the display time zone in Settings. Do not change that
  time zone between the upgrade and the downgrade.
- **0025 (unique email addresses)** drops the unique index. Addresses stay
  as they are.
- **0024 (id counter repair)** changes nothing; the repaired counters are
  correct for 4.0.0 too.

The `backups/exports` folder 4.1.0 makes in the data folder can be deleted.

## Roll production back to 3.7.2 (from 4.0.0)

4.0.0 adds five migrations (0019 to 0023) and moves every install behind
Caddy. An older image cannot undo the migrations, so run each downgrade
inside 4.0.0, newest first, before switching back. The 3.7.2 image was built
before the repository move: use the image in its row of the table above
(there is no `ghcr.io/pineops` 3.7.2).

In order. Every step that uses the app comes before the first downgrade:
from the 0022 downgrade on, 4.0.0 can no longer save anything (the audit log
it writes with every change has lost a column it expects), so a backup, a
setting or a flight can no longer be changed in the app.

1. Take a backup in the app (Settings, General, Backup & Restore, Export
   Backup), and copy the data folder as well. A 4.0.0 backup can only be
   restored by 4.0.0; if 3.7.2 may need to restore one, decrypt it first (see
   "Backups" under migration 0021).
2. Open Settings, General as an admin. If it warns "SECRETS_KEY does not open
   these settings", open Integrations and enter each setting it names again
   (the SMTP password, the Skydio API token or token id), and save. The 0021
   downgrade stops on a setting the key does not open.
3. In Flights, Deleted, restore or purge every flight listed (step 1 of the
   0023 section).
4. If 3.7.2 is to run the old way, as one container publishing its own port,
   follow "Go back to the single-container layout" below. It changes neither
   the version nor the data.
5. Run the migration steps below in this order: 0023, 0022, 0021, 0020, 0019.
   Each section ends by pointing to the next. Use the same `SECRETS_KEY` the
   container runs with.
6. The last step of 0019 switches the image to 3.7.2 (its row in the table
   above). Check that Settings, General shows the admin "Drone Unit Manager
   3.7.2" at the bottom.

### Go back to the single-container layout

4.0.0 moves every install behind Caddy (`docs/upgrading.md`, "4.0.0: moving
behind Caddy"). Going back to one container that publishes its own port
changes neither the version nor the data, and needs no migration step. Do it
before a version rollback to 3.7.2 if the older release is to run the old way.

**Docker Compose.**

1. Put back the `docker-compose.yml` from before the move (from git, or the
   3.7.2 release): one `drone-unit-manager` service with
   `ports: - "${PORT:-3014}:8000"` and the same `dum-data` volume.
2. In `.env`, set `PORT=3014` and `TRUSTED_PROXIES` back to your tunnel's
   address, if any. `SITE_DOMAIN` and the `CADDY_*` and `EDGE_*` settings
   can stay; nothing reads them then. In `docker-compose.override.yml`, if
   you have one, remove the `caddy:` part (the old file has no such service)
   and keep a `./data` volume override for `drone-unit-manager`.
   If people reach the app by its address on a closed network
   (`PUBLIC_ORIGIN=http://<host>`), set `PUBLIC_ORIGIN` to the address they
   will now type, `http://<host>:3014`: 4.0.0 refuses sign-ins from any other
   address. A tunnel or HTTPS address stays as it is.
3. `docker compose up -d --remove-orphans`. The app is recreated with its
   port, and the Caddy container is removed. Run it from the same folder, so
   the `dum-data` volume is the same.
4. Point the tunnel back at port 3014.
5. The `caddy-data` and `caddy-config` volumes and the `edge` network
   are left; remove them once you are sure
   (`docker volume rm <folder>_caddy-data <folder>_caddy-config`).

**Unraid.**

1. Stop and remove the Caddy container (`dum-caddy`).
2. Edit the Drone Unit Manager container: Network Type back to `bridge`, add
   the Web UI Port mapping back (3014 to 8000), and set Trusted Proxies back to
   the tunnel's address. On a closed network reached by address, set Public
   Origin to `http://<host>:3014` too. Apply.
3. Point the tunnel back at port 3014.
4. `docker network rm dum-edge` once nothing uses it.

The app starts with the same data either way. With a changed `PUBLIC_ORIGIN` on
plain http, the sign-in cookie's name changes with the port, so everyone signs
in again. With Trusted Proxies set to `172.17.0.1`, 4.0.0 logs a startup
warning; that is expected in this layout.

### Roll back a release with migration 0023 (flight soft delete)

Migration 0023 adds `deleted_at` and `deleted_by_id` to `flights`. A deleted
flight keeps its row until an admin purges it. The older release does not know
the columns, so a flight still marked deleted would come back as live there,
in every list, total and report.

1. In the new release, before any downgrade, open Flights, then Deleted, and
   restore or purge every flight listed. Purge refuses a flight linked to a
   photo on legal hold: restore that one, or release the hold first. The list
   must be empty.
2. With the new image still running, step the schema back one revision:

        docker exec -w /app <container> alembic downgrade 0022_audit_append_only

3. Check it reported
   `Running downgrade 0023_flight_soft_delete -> 0022_audit_append_only`.
4. Continue with "Roll back a release with migration 0022".

The downgrade drops both columns. Telemetry, photo, media and incident links
are untouched.

### Roll back a release with migration 0022 (append-only audit log)

Migration 0022 adds the `sealed` column, an index and two triggers to
`audit_logs`. Run the downgrade inside the new image:

1. With the new image still running, step the schema back one revision:

        docker exec -w /app <container> alembic downgrade 0021_encrypt_secret_settings

2. Check it reported
   `Running downgrade 0022_audit_append_only -> 0021_encrypt_secret_settings`.
3. Continue with "Roll back a release with migration 0021".

The downgrade loses nothing but the protection: every audit entry stays.

### Roll back a release with migration 0021 (encrypted secret settings)

Migration 0021 encrypts the SMTP password and the Skydio token with
`SECRETS_KEY`. Its downgrade puts them back in plain text, so it needs the
same `SECRETS_KEY` the container is running with. Run it inside the new
image, after the 0022 steps:

1. With the new image still running, step the schema back one revision:

        docker exec -w /app <container> alembic downgrade 0020_sign_in

2. Check it reported `Running downgrade 0021_encrypt_secret_settings -> 0020_sign_in`.
   If it stopped naming a setting the key does not open, nothing changed. The
   app cannot save the setting at this point (see "Roll production back to
   3.7.2", above), so bring the schema back to 4.0.0 first:

        docker exec -w /app <container> alembic upgrade head

   It re-applies 0022 and 0023; no flight is marked deleted. In the app, enter
   the named setting again in Integrations and save, check that Settings,
   General no longer warns about it, and start again at the 0023 section.
   Restarting the container (to change `SECRETS_KEY`, say) also brings the
   schema back to 4.0.0, as 4.0.0 migrates on start.
3. Continue with "Roll back a release with migration 0020".

Backups: 3.7.2 cannot open the encrypted `.zip.age` backups 4.0.0 writes.
Before rolling back, decrypt the newest one on the computer that holds the
backup secret key (`age -d -i dum-backup-key.txt -o backup.zip backup.zip.age`)
if 3.7.2 will need to restore it, and treat the decrypted `.zip` as carefully
as the database. Unencrypted `.zip` backups from before the upgrade restore in
3.7.2 as before. A 4.0.0 backup also holds the SMTP password and the Skydio
API token and token id encrypted under `SECRETS_KEY`, which `age -d` does not
undo and 3.7.2 cannot read: after restoring one in 3.7.2, enter those settings
again in Integrations (email and Skydio sync fail until then). The restore
snapshots in `/app/data/backups/restore-snapshots` can be left in place.

### Roll back a release with migration 0020 (sign-in codes and limits)

Migration 0020 adds the sign-in tables (`auth_throttle`, `ip_blocks`,
`trusted_addresses`, `email_codes`, `trusted_devices`, `email_changes`,
`password_resets`, `sign_in_links`, `rate_limits`), six columns on `users`
(`email_confirmed_at`, `last_sign_in_at`, `password_set_at`, `locked_at`,
`code_forced_at`, `lock_reason`) and `notification_preferences.email_override_confirmed_at`.
Run the downgrade inside the new image:

1. With the new image still running, step the schema back one revision:

        docker exec -w /app <container> alembic downgrade 0019_sessions

2. Check it reported `Running downgrade 0020_sign_in -> 0019_sessions`.
3. Continue with "Roll back a release with migration 0019 (sessions)".

The downgrade loses: waiting codes, reset links and address confirmations,
trusted devices, address blocks, trusted addresses, every "confirmed" mark on
an email address, the last sign-in times, any dormant lock and any account
marked to need the code after many wrong passwords. Email
addresses themselves stay. Address changes waiting for their link are lost;
the account keeps its current address.

### Roll back a release with migration 0019 (sessions)

Migration 0019 creates the `sessions` table. Run the downgrade inside the new
image before switching back:

1. With the new image still running, step the schema back one revision:

        docker exec -w /app <container> alembic downgrade 0018_rolling_requirements

2. Check it reported `Running downgrade 0019_sessions -> 0018_rolling_requirements`.
3. Set the Repository to the 3.7.2 image (its row in the table above) and
   Apply. The data folder and Extra Parameters stay as they are.
   `PUBLIC_ORIGIN` and `SECRETS_KEY` can stay; the older release ignores
   them.

The downgrade drops the `sessions` table and adds one to every account's
`users.token_version`, the column the older release checks in its login
tokens. A login token issued before the upgrade is therefore refused, even if
it has not run out, so everyone signs in again on the older release. No other
data changes. API tokens do not use that column and keep working on both,
except that a token revoked in 4.0.0 stays revoked.

## Roll production back to 3.7.1 (from 3.7.2)

3.7.2 adds no migration. Set the Repository to
`ghcr.io/jongaydos/drone-unit-manager:3.7.1` and apply. 3.7.1's public
`/api/health` reports the version again, so check it says 3.7.1.

## Roll production back to 3.6.0 (from 3.7.1 or 3.7.0)

3.7.1 adds no migration, so rolling back from 3.7.1 is the same as from 3.7.0.
3.7.0 was tagged but never ran in production; production upgrades from 3.6.0
straight to 3.7.1. Every step below applies inside 3.7.1.

3.7.0 adds migration 0018. It drops the currency tables with their rows and
adds the rolling requirement tables, the per-user layouts and the aircraft
hourly operating cost. An older image cannot undo it, so run the downgrade
inside 3.7.1 (or 3.7.0) before switching back:

1. Take an in-app backup and copy the data folder. The downgrade deletes every
   rolling requirement lapse and excusal, every saved dashboard and analytics
   layout and every hourly operating cost.
2. With 3.7.1 still running, step the schema back one revision:

        docker exec -w /app <container> alembic downgrade 0017_flight_requirements

3. Check it reported `Running downgrade 0018_rolling_requirements -> 0017_flight_requirements`.
4. Remove the rolling requirements and rolling templates, which 3.6.0 cannot
   read (the requirements' pilots, models and purposes go with them):

        docker exec -w /app <container> python -c "from sqlalchemy import text; from app.database import engine; c = engine.connect(); n = c.execute(text(\"DELETE FROM flight_requirements WHERE period_type = 'rolling'\")).rowcount; t = c.execute(text(\"DELETE FROM flight_requirement_templates WHERE json_extract(settings, '$.period_type') = 'rolling'\")).rowcount; c.commit(); print(n, 'requirements and', t, 'templates removed')"

5. Set the Repository to `ghcr.io/jongaydos/drone-unit-manager:3.6.0` and Apply.
   The data folder and Extra Parameters stay as they are.

The downgrade recreates the currency tables empty: currency rules dropped by
the upgrade do not come back. If you need them, restore the backup made before
the upgrade to 3.7.1 (anything recorded since is lost), or recreate the rules
by hand in 3.6.0. Distances, landing locations and landing times filled in by
the 3.7 upgrade stay. To return to 3.7.1, run it again; it applies the migration on start.

## Roll production back to 3.5.0 (from 3.6.0)

Step back to 3.6.0 first (above).

3.6.0 adds two migrations. 0016 moves each currency rule's vehicle model into a
list (`currency_rule_models`); 0017 adds the Flight Requirements tables. An
older image cannot undo them, so run the downgrade inside 3.6.0 before
switching back:

1. Take an in-app backup and copy the data folder. The downgrade deletes every
   flight requirement, its saved results and templates, and a currency rule
   with several models keeps only the first one (alphabetically).
2. With 3.6.0 still running, step the schema back two revisions:

        docker exec -w /app <container> alembic downgrade 0015_drop_geofences

3. Check it reported `Running downgrade 0017_flight_requirements -> 0016_currency_rule_models`
   and `Running downgrade 0016_currency_rule_models -> 0015_drop_geofences`.
4. Set the Repository to `ghcr.io/jongaydos/drone-unit-manager:3.5.0` and Apply.
   The data folder and Extra Parameters stay as they are.

On 3.5.0, restore only a backup made before the upgrade to 3.6.0: a later
backup brings currency rules back with their old single model. To return to
3.6.0, run it again; it applies both migrations on start.

## Roll production back to 3.4.2 (from 3.5.0)

Step back to 3.5.0 first (above).

3.5.0 adds two migrations. 0014 rebuilds every table with AUTOINCREMENT ids
(rows, ids, indexes and foreign keys are copied as they are). 0015 drops the
geofences table; its downgrade recreates the table empty, so any geofence rows
are gone either way. An older image cannot undo them, so run the downgrade
inside 3.5.0 before switching back:

1. Copy the data folder first. A backup exported from 3.5.0 holds password
   hashes, API tokens and integration secrets, so keep it like a password.
2. With 3.5.0 still running, step the schema back two revisions:

        docker exec -w /app <container> alembic downgrade 0013_clean_flight_battery_serials

3. Check it reported `Running downgrade 0015_drop_geofences -> 0014_autoincrement_ids`
   and `Running downgrade 0014_autoincrement_ids -> 0013_clean_flight_battery_serials`.
4. Set the Repository to `ghcr.io/jongaydos/drone-unit-manager:3.4.2` and Apply.
   The data folder and Extra Parameters stay as they are.

After the downgrade, ids can be reused again (the 3.4.2 behaviour). To return to
3.5.0 later, run it again; it applies both migrations on start.

## Roll production back to 3.4.1

Step back to 3.4.2 first (above).

3.4.2 has no migration. Set the Repository to
`ghcr.io/jongaydos/drone-unit-manager:3.4.1` and Apply.

## Roll production back to 3.4.0

The 3.4.0 image is
`ghcr.io/jongaydos/drone-unit-manager@sha256:215ed55ac7f3925bd6293cb91b250ae97b30970062107deb4ac978ec5eb2f1a0`.

3.4.1 adds migration 0013, which only removes a leading dash from stored flight
battery serials. Its downgrade changes nothing, and 3.4.0 reads the cleaned
values as they are, so no data step is needed:

1. Optionally step the schema back so the migration history matches:

        docker exec -w /app <container> alembic downgrade 0012_audit_identity

2. Set the Repository to `ghcr.io/jongaydos/drone-unit-manager:3.4.0` and Apply.

## Roll production back to 3.3.0

Step back to 3.4.0 first, then use the migration 0012 steps under "Roll back a release with migration 0012" below.

## Roll production back to 3.2.3

Step back to 3.3.0 first (its image is
`ghcr.io/jongaydos/drone-unit-manager@sha256:d65a9f731f24ec1b78ce8e75558db151a471d194f0da279c054fc71064dda1ec`), then use the migration 0011 steps under "Roll back a
release with migration 0011" below. The 3.2.3 image is
`ghcr.io/jongaydos/drone-unit-manager@sha256:7fb2fb7ca266a916779b301bbe2733fb3e966a36297371cfe4f85911af779aca`.

## Roll production back to 3.0.17

The 3.1.x migrations (0006 to 0010) change the database and cannot be undone by
an older image, so a rollback needs the data folder copied before the upgrade
(`/mnt/user/appdata/drone-unit-manager.pre-3.2.0`), not just the old image.

1. Stop the container.
2. Swap the data folders:

        mv /mnt/user/appdata/drone-unit-manager /mnt/user/appdata/drone-unit-manager.failed-3.2.0
        mv /mnt/user/appdata/drone-unit-manager.pre-3.2.0 /mnt/user/appdata/drone-unit-manager

3. Set the Repository to `ghcr.io/jongaydos/drone-unit-manager:3.0.17`.
4. Put `--user 99:100` back in Extra Parameters. 3.0.17 runs as uid 1000 and
   cannot write the 99:100-owned folder without it.
5. Start the container and check `/api/health` reports 3.0.17.

Anything recorded in production after the upgrade is in the `failed-3.2.0`
folder, not in the restored copy.

## Roll back a release with migration 0011 (role permissions)

3.3.0 is the first release with this migration, so its rollback target is 3.2.3.

Migration 0011 creates `role_permissions` and adds `documents.uploaded_by_id`.
An older image cannot undo it, so run the downgrade inside the new image
before switching back to the older one:

1. In the app, take a backup first (Settings, General, Backup & Restore,
   Export Backup), and copy the data folder as well.
2. With the new image still running, step the schema back one revision:

        docker exec -w /app <container> alembic downgrade 0010_local_dates_for_spreadsheet_imports

3. Check it reported `Running downgrade 0011_role_permissions -> 0010_local_dates_for_spreadsheet_imports`.
4. Set the Repository to the older tag (`ghcr.io/jongaydos/drone-unit-manager:3.2.3`) and Apply. The data folder and Extra
   Parameters stay as they are.

The downgrade drops the `role_permissions` table and the
`documents.uploaded_by_id` column. Every admin change to role permissions and
the recorded uploader of each document are lost, and the older release goes back
to its fixed role rules. To return to the new release later, run it again; it
applies the migration on start and the permission grid starts at the defaults.

## Roll back a release with migration 0012 (audit log identity)

Migration 0012 adds `audit_logs.user_username` and `audit_logs.imported`. An
older image cannot undo it, so run the downgrade inside the new image before
switching back. If the release you are leaving also carries migration 0011,
step back past both by following the 0011 section afterwards.

1. In the app, take a backup first (Settings, General, Backup & Restore,
   Export Backup), and copy the data folder as well.
2. With the new image still running, step the schema back one revision:

        docker exec -w /app <container> alembic downgrade 0011_role_permissions

3. Check it reported `Running downgrade 0012_audit_identity -> 0011_role_permissions`.
4. Set the Repository to the previous tag and Apply. The data folder and Extra
   Parameters stay as they are.

The downgrade drops the two columns and the index on entry dates. Audit entries stay, but the recorded
login name of who made each change and the marker for entries that came from a
restored backup are lost. To return to the new release later, run it again; it
applies the migration on start, and older entries have no login name.

## Roll the code back

    git revert <commit>
    git push

CI rebuilds and republishes `:main`. Production moves only when its tag is changed.

## Earlier baseline

Known-good state before the SonarCloud cleanup: tag `known-good-2026-09-05`,
commit 511d30a, image
`ghcr.io/jongaydos/drone-unit-manager@sha256:a53b0c03f826a7a1f048a0295c0497318abc0ef89e542ed821053cde7c62ff0a`.
