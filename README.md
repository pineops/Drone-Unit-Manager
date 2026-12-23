# Drone Unit Manager

A self-hosted drone fleet management platform for law enforcement, public safety, and enterprise drone programs. Track flights, pilots, certifications, equipment, maintenance, compliance, and more from a single application.

## Overview

Drone Unit Manager replaces spreadsheets, AirData subscriptions, and scattered documentation with a unified platform that your organization owns and controls. Import flight data from Skydio's Cloud API, Airdata.com exports, DJI flight logs, Excel spreadsheets, and more. Manage pilot certifications and flight requirements, track equipment maintenance, generate compliance reports, and monitor fleet health — all from a modern web interface accessible on desktop and mobile.

The application is one Docker image that runs behind a Caddy reverse proxy (two containers, started together by Docker Compose), with no other service to run: no separate database server. Your data stays on your infrastructure.

## Features

### Fleet Management
- Vehicle, battery, controller, sensor, and attachment tracking
- Equipment check-in/check-out with chain of custody (audit-logged with both the entering user and the receiving pilot), with a dedicated Checkouts page listing active and returned records
- Component-level tracking (propellers, gimbals, cameras) with flight hours and warranty
- FAA registration tracking with 2-year renewal calculation and history
- Equipment merge for deduplicating batteries, sensors, and attachments
- Pilot merge for consolidating duplicate pilot records from imports
- Battery health trending with historical readings chart
- Smart equipment dropdowns — type to search or auto-create new Fleet records

### Flight Tracking and Telemetry
- Import flights from Skydio Cloud API, Airdata.com (CSV/JSON/ZIP), DJI .txt, Litchi CSV, Parrot/ANAFI GUTMA JSON, or Excel
- Multi-file import with progress tracking and automatic deduplication
- GPS flight path visualization on interactive maps
- Altitude, speed, and battery telemetry charts
- GPX and KML export for Google Earth and GPS devices
- AGL altitude calculation from GPS data with bucket-averaged smoothing
- Per-flight detail with equipment linkage (battery, sensor, attachments, carrier)
- Automatic pilot matching via email cross-reference
- Reverse geocoding for takeoff and landing addresses
- Flight distance and landing location worked out from GPS telemetry
- Telemetry sync toggle for supervisors
- Smart auto-tagging (Night Flight, High Speed, Low Battery, etc.)

### Pilot Management
- Pilot profiles with contact info, badge numbers, photos
- Certification matrix with customizable cert types and status labels
- Flight Requirements: periodic targets (month, quarter, fiscal year, custom ranges and more) and rolling windows (the last N days, weeks or months), with excusals, lapse history, reminder and miss or lapse emails, and points in the compliance score
- Performance analytics (flights by month, purpose, training hours)
- Document attachments per pilot

### Mission and Training Logs
- Mission Log for non-flight missions and operations (reason, location, case number, man-hours)
- Training Log for training events (training type, instructor, man-hours)
- Multiple pilots per entry, each with a role (PIC, Observer, Spotter, etc.) and hours
- Per-pilot and per-vehicle cross-reference links, CSV export, and import

### Unit Calendar
- Single FullCalendar view aggregating flights (per-day counts), missions, training, maintenance-due dates, and certification expirations
- Manual events and leave entries — any user can add their own; supervisors and admins can edit any
- Category show/hide toggles and Month, Week, and List views

### Drone Locations
- Dashboard Locations tile showing each active drone's last-known location
- Location is the more recent of an active equipment checkout (with a pilot) or a manually set location
- Set a drone to a named place or a pilot from the dashboard
- Admin-configurable list of named places (drone_location_places)

### Pre-Flight Operations
- Live weather briefing with GO/CAUTION/NO-GO advisory
- METAR, TAF, and hyperlocal weather from GPS coordinates
- Configurable weather thresholds per organization
- Organization Default Location pre-populates Weather, Airspace, and the dashboard weather tile (falls back to the White House when unset)
- Flight plan submission and supervisor approval workflow
- Customizable pre-flight checklist templates

### Compliance and Reporting
- Compliance dashboard with 0-100 score
- Expired certifications, registrations, and overdue maintenance tracking
- PDF reports with organization logo and charts
- Report types: Flight Summary, Pilot Hours, Equipment Utilization, Pilot Activity Summary, Annual Unit Report (multi-section state-of-the-unit briefing), Per-Pilot Annual Review (one PDF per pilot, bundled as zip), Pilot Certifications, Battery Status, Maintenance History
- Saved filter presets, search filter on pilot/vehicle pickers, and date-range preset chips
- CSV export on every page

### Maintenance
- Manual maintenance records with history
- Recurring schedule system (monthly, quarterly, yearly)
- Automatic alerts when maintenance is due
- Linked to specific vehicles, batteries, controllers, or organization-wide

### Activity Reports
- Incident reporting (crashes, near-misses, equipment failures)
- Success tracking (missing persons found, suspects located, evidence collected)
- Severity levels, resolution workflow, corrective actions
- Linked to flights, pilots, and vehicles

### Photo Gallery and Document Storage
- Photo uploads with date grouping and lightbox viewer
- Batch upload support
- Folder-based document storage with system folders
- Documents auto-filed from certifications, maintenance, and profiles

### Analytics
- Interactive Power BI-style cross-filtering
- Click any chart element to filter all other charts
- Flights by pilot, year, purpose, and vehicle
- Flight locations map

### Live Airspace (ADS-B)
- Real-time nearby aircraft map using airplanes.live ADS-B data
- Click-to-set location with configurable search radius (25-200 miles)
- Aircraft color-coded by altitude band with auto-refresh
- Clickable aircraft markers showing callsign, altitude, speed, heading, squawk

### Email Notifications
- Daily/weekly email digest with actionable items
- Configurable SMTP server with test email
- Per-user notification preferences (categories, frequency, send time)
- Digest includes: pending approvals, expiring certs, overdue maintenance, recent incidents

### Cross-Reference Navigation
- Every pilot, vehicle, battery, sensor, attachment, purpose code, and flight ID is a clickable link
- Navigate between related records with a single click
- Purpose codes link to filtered flight views
- Consistent orange link styling throughout the app
- Command palette (Ctrl/Cmd+K) for global search across pages, pilots, vehicles, and flights, with type-filter chips and recent jumps

### API Integrations
- Skydio Cloud API (flights, vehicles, batteries, controllers, telemetry, users)
- Multi-platform provider architecture (provider_serial, data_source, extra_data)
- Airdata.com import (CSV with 52 fields, JSON, bulk ZIP)
- DJI Go 4, Litchi, and generic CSV flight log import
- Drone-agnostic architecture for future integrations (DJI, BRINC, Parrot, Autel)
- Automatic and manual sync with intelligent deduplication
- Bulk telemetry fetching
- Persistent sync-status panel (current state, last/next sync, last-run counts, and a green/amber/red status dot including failures)
- Disconnect button to clear the stored provider token

### Security and Access Control
- Four roles: Admin, Supervisor, Pilot, Viewer
- Configurable role permissions: an admin sets what Supervisors, Pilots and Viewers can do from one grid in Settings (Yes/No, or None/Own/All for records with an owner), enforced by the backend on every request; viewers can never change unit data
- First-run setup wizard (no default credentials)
- Login rate limiting
- Request body limit of 1 MB on ordinary routes, with larger limits only for uploads and backups, and Excel import limits of 100,000 rows and 512 MB unpacked
- Activity audit log that records every change to unit data automatically, with the login name and full old and new values, plus summary entries for imports, syncs and scheduled jobs
- Path traversal prevention on document uploads (entity_type allowlist + filename sanitization + realpath check) and backup ZIP extraction (zip-slip rejection)
- Server-side sessions in an HttpOnly, SameSite=Lax cookie (`__Host-` prefixed and Secure on https), ended by the server after the idle limit, after 12 hours, on sign-out, and when a password, role, email or active status changes
- Each user sees their signed-in devices and can sign out of any of them; admins can sign a user out everywhere
- Changes made with the session cookie must come from `PUBLIC_ORIGIN` (Origin or Sec-Fetch-Site check); API tokens are exempt
- Each API token has its own permissions from the role list, never above its owner's; users, sign-in security, settings and backups are separate opt-ins, and no token can manage tokens
- Deactivating or demoting an admin, or resetting their password, revokes their API tokens, and a token works only while its owner is an active admin; releasing a legal hold and purging need a signed-in admin
- Legal hold release is admin only and needs a reason, kept in the audit log
- Deleted flights move to a Deleted view to restore; only an admin purges, and never while linked evidence is on legal hold
- One Settings switch per outside service that receives a location (address lookup, map backgrounds, aviation weather, forecast weather, ADS-B)
- Photos and files are served to the session cookie with the same permission checks as the rest of the API
- Password policy enforcement (12+ characters, uppercase, number)
- File type whitelist validation on all uploads
- CORS restricted to specific methods and headers
- Request ID tracking (X-Request-ID header)
- Settings access control: non-admin users only see non-sensitive keys (org name/logo, sidebar, weather defaults). SMTP and integration secrets are admin-only and render as a presence marker even to admins.
- Linking and unlinking photos to flights and incidents follows the role permission grid (custody permission; Supervisor and Admin by default); pilots and viewers can view linked photos but not attach or detach them by default
- Backup import requires an admin session once any user exists, or a one-time install token (printed to container logs) on a fresh install

## Quick Start

Every install runs [Caddy](https://caddyserver.com) in front of the app as its reverse proxy, and the app publishes no port of its own. [docs/self-hosting.md](docs/self-hosting.md) is the step-by-step guide: the three HTTPS modes (a domain of its own, HTTPS from a tunnel or load balancer, a closed local network), backups, updates, restore, and Unraid.

### Docker Compose

```bash
cp .env.example .env    # set SITE_DOMAIN, PUBLIC_ORIGIN and SECRETS_KEY
chmod 600 .env
docker compose up -d
```

Open `PUBLIC_ORIGIN` and complete the setup wizard. `docker-compose.yml` starts Caddy (ports 80 and 443) and the app on a private network of their own.

### Upgrading

Use `sudo scripts/update.sh` (it runs as root only): it takes an encrypted backup first, pulls the new image, pins it by digest and restarts, and `scripts/revert.sh` undoes it (docs/self-hosting.md, "Updates"). Upgrading from a single container that published port 3014: see "4.0.0: moving behind Caddy" in [docs/upgrading.md](docs/upgrading.md).

The database schema is managed by Alembic. On startup the container runs `alembic upgrade head`, so any pending schema migrations apply automatically against your existing data volume. No manual schema steps are required. Back up the data directory before a major upgrade as a precaution.

### Unraid

1. Add container from the Community Applications template, or manually:
   - Repository: `ghcr.io/pineops/drone-unit-manager:latest`
   - Path: /mnt/user/appdata/drone-unit-manager -> /app/data
2. Add a Caddy container and a custom network beside it, as in "Unraid" in [docs/self-hosting.md](docs/self-hosting.md)
3. Start the app container, then Caddy, open `PUBLIC_ORIGIN` and complete setup

## Configuration

### Environment Variables

| Variable | Default | Description |
|----------|---------|-------------|
| `PORT` | `8000` | Internal server port |
| `PUBLIC_ORIGIN` | none (required) | The address people type to reach the app, scheme and host only (for example `https://dum.example.gov`). The app will not start without it. With `https://` the sign-in cookie is `__Host-dum_session` and Secure; with `http://` it is `dum_session_<port>` (for example `dum_session_3014`, or `dum_session_80` with no port) without Secure, and the app logs a warning. The port keeps two plain-http instances on one host, such as production and staging, from signing each other out. Changes made with the cookie must come from this origin. |
| `SECRET_KEY` | Auto-generated, persisted to `data/.secret_key` | Signing key for internal values. Sign-ins are server-side sessions and do not use it. |
| `TZ` | `UTC` | Timezone |
| `TRUSTED_PROXIES` | none (Compose: `CADDY_IP`/32) | Addresses or CIDR ranges whose forwarding headers are believed: Caddy's fixed address alone. The app logs a warning at startup when it covers Docker's default bridge gateway (`172.17.0.1`), a private range wider than a /24, or a private range holding its own gateway. |
| `CORS_ORIGINS` | none | Extra browser origins allowed to call the API, as a JSON list (for example `["http://localhost:5173"]`). Not needed in production, where the app serves its own pages, or in development through the Vite dev server, which proxies `/api` to the backend on port 8000. Set it only when a page on another origin calls the API directly, and then only API-token callers benefit: a change made with the sign-in cookie from any origin other than `PUBLIC_ORIGIN` is refused. |

### First-Run Setup

On first launch with an empty database, the application displays a setup wizard. There are three steps:

1. **Organization** — Org name, your name, email.
2. **Admin Account** — Username + password (12+ chars, 1 uppercase, 1 number).
3. **Optional Setup** — Upload an organization logo, configure the Skydio Cloud API integration, configure SMTP for email digests, and/or import existing flight logs (DJI, Litchi, Airdata, Parrot, Skydio formats — auto-detected). Each section is independently skippable and can be set up later from **Settings**.

No default credentials exist. The first account created becomes the admin.

Alternatively, restore an encrypted backup (`.zip.age`) on the setup screen, with its age secret key and the install token printed to the container logs at first boot (see "Backup and Restore" below).

### Recommended Getting Started Workflow

Follow these steps in order for the best experience:

1. **Initial Setup** — Complete the setup wizard to create your admin account and organization
2. **Import Excel Data** — If you have existing flight data in Excel spreadsheets, import them first via Settings > Integrations > Flight Log Import. This creates your pilots, vehicles, and flight history in one step. You can also import Airdata CSV/JSON/ZIP or DJI .txt files at this stage.
3. **Set Up Pilot Profiles** — Go to the Pilots page and add email addresses to each pilot. This is critical for API sync matching — the system matches API pilots to local profiles by email address.
4. **Connect Skydio API** — Now go to Settings > Integrations > Skydio, enter your API credentials, and sync. Because pilots already have email addresses, the sync will automatically match Skydio users to your pilots.
5. **Sync Telemetry** — After the initial sync, click "Sync Telemetry (10)" repeatedly to backfill GPS/altitude data for your flights. Each click fetches data for 10 flights.
6. **Configure Settings** — Set up weather thresholds, certification types, sidebar layout, email notifications, and any other preferences.

### Skydio API Integration

1. Log into Skydio Cloud at cloud.skydio.com
2. Go to Settings > Integrations > API Tokens
3. Create a token with read access to: Flights, Flight Telemetry, Vehicles, Batteries, Controllers, Users, Attachments, Sensor Packages
4. In Drone Unit Manager, go to Settings > Integrations tab > Skydio
5. Enter the API Token and Token ID
6. Click Test Connection, then Sync Now

The sync buttons:
- **Sync Now** — Fetches new flights since last sync, plus telemetry for up to 10 flights
- **Full Sync** — Fetches all flights, cleans up empty records, plus telemetry
- **Sync Telemetry (10)** — Fetches GPS/altitude telemetry data for 10 flights that don't have it yet. Click repeatedly to backfill all flights.

For automatic pilot matching, ensure each pilot's profile has their Skydio account email address before syncing.

### Excel Import

The application imports flight data from Excel spreadsheets (.xlsx). Use the Flight Log Import section in Settings > Integrations with Auto-detect format selected.

A sheet named "Skydio" should contain these columns:

```
Flight ID, Vehicle, Pilot, Local Takeoff Time, Takeoff, Takeoff Address,
Takeoff Latitude, Takeoff Longitude, Land, Duration (seconds), Battery,
Sensor Package, Attachment (TOP), Attachment (BOTTOM), Attachment (LEFT),
Attachment (RIGHT), Carrier(s), Purpose
```

An optional "Pilot Info" sheet imports pilot profiles and certification data. The import automatically creates pilots and vehicles that don't exist yet.

### Airdata Import

Import flights from Airdata.com in multiple formats:

- **Airdata CSV**: Single-flight export with 52 data columns (altitude, gimbal, RC inputs, battery temperature, flight mode)
- **Airdata JSON**: Single-flight JSON export with channel-based telemetry
- **Airdata ZIP**: Bulk export of all flights (ZIP of JSON files)

Upload via Settings > Integrations tab > Flight Log Import. Select multiple files at once using Ctrl+click. Existing flights are automatically deduplicated by flight ID.

### DJI and Litchi Import

Import flight logs from DJI Go 4 (.txt files) or Litchi (.csv files). The application auto-detects the format and extracts telemetry data including GPS path, altitude, speed, and battery.

## Architecture

- **Backend:** Python 3.12, FastAPI, SQLAlchemy, SQLite
- **Frontend:** React 19, Vite, Tailwind CSS v4, Recharts, Leaflet.js
- **Database:** 37+ tables, 250+ API endpoints
- **Schema:** Managed by Alembic migrations (a baseline migration plus future revisions); `alembic upgrade head` runs automatically at startup
- **Telemetry:** Separate SQLite database for high-volume flight telemetry (created directly from its own metadata, not under Alembic)
- **Deployment:** One Docker image (multi-stage build), with Caddy in front as the reverse proxy

## API Documentation

Interactive API documentation (`/docs` for Swagger UI, `/redoc` for ReDoc, and the OpenAPI schema) is off by default, so a production instance does not publish its API surface. Set the environment variable `EXPOSE_API_DOCS=true` to turn it on, for example in development.

## Reverse Proxy

Caddy is the reverse proxy for every install (docs/self-hosting.md). By default the app identifies every client by the address it connects from and ignores `X-Forwarded-For` and `CF-Connecting-IP`. `TRUSTED_PROXIES` names Caddy's fixed address (in Compose, `CADDY_IP`, by default), so only Caddy can set the client address used for sign-in limits and the audit log. A tunnel or load balancer in front of Caddy goes in `CADDY_TRUSTED_PROXIES`, never in `TRUSTED_PROXIES`.

Set `PUBLIC_ORIGIN` to the https address the proxy serves (for example `https://dum.example.gov`), not the container's own address. Browsers send that address as the Origin of every change, and the app refuses changes made with the sign-in cookie from any other.

## Backup and Restore

The application has built-in backup with no container stop. A restore runs on the setup screen of a fresh install, or with `scripts/restore.sh` on Docker Compose.

### Backup (in-app)

Go to **Settings → General → Backup & Restore** and click **Export Backup**. Choose whether to include telemetry (much larger). The server builds the backup in the background and the page shows its progress; leaving or refreshing the page does not stop it. When it is ready, click **Download**. Only the newest export is kept on the server, until the next export or a restart. The download is a ZIP containing every table as JSON plus all uploaded files, encrypted with [age](https://age-encryption.org) to the backup public key set on that page (`.zip.age`); Export Backup stays off until a key is set. Only the matching secret key, kept off the server, can open it.

The export is admin-only and audit-logged.

### Restore (fresh install)

On a fresh install, the **Restore from a backup instead?** option on the setup screen accepts an encrypted backup (`.zip.age`), its age secret key (`AGE-SECRET-KEY-1...`, used for that request only and never stored) and the one-time install token. The install token is generated at container startup when no users exist and is available in two places:

```bash
# Option 1: container logs
docker logs drone-unit-manager 2>&1 | grep -A1 "install token"

# Option 2: file in the data volume (openable in Notepad)
cat /path/to/data/install_token.txt
```

A backup holds everything, encrypted: password hashes, API tokens, and the SMTP password and Skydio token included. Anyone with the secret key can read it, so keep the key in a password manager, off the server. After a restore everyone signs in with their usual password, and the install token is retired. A backup made before passwords were included restores with blank passwords; the setup screen then reopens in recovery mode to reactivate an administrator with the install token.

### Restore (existing install)

Once any user exists, the setup screen no longer offers a restore, Settings has none, and API tokens cannot restore. To restore over an install in use, keep the current data (set the data folder aside, or take a `scripts/backup.sh` backup), start the app on an empty data folder, and use the fresh-install flow above. On a Docker Compose install, a `scripts/backup.sh` backup (`.tar.age`) is restored with `scripts/restore.sh` instead. [docs/upgrading.md](docs/upgrading.md), "Restoring a backup", gives the exact steps for both. After any restore everyone signs in again: sessions, trusted devices, one-time links and waiting sign-in codes are cleared.

### Filesystem backup (fallback)

If you'd rather snapshot the data directory directly:

```bash
docker stop drone-unit-manager
cp /path/to/data/drone_unit_manager.db /path/to/backup/
cp /path/to/data/telemetry.db /path/to/backup/
cp -r /path/to/data/uploads /path/to/backup/
docker start drone-unit-manager
```

## License

MIT License. See [LICENSE](LICENSE) for details.
