# Drone Unit Manager v2.2.0 — Full Test Checklist (Fresh Install)

Test from a completely clean database. Check each item as you go.

---

## 1. First-Run Setup
- [ ] App loads at http://<server-address>:3014 — shows setup wizard (not login)
- [ ] Create admin account (username, password, display name, org name, email)
- [ ] Password policy enforced (12+ chars, uppercase, number)
- [ ] Auto-logged in after setup — redirected to dashboard
- [ ] Setup page blocked if visited again (already has users)
- [ ] Admin user auto-created as a pilot (linked pilot record)

## 2. Dashboard
- [ ] Dashboard loads with empty state (no flights, no alerts)
- [ ] Stats cards show zeros (flights, hours, vehicles, pilots)
- [ ] No errors in browser console
- [ ] Cert Expirations sidebar excludes inactive pilots

## 3. Settings — General
- [ ] Organization name displays correctly
- [ ] Theme switcher works (Dark, Light, Glass, Grafana)
- [ ] Settings save without errors
- [ ] Organization logo upload works
- [ ] Weather thresholds configurable (defaults load, can save custom values)
- [ ] Weather thresholds "Reset to Defaults" button works
- [ ] Sidebar config shows "Airspace" and "Activity Reports"

## 4. Settings — Users
- [ ] Create a second user (supervisor role)
- [ ] Create a third user (pilot role)
- [ ] User list shows all 3 users
- [ ] Edit user role/display name
- [ ] Reset user password (admin action)
- [ ] Disable/enable a user account

## 5. Settings — Integrations (Skydio)
- [ ] Enter Skydio API token and Token ID
- [ ] Test Connection — shows success with user info
- [ ] Sync Now — imports flights, vehicles, batteries, etc.
- [ ] Sync results display (flights imported, vehicles, equipment)

## 6. Pilots
- [ ] Add a pilot manually (name, badge, email, phone)
- [ ] Pilot appears in list
- [ ] Click pilot name — detail page loads
- [ ] Edit pilot details
- [ ] Link pilot to a user account
- [ ] Delete a pilot

## 7. Fleet — Vehicles
- [ ] Vehicles tab shows synced vehicles (or add manually)
- [ ] Click vehicle — detail page loads
- [ ] Vehicle stats display (hours, flights, registrations)
- [ ] Edit vehicle details (FAA Registration field removed — use detail page instead)
- [ ] FAA Registration section on detail page — add registration with auto +3 year expiry
- [ ] "Next Due" column shows days remaining from VehicleRegistration records
- [ ] FAA Reg column shows registration number from VehicleRegistration records

## 8. Fleet — Batteries
- [ ] Batteries tab shows synced batteries (or add manually)
- [ ] Click battery — detail page loads
- [ ] Add battery health reading
- [ ] Health trending chart displays
- [ ] Edit battery details

## 9. Fleet — Controllers, Sensors, Attachments, Docks
- [ ] Each tab displays items
- [ ] Can add new items manually
- [ ] Can edit/delete items
- [ ] Click item — detail page loads
- [ ] Each fleet item shows: flight history, maintenance, relevant stats

## 10. Fleet — Equipment Merge
- [ ] Select two duplicate items
- [ ] Merge completes without errors
- [ ] Merged item retains data from both

## 11. Flights
- [ ] Flight list shows synced flights
- [ ] Click a flight — detail page loads
- [ ] Flight map displays GPS path (if telemetry exists)
- [ ] Altitude/speed/battery charts render
- [ ] Edit flight details (purpose, case number, notes)
- [ ] Review status toggle works (needs_review -> reviewed)
- [ ] Cross-reference links work (pilot, vehicle, battery names are clickable)
- [ ] "No Purpose" filter option shows flights missing purpose codes

## 12. Flight Import — CSV
- [ ] Export flights to CSV
- [ ] Re-import the CSV — deduplication works (no double entries)

## 13. Flight Import — Excel / Airdata
- [ ] Import Excel spreadsheet with auto-detect — toast shows correct count (not 0)
- [ ] Import Airdata JSON file
- [ ] Import Airdata CSV file
- [ ] Import Airdata ZIP (multiple files)
- [ ] Multi-file select works
- [ ] Imported flights appear with correct data

## 14. Flight Plans
- [ ] Create a new flight plan
- [ ] Submit for approval
- [ ] Login as supervisor — approve/deny the plan
- [ ] Status updates correctly

## 15. Pre-Flight Checklists
- [ ] Create a checklist template
- [ ] Add checklist items
- [ ] Complete a checklist (check all items)
- [ ] View completed checklist history

## 16. Certifications
- [ ] Add a certification type (set renewal_period_months for expiring certs)
- [ ] Assign certification to a pilot
- [ ] Set expiration date
- [ ] Expiring cert shows warning
- [ ] Certification matrix displays correctly (renewed certs hidden)
- [ ] Renew a certification — click Renew button, enter new dates
- [ ] Renewal auto-calculates expiry from cert type renewal_period_months
- [ ] Renewal history shows in Edit modal
- [ ] Old cert status changes to "renewed" (indigo badge)

## 17. Maintenance
- [ ] Add a maintenance record
- [ ] Record appears in history
- [ ] Create a maintenance schedule (recurring)
- [ ] Overdue maintenance shows alert

## 18. Mission Logs
- [ ] Create a mission log entry
- [ ] Add pilots to the mission
- [ ] Link flights to the mission
- [ ] Mission list displays correctly

## 19. Training Logs
- [ ] Create a training log entry
- [ ] Add pilots/trainees
- [ ] Set outcome (pass/fail/in-progress)
- [ ] Training list displays correctly

## 20. Incidents
- [ ] Report a new incident
- [ ] Set severity and category
- [ ] Add resolution
- [ ] Incident list displays correctly

## 21. Weather Briefing
- [ ] Enter GPS coordinates (or click map)
- [ ] Weather loads — METAR, TAF, local weather
- [ ] GO/CAUTION/NO-GO advisory displays
- [ ] Forecast shows 12-hour outlook
- [ ] Custom thresholds apply correctly

## 22. ADS-B Airspace
- [ ] Map loads with location
- [ ] Nearby aircraft display (if any in range)
- [ ] Click aircraft — shows details
- [ ] Radius slider works
- [ ] Auto-refresh runs without error toasts

## 23. Analytics
- [ ] Charts load (flights by pilot, purpose, year)
- [ ] Cross-filtering works (click a bar to filter)
- [ ] Flight locations map displays
- [ ] Pilot leaderboard table renders with row numbers

## 24. Compliance Dashboard
- [ ] Compliance score calculates
- [ ] Expired items flagged (excludes renewed certs)
- [ ] Expiring items exclude inactive pilots
- [ ] Attention items listed (no [object Object] or key warnings)

## 25. Reports
- [ ] Generate Flight Summary report
- [ ] Generate Pilot Hours report
- [ ] Generate Equipment Utilization report
- [ ] PDF download works
- [ ] Organization logo appears on PDF (not squished)
- [ ] CSV export works on each page

## 26. Documents
- [ ] Upload a document (PDF, image, etc.)
- [ ] Assign to pilot/vehicle/certification
- [ ] Document appears in folder view
- [ ] Download/view document
- [ ] File type restriction enforced (no .exe, etc.)

## 27. Media
- [ ] Upload a photo — file accepted
- [ ] Thumbnail displays in grid (not broken image)
- [ ] Click photo — lightbox shows full image (not just filename text)
- [ ] Associate photo with pilots
- [ ] Date grouping displays
- [ ] Edit photo metadata
- [ ] Delete photo

## 28. Email Digest
- [ ] Configure SMTP settings (Integrations page — server, port, credentials)
- [ ] Send test digest — email received (or appropriate error if no email set)
- [ ] Preview digest — shows pending approvals, needs review, incidents
- [ ] Notification preferences — categories toggle on/off

## 29. Audit Log
- [ ] Actions logged (login, create, edit, delete)
- [ ] Filter by action type
- [ ] Filter by user
- [ ] Timestamps correct
- [ ] Entries show display name and login name, and the full old and new values
- [ ] A bulk change or import writes one summary entry naming who started it
- [ ] Email and phone values are hidden in the log and the CSV export
- [ ] Export CSV has Username and Imported columns and covers more than 5,000 entries

## 30. Cross-Reference Links
- [ ] Pilot names link to pilot detail (everywhere they appear)
- [ ] Vehicle names link to vehicle detail
- [ ] Battery serials link to battery detail
- [ ] Sensor/attachment names link to fleet page
- [ ] Flight IDs link to flight detail
- [ ] Purpose codes link to filtered flight list

## 31. Modals (Click-to-Dismiss)
- [ ] Click outside any modal — it closes
- [ ] Press Escape — modal closes
- [ ] Modal content is scrollable if tall
- [ ] Close X button works

## 32. Responsive / Mobile
- [ ] Sidebar collapses on mobile
- [ ] Pages are usable on tablet width
- [ ] Tables scroll horizontally on small screens

## 33. Security
- [ ] Logout works — redirected to login
- [ ] Can't access pages without login (API returns 401)
- [ ] Pilot role can't access admin functions
- [ ] Rate limiting: 5 wrong passwords = lockout message
- [ ] Login after lockout period works

## 34. Validation Errors
- [ ] Submit maintenance form with empty description — shows readable error (not [object Object])
- [ ] Submit any form with missing required field — error message is human-readable

## 35. Backup & Restore
- [ ] Settings > General > "Backup & Restore" section visible (admin only)
- [ ] Export Backup shows its progress, survives a page refresh, and Download saves the `.zip.age` file
- [ ] Export with telemetry checkbox — ZIP includes telemetry.json
- [ ] Fresh install Setup page shows "Restore from a backup instead?" option
- [ ] Upload backup ZIP — restore completes with stats
- [ ] After restore, login with original credentials works
- [ ] All data present after restore (flights, pilots, certs, photos, documents)
- [ ] Restoring a backup that would remove or change a held item is refused with a list; sending the form field `confirm_holds` with `RESTORE HELD ITEMS` to `POST /api/backup/import` lets it proceed
- [ ] Restored audit entries are marked Imported and one summary entry records the backup date and count

---

## 36. Role Permissions (staging pass, one login per role)

Setup: create one login each for Supervisor, Pilot and Viewer (for example `<supervisor-user>`, `<pilot-user>`, `<viewer-user>`), plus the admin. Link the pilot login to a pilot record. Use `<staging-url>` and a second pilot record with a flight that belongs to someone else. Start from Reset to defaults in Settings > Users > Role Permissions.

### 36.1 Grid in Settings
- [ ] Role Permissions card appears below User Management, admin only
- [ ] Admin column is locked on; viewer change cells are greyed out with a reason
- [ ] At phone width every setting is reachable (one card per feature, Role selector)
- [ ] Turning a View off switches its dependent settings off; Discard restores them
- [ ] Reset to defaults asks for confirmation and restores the grid

### 36.2 Default grid, Supervisor login
- [ ] Can edit and delete any flight, and review flights and use bulk actions
- [ ] Can approve or deny another user's flight plan, but not one they submitted
- [ ] Can resolve and delete incidents, manage fleet, schedules, certifications, checklist templates and folders
- [ ] Can restore documents and place a legal hold; can dismiss alerts
- [ ] Cannot reach user management, settings, backups, API tokens or the audit log
- [ ] Cannot manage vehicle registrations

### 36.3 Default grid, Pilot login
- [ ] Can view every feature and create flights, flight plans, incidents, logs, maintenance records and events
- [ ] Can edit own flight, plan, incident, log, maintenance record, event and profile; cannot edit another user's
- [ ] Cannot delete a flight, review flights, approve plans, resolve incidents or dismiss alerts
- [ ] Can complete a maintenance schedule, check equipment out and in, update vehicle location, complete a checklist, generate a report
- [ ] Cannot create or edit schedules, manage fleet equipment, certifications or checklist templates
- [ ] Can see pilot email and phone

### 36.4 Default grid, Viewer login
- [ ] Can view every feature and export CSV
- [ ] No create, edit, delete or action buttons anywhere; direct API writes are refused
- [ ] Pilot email and phone are hidden; Generate report is unavailable
- [ ] Can still change own password and theme

### 36.5 Flipping a toggle
- [ ] As admin, set Pilot Delete flights to Own and save; as the pilot, with no new sign-in, the next request lets them delete their own flight but not another pilot's
- [ ] Set it back to None; the pilot loses delete on the next request without being signed out
- [ ] Set Pilot Edit flights to None; the pilot's edit controls disappear after a refresh

### 36.6 Pilot edits a reviewed flight
- [ ] A flight the pilot logs starts as Needs Review
- [ ] A supervisor marks it reviewed
- [ ] The pilot edits a field; the flight returns to Needs Review and the review badge count goes up
- [ ] Saving it again with no changes leaves the status alone
- [ ] A supervisor edits a reviewed flight; the status stays reviewed
- [ ] The pilot's flight requirement progress does not count the flight until it is reviewed again; clear the review queue first and confirm the progress recovers

### 36.7 Viewer with a view off
- [ ] Turn Flights View off for Viewer: the Flights nav entry, flight search results, flight charts, flight CSV export and flight report sections are gone
- [ ] Direct requests to flight pages and flight API routes are refused for the viewer
- [ ] Names on other records (a flight's pilot on an incident, for example) still show
- [ ] Turn the view back on; the dependent settings stay off until set again

### 36.8 Backup and restore
- [ ] Change two toggles, then Export Backup
- [ ] Reset to defaults, then restore the backup; the two changes are back
- [ ] Restore a backup taken before this feature; the grid is at defaults
- [ ] After restore, a viewer cell is still locked and the viewer still cannot change data

---

## Test Results Summary

| Section | Status | Notes |
|---------|--------|-------|
| 1. First-Run Setup | | |
| 2. Dashboard | | |
| 3. Settings — General | | |
| 4. Settings — Users | | |
| 5. Settings — Integrations | | |
| 6. Pilots | | |
| 7. Fleet — Vehicles | | |
| 8. Fleet — Batteries | | |
| 9. Fleet — Other Equipment | | |
| 10. Equipment Merge | | |
| 11. Flights | | |
| 12. Flight Import — CSV | | |
| 13. Flight Import — Excel/Airdata | | |
| 14. Flight Plans | | |
| 15. Checklists | | |
| 16. Certifications | | |
| 17. Maintenance | | |
| 18. Mission Logs | | |
| 19. Training Logs | | |
| 20. Incidents | | |
| 21. Weather Briefing | | |
| 22. ADS-B Airspace | | |
| 23. Analytics | | |
| 24. Compliance | | |
| 25. Reports | | |
| 26. Documents | | |
| 27. Media | | |
| 28. Email Digest | | |
| 29. Audit Log | | |
| 30. Cross-References | | |
| 31. Modals | | |
| 32. Responsive | | |
| 33. Security | | |
| 34. Validation Errors | | |
| 35. Backup & Restore | | |
| 36. Role Permissions | | |
| 37. Release Staging Pass | | |
| 38. Rolling Requirements and the Compliance Score | | |
| 39. Flight Requirements | | |
| 40. Interface Changes in 3.7.0 | | |
| 41. Staging Fixes in 3.7.1 | | |
| 42. Health Check in 3.7.2 | | |
| 43. Security Redesign Phase 1: Housekeeping and Privacy | | |
| 44. Security Redesign Phase 2: Input and Resource Limits | | |
| 45. Security Redesign Phase 3: Sessions, Cross-Site Protection and File Serving | | |
| 46. Security Redesign Phase 4: Sign-in Codes, Limits, Password Reset and the Dormant Lock | | |
| 47. Security Redesign Phase 5: Secrets, Mail TLS, Encrypted Backups and the Append-only Audit Log | | |
| 48. Security Redesign Phase 6: API Tokens, Legal Hold Release, Outside Services and Flight Soft Delete | | |
| 49. Security Redesign Phase 7: Caddy, Deployment and Update Scripts | | |
| 50. Security Redesign Audit Fixes | | |
| 51. Release 4.0.0: Upgrade and Rollback | | |

---

## 37. Release Staging Pass (hardening release)

Run on the staging instance with `TRUSTED_PROXIES` set to the proxy's address, before moving production.

- [ ] Migration 0012 applied on start; old audit entries still list
- [ ] After login through the proxy, the audit entry shows the real client address, not the proxy's
- [ ] A non-admin cannot edit their display name; an admin can. Email and theme still save
- [ ] An API token with All areas cannot read the audit log; one with the Audit Log area can
- [ ] Idle lock setting offers 30 minutes to 12 hours; locking one tab signs out the others
- [ ] Incident and mission forms refuse an unknown status or severity with a readable message
- [ ] A document upload with a duplicate file name keeps both files; the list shows the original name
- [ ] A request body over 1 MB on a normal form is refused; photo and document uploads still work
- [ ] An Excel import over 100,000 rows is refused and writes nothing
- [ ] Spreadsheet export cells starting with a space then `=` open as text
- [ ] Restore of a backup with held items needs the confirmation text
- [ ] The image scan step passes (or is understood, see the release notes)

---

## 38. Rolling Requirements and the Compliance Score

Setup: an admin, a supervisor, a pilot and a viewer login. Three active pilots with reviewed flights in the last 30 days, one of them added to the unit today. SMTP pointed at a test inbox for 38.5.

### 38.1 Creating a rolling requirement
- [ ] On Compliance, Flight Requirements, New requirement offers Rolling window (the last N days, weeks or months); choosing it shows Window length and Unit, no Repeats and no end date
- [ ] The Reminder label reads Reminder (days before a pilot would lapse)
- [ ] The summary sentence describes the window; Save requirement adds it to the list with "N current, M lapsed"
- [ ] A window over the API limit (more than two years in any unit) is refused with a message

### 38.2 Status and dates
- [ ] A pilot meeting every target in the window is Current with "lapses on" the day the oldest needed flight leaves the window
- [ ] A pilot short of the target is Lapsed with "since" the day the lapse began
- [ ] The pilot added today is Not yet due with "due from" one window after they were added
- [ ] A flight reviewed today counts at once (no grace days); a flight waiting for review does not count
- [ ] Windows across a month end and a daylight saving change count the right flights

### 38.3 Excusal and lapse history
- [ ] On the pilot page, Excuse on the rolling requirement asks for Excused until and an optional reason; the pilot shows Excused until that day and costs no points
- [ ] Remove excusal brings the status back at once
- [ ] A lapse is saved once when it begins and closed once when the pilot is current again; the pilot card lists it with Lapsed on and Current again on (or Still lapsed)
- [ ] Reviewing an old flight later does not change a saved lapse
- [ ] An admin sees Delete on a closed lapse in the lapse table; it asks for confirmation, removes the row and is in the audit log; an open lapse has no Delete; a supervisor sees no Delete
- [ ] A lapsed pilot shows a Lapsed: line in Needs Attention, a Lapsed requirement badge on the profile and the Pilots list, and is named under Lapsed requirement on the This Period tile

### 38.4 Compliance score
- [ ] With no active requirement, Flight requirements loses no points and Where the score lost points does not list it
- [ ] A pilot who missed the most recently closed period of a periodic requirement costs points; so does a pilot lapsed on a rolling requirement now
- [ ] A pilot both missed and lapsed counts once; the loss is (such pilots / active pilots) x 15
- [ ] Excused pilots do not count
- [ ] A finished one-time requirement keeps costing points for its misses while active; switching it off removes the deduction
- [ ] The Missed or lapsed card shows the same pilot count and opens the Flight Requirements tab
- [ ] Certifications, registrations, maintenance, incidents and operating authority deductions and the cap are unchanged
- [ ] The Requirements Score still shows beside the compliance score and does not change it

### 38.5 Emails and reports
- [ ] With requirement emails on, a current pilot gets one reminder the set number of days before the projected lapse date
- [ ] When a lapse begins, the pilot and each user who can manage requirements get one lapse email; nothing is sent on recovery
- [ ] The digest Flight Requirements section lists pilots lapsed now
- [ ] The Flight Requirements report (preview, PDF) and the CSV downloads include lapse records
- [ ] The Calendar shows no Due entry for a rolling requirement

### 38.6 Currency removed
- [ ] No Currency Risk tile, Currency Status card, Currency Rules card, currency reminders or currency text anywhere in the app or manual
- [ ] /api/currency routes return 404; the API token area list has no currency entry
- [ ] The permission row reads Certifications (keys unchanged)
- [ ] The Audit Log still offers send_reminders as an Action filter for older entries

---

## 39. Flight Requirements

Setup: an admin, a supervisor, a pilot and a viewer login. Fleet with at least two models (for example X10 and Matrice 30). Unit default location and display time zone set. Three pilots with reviewed flights, one of them added after the test period starts. SMTP pointed at a test inbox for 39.9.

### 39.1 Page location and access
- [ ] The sidebar has one Compliance entry and no separate Flight Requirements entry; Compliance opens on the Overview tab
- [ ] The Compliance page has Overview, Flight Requirements and Setup tabs; the arrow keys move between them; ?tab=overview, ?tab=requirements and ?tab=setup open the matching tab
- [ ] Old links /requirements and /settings?tab=requirements open the Flight Requirements tab; Settings has no Flight Requirements tab
- [ ] With a sidebar order saved in Settings > General before this change, the sidebar shows no Flight Requirements entry and the Sidebar Configuration list has none
- [ ] Supervisor sees New requirement, Switch on or Switch off, edit, duplicate, save as template and delete on each row, and the Setup tab with Templates and Requirement Settings, and can use each
- [ ] Pilot and viewer see the Flight Requirements tab with every requirement and its progress and Download CSV, but no New requirement, Switch on or off, edit, duplicate, template or delete, and no Setup tab; ?tab=setup shows the Overview; direct writes to the requirement routes are refused
- [ ] A role with Flight requirements: View off sees only the Overview tab, with no This Period, no Requirements Score and no Missed or lapsed card
- [ ] Calendar Due entries open the Flight Requirements tab for every role with view
- [ ] Pilot and viewer see the dashboard This Period tile, the Compliance Requirements Score and every pilot's Flight Requirements card (view is on)
- [ ] Pilot and viewer see no Excuse or Un-excuse buttons; a direct excuse call is refused
- [ ] Turning Flight requirements: View off for a role hides the tile, the score, the card, the badge and the report option for that role
- [ ] Admin recalculation of a closed period works for an admin only and is in the audit log

### 39.2 Builder and summary
- [ ] Each period type saves and shows its own fields: calendar month, quarter, year, fiscal quarter, fiscal year, monthly window, span, custom range, every N months
- [ ] The summary sentence matches the settings as they change
- [ ] Saving with no name, no target, no end date on a custom range, or no pilot ticked under Selected pilots shows what to fix
- [ ] The model picker offers one chip per fleet model; Combined and Each separately appear with two or more models
- [ ] Night is greyed out with a reason until the unit default location is set
- [ ] Duplicate opens a filled form named Copy of the original; a template keeps everything except dates and pilots
- [ ] Requirement is active is the switch right under Name and Description, on by default, with its help text; switched off, its panel turns to the warning color; it is nowhere near Reminder
- [ ] A requirement saved with the switch off shows Inactive in the list and is missing from the dashboard tile

### 39.3 Period edges (review focus 1 and 2)
- [ ] A flight that crosses midnight counts only its minutes inside a clock window (5:30 AM to 6:15 AM gives 30 minutes toward 12 AM to 6 AM)
- [ ] A flight that runs past the period end counts only up to the end
- [ ] On a daylight saving night, the repeated or missing hour counts as real elapsed time
- [ ] A 19th to 5th monthly window rolls into the next month; the 31st in a short month means the last day; periods leave no gap and no overlap
- [ ] A flight with no takeoff time is left out of a time-limited requirement and the pilot's progress says so
- [ ] Night counts by the unit default location for a flight flown elsewhere

### 39.4 Late review (review focus 3)
- [ ] A period that ended unmet shows Pending review for the grace days, and the unreviewed flights in it are listed
- [ ] A flight reviewed inside the grace days counts
- [ ] After the grace days the result is saved; reviewing another flight afterwards does not change it
- [ ] Only the admin recalculation changes a saved result

### 39.5 Pilots joining, leaving, excused (review focus 4)
- [ ] A pilot added after the period started is excused automatically; Un-excuse removes it
- [ ] An inactive pilot drops out of open periods and keeps saved history
- [ ] A requirement's only selected pilot set inactive for some months, then active again, gets no results for the months away
- [ ] Excuse with a reason shows the reason in the card; Un-excuse brings the status back
- [ ] A requirement switched off for a month is saved as excused with Requirement was switched off

### 39.6 Editing an open requirement (review focus 5)
- [ ] After editing the target, the open period uses the new target on the dashboard tile and on the pilot card
- [ ] Saved periods keep their old target in the history table
- [ ] Delete is refused for a requirement with saved results; switching it off works
- [ ] Switch off on a row asks for confirmation that names the excused months; Cancel changes nothing; confirming shows a toast, the row turns Inactive and loses its progress
- [ ] Switch on on a row works in one click, with a toast, and the progress comes back
- [ ] With every requirement switched off, the dashboard tile says N flight requirement(s) switched off; for a supervisor it links to the Flight Requirements tab, for a pilot it is plain text

### 39.7 Misses and the score
- [ ] A miss shows in Needs Attention, as a Missed requirement badge on the pilots list and profile, and under Missed requirement on the This Period tile
- [ ] Meeting the same requirement in a later period clears the flag; excusing the miss clears it; a one-time miss clears only by excusal
- [ ] The Requirements Score is the share of saved results met in the last 12 months, leaves out excused results, and shows No results yet with none
- [ ] The compliance score counts requirements as in 38.4; the Requirements Score never changes it

### 39.8 Calendar, report and export
- [ ] The Calendar shows one Due entry on the last day of each period
- [ ] The Flight Requirements report matches the saved results; the requirement and pilot CSV downloads match too

### 39.9 Emails (SMTP pointed at a test inbox)
- [ ] Requirement emails are off by default: with the switch off, nothing is sent for assignment, reminder or miss; turn on Send requirement emails under Requirement Settings on the Compliance Setup tab first for the checks below, and nothing is sent for earlier assignments or misses
- [ ] An assignment email reaches each assigned pilot on create, activation and when a pilot is added
- [ ] A reminder arrives the set number of days before the period ends, once per pilot per period, also if the scheduler runs twice
- [ ] A miss email reaches the pilot and each user who can manage requirements
- [ ] The digest holds a Flight Requirements section only for users who ticked it (unchecked by default, also with the requirement emails switch on)
- [ ] Nothing is sent with SMTP off or for a pilot with no email

### 39.10 Manual and pictures
- [ ] Every topic in the Flight Requirements and Compliance sections opens, and its picture matches the screen
- [ ] The manual has no currency topic and no currency picture

### 39.11 Backup and restore
- [ ] Export a backup with a clock-window requirement, a clock-window template, an excusal and a saved result; delete them; restore; all are back with the same window times
- [ ] Restore a backup taken before this feature; the app starts and the Flight Requirements tab is empty
- [ ] Export a backup with a rolling requirement, an excusal until a date and a lapse; delete them; restore; all are back
- [ ] Restore a 3.6.0 backup that holds currency rules; it restores, skips the currency tables and keeps the requirements

---

## 40. Interface Changes in 3.7.0

Setup: an admin, a supervisor and a pilot login; a few hundred flights, some with telemetry; one aircraft with an hourly operating cost.

### 40.1 Fixed page header
- [ ] On a computer, the top bar (page title, search, theme) stays in place while a long page scrolls; maps and sticky bars sit under it
- [ ] On a phone the top bar with the menu icon stays as before

### 40.2 Arranging the dashboard and Analytics
- [ ] Edit layout gives each tile a handle and a switch; drag, keyboard (Space, arrows, Space) and touch move tiles; tiles keep their widths
- [ ] Save keeps the layout across a reload and on another device; Cancel drops changes; Reset to default then Save returns to the unit default
- [ ] An admin's Save as unit default shows a toast, also when the admin has their own layout (the toast says it still applies to them)
- [ ] A user without their own layout gets the unit default; a tile the role cannot see never shows

### 40.3 Flights selection bar
- [ ] With review rights the bar is always above the table: "0 selected", the hint Select flights to use these actions, and disabled controls with a tooltip
- [ ] Ticking rows only changes the count and enables the controls; nothing on the page moves
- [ ] The bar stays under the fixed header while a long list scrolls; a pilot without review rights has no bar

### 40.4 Certifications views
- [ ] The Certifications tab (renamed from Certification Matrix) offers Matrix, By pilot and By urgency; the choice is remembered per device; a phone starts on By pilot
- [ ] The matrix pins the pilot column and the header while scrolling; each cell is a status icon with the date on hover
- [ ] Filters work in every view; bulk renewal is in the matrix only, and leaving the matrix (view or tab) clears the selection

### 40.5 Flight distance, landing and cost
- [ ] After the upgrade, the background fill starts a few minutes after boot and fills distance and landing coordinates for flights with telemetry; landing addresses follow (about 35 to 40 minutes of lookups for a large history)
- [ ] A typed distance or landing value is never replaced; flights without telemetry stay blank
- [ ] A landing point whose lookup finds no address is not looked up again on the next daily run; a failed lookup is retried
- [ ] A restore started while the background fill runs stops the fill; it finishes on a later run
- [ ] A flight with takeoff time and duration but no landing time gets landing time = takeoff + duration
- [ ] A new synced flight gets its distance at once and its landing address after the next daily run
- [ ] The aircraft's Hourly Operating Cost ($) gives each flight without a typed cost an estimate marked (estimated); a typed cost (even 0) wins; clearing it brings the estimate back
- [ ] Flight Summary, Equipment Utilization and the Annual Unit Report fleet section total the costs (estimates marked (est.)); a total is blank when no flight has a cost

---

## 41. Staging Fixes in 3.7.1

Setup: an admin, a supervisor and a pilot login; flights with and without distance, some with only a landing address; two period requirements with missed periods for several pilots, and one rolling requirement.

### 41.1 Flights list
- [ ] A Distance column shows meters below 1 km and kilometers with one decimal above; clicking the heading sorts by distance, and again reverses it
- [ ] Location shows the takeoff address, or the landing address when the takeoff address is empty

### 41.2 Analytics map
- [ ] The Flight Locations map zooms to fit all markers when the page opens, also when it opens on a hidden or resized tab

### 41.3 Past missed periods
- [ ] Compliance, Flight Requirements lists Past missed periods across all pilots: requirement, pilot, period, result and status, newest first, up to 500 rows
- [ ] The requirement filter narrows the list; rolling requirements never appear in it
- [ ] With the excuse permission, Excuse and Un-excuse change the row's status; without it the buttons do not show

### 41.4 Page header and links
- [ ] Every page, including detail pages such as Flight Details, shows its name in the page header
- [ ] An old /currency link opens Compliance, Flight Requirements
- [ ] Home and End on the Compliance tabs move to the first and last tab

### 41.5 Fleet and certifications
- [ ] A user who cannot manage the fleet sees no empty Actions column on Fleet
- [ ] In the certification matrix, the bulk-renewal checkbox sits beside its status icon and shows only on certifications with an expiry date

### 41.6 Flight page
- [ ] Coordinates on the flight page show rounded to 7 decimals

---

## 42. Health Check in 3.7.2

Setup: an admin and a supervisor login.

### 42.1 Public health check
- [ ] Signed out, `/api/health` returns only `{"status":"ok"}`
- [ ] The container shows healthy in the Docker tab

### 42.2 Admin health details
- [ ] Signed out, `/api/health/details` returns 401; as the supervisor (API token or session), 403
- [ ] As the admin, it returns the version, both databases, warnings and `api_docs`
- [ ] Settings, General shows the admin "Drone Unit Manager 3.7.2" at the bottom; the supervisor sees no version line

## 43. Security Redesign Phase 1: Housekeeping and Privacy (4.0.0)

Setup: an admin login and a copy of the unit's Excel workbook (Pilot Info sheet).

### 43.1 Partner Training certification
- [ ] Before importing, on the Certifications page, edit the existing training-partner certification type and rename it "Partner Training"
- [ ] Import the workbook; pilots with a date in the training-partner column get "Partner Training", and no second training type appears

### 43.2 Privacy scan
- [ ] The pull request shows a passing "Privacy scan" check

## 44. Security Redesign Phase 2: Input and Resource Limits (4.0.0)

Setup: an admin login, a small photo (JPEG or PNG), a full-size drone photo (48 to 64 megapixels), an image between 50 and 120 megapixels (for example a 10000 x 6000 PNG made in an image editor), and one over 120 megapixels (for example 12000 x 11000).

### 44.1 Sign-in fields
- [ ] Sign in with a normal account; it works as before
- [ ] Paste a username longer than 150 characters and submit; the sign-in is refused, and the Audit Log shows no failed sign-in entry for it

### 44.2 Images
- [ ] Upload the small photo on the Media page; it appears with a thumbnail
- [ ] Upload the full-size drone photo and the 50 to 120 megapixel image; both are accepted (a thumbnail may take a moment to appear on first view)
- [ ] Upload the image over 120 megapixels; it is refused with a message naming the 120 megapixel limit, and nothing is added to the gallery
- [ ] On Settings, upload the 50 to 120 megapixel image as the organization logo; it is refused with a message naming the 50 megapixel limit, and the existing logo stays
- [ ] Generate a PDF report; the existing logo still prints in the masthead

### 44.3 Error messages
- [ ] Import a flights CSV with one broken row (for example letters in a number column); the result names the row and says it could not be imported, without a Python error text
- [ ] The container log (`docker logs`) shows the detail for that row

### 44.4 Locations and weather
- [ ] On the Weather page, click the map twice at almost the same spot; both fill the same address
- [ ] Look up an address on Settings (organization default location); it resolves as before

### 44.5 Reports
- [ ] The Reports page shows the organization logo from Settings and has no logo picker
- [ ] Generate each report type; each runs, and the PDF masthead shows the logo saved in Settings

### 44.6 SMTP and Skydio
- [ ] On Integrations, set the SMTP port to 70000 and save; the save is refused with a message about the port range
- [ ] Set it back to the real port and save; the test email still sends
- [ ] Clear the port and save; the save is accepted, and the sender uses port 587 (the test email arrives if the mail server takes 587)
- [ ] Test the Skydio connection; it succeeds, and the container log shows "Skydio credentials valid" with no account details
- [ ] Run a sync; flight details and telemetry download as before

## 45. Security Redesign Phase 3: Sessions, Cross-Site Protection and File Serving (4.0.0)

Setup: `PUBLIC_ORIGIN` set to the staging https address, an admin login, a pilot login, two browsers (or one normal and one private window) and a phone, and an API token with read access to flights.

### 45.1 Upgrade
- [ ] Start the new image without `PUBLIC_ORIGIN`; it refuses to start and the log names `PUBLIC_ORIGIN`
- [ ] Set it and start; the log shows migration 0019 ran
- [ ] A browser signed in before the upgrade lands on the sign-in screen at its next action, and signing in works
- [ ] Open the app by the server's IP address and port instead and sign in; it is refused with "This app is set up for <the staging address>; open it there."
- [ ] The API token still reads flights with `curl -H "Authorization: Bearer dum_..."`

### 45.2 The cookie
- [ ] After signing in, the browser's developer tools show a `__Host-dum_session` cookie marked HttpOnly, Secure, SameSite Lax and Path `/`, with no expiry date
- [ ] Local storage holds no token
- [ ] Close every window of that browser and reopen the app; it asks to sign in again

### 45.3 Signing out
- [ ] Sign in as the pilot in browser A and browser B; Settings, General, Signed-in Devices lists both, with "This device" on the one you are using
- [ ] Log out in browser A; browser B is still signed in
- [ ] Sign in again in A; in B choose Sign out on A's row; A's next action goes to the sign-in screen
- [ ] Sign in on the phone, then in B choose Sign out other devices and confirm; the phone is signed out, B stays, and the card says how many devices were signed out
- [ ] With no other device signed in, Sign out other devices is greyed out and says why
- [ ] As the admin, open Edit user for the pilot and choose Sign out of all devices; every pilot browser is signed out, and the Audit Log shows the entry

### 45.4 Account changes
- [ ] Change the pilot's own password in browser A; A stays signed in, B is signed out
- [ ] Change the pilot's own email in A and open the confirmation link in A; A stays signed in, B is signed out
- [ ] As the admin, change the pilot's role, then deactivate and reactivate the account; each time the pilot's browsers are signed out

### 45.5 Idle limit on the server
- [ ] Set Idle lock to 30 minutes. Sign in, leave the tab open and untouched for 31 minutes, then click; the sign-in screen shows the idle notice
- [ ] Keep using one page without moving to another for over 30 minutes (scroll and type now and then); it stays signed in

### 45.6 Cross-site protection
- [ ] From a page on another origin (for example a local HTML file with a form that POSTs to `/api/auth/sessions/end-others`), submit while signed in; the request is refused and nothing is signed out
- [ ] Changes made in the app itself (save a flight, upload a photo, change a setting) work as before
- [ ] An API token with write access can still create a record

### 45.7 Photos and files
- [ ] The Media gallery, linked photos on a flight and pilot and vehicle photos show as before
- [ ] Open a photo's full-size link in a private window that is not signed in; it is refused
- [ ] Turn off Files, View for the pilot role; the pilot's gallery and photo links are refused at once

### 45.8 Backups and readiness
- [ ] Restore a backup; everyone, including the admin who restored it, signs in again
- [ ] Settings, General shows the admin the Email Readiness card listing active users with no email address; a supervisor does not see it

### 45.9 Accessibility
- [ ] On Signed-in Devices, every control is reachable with Tab, shows a visible focus ring, and each Sign out button names its device to a screen reader
- [ ] After signing out a device, focus moves to the card heading and the result is announced
- [ ] At 320 px wide, the card and the Email Readiness card reflow without sideways scrolling

## 46. Security Redesign Phase 4: Sign-in Codes, Limits, Password Reset and the Dormant Lock (4.0.0)

Setup: staging upgraded from 3.7.2 with a copy of production data, a working mail server under Email Settings (a test mailbox you can read), an admin, a supervisor, a pilot and a viewer login, each with an address in that mailbox, two browsers and a phone. Use a second network (the phone off Wi-Fi) for the address checks.

### 46.1 Upgrade
- [ ] Before upgrading, note any active user with no email address; after the upgrade the log shows migration 0020 ran
- [ ] Settings, General, Email Readiness lists exactly those users, says a mail server is set up, and counts the unconfirmed addresses
- [ ] Nobody is locked on the first day: every account signs in (the dormant count starts at the upgrade)
- [ ] Clear the mail server host and reload; Email Readiness says no mail server is set up and shows the `admin-signin` command. Put the host back

### 46.2 The emailed code
- [ ] Sign in as the admin; the code step appears, focus is in the Sign-in code field, and the status line says where the code went
- [ ] The email arrives within a minute; paste the code (with a space in the middle) and choose Verify Code; you land on the dashboard
- [ ] The admin's address now shows as confirmed under My Profile
- [ ] A wrong code says "That code is not right" in words; after five wrong codes the sign-in must start again
- [ ] Choose Send a new code; the older code no longer works and the newest does
- [ ] Enter the password in browser A and the code from that email in browser B; it is refused
- [ ] Wait 11 minutes before entering a code; it is refused as expired
- [ ] The supervisor also needs a code; the pilot and viewer too while their switches are on
- [ ] Turn off Pilots enter a code under Sign-in Security; the pilot signs in with the password alone, the admin still needs a code
- [ ] A user with no email address is told to ask an administrator, and the Audit Log shows the blocked sign-in

### 46.3 Trusted devices
- [ ] Tick Trust this device for 30 days and verify; sign out and in again on that browser with no code
- [ ] Close the browser fully and reopen; the trusted browser is still signed in
- [ ] In another browser choose Sign out other devices; the trusted browser needs a code at its next sign-in
- [ ] Trust a browser again and choose Sign out other devices in that same browser; it stays signed in now, but closing it fully and reopening asks for a sign-in, and it is signed out within 12 hours
- [ ] Trust again, then as the admin choose Sign out of all devices for that user; the next sign-in needs a code
- [ ] Set Trust a device for (days) to 0; the box no longer appears on the code step

### 46.4 Wrong passwords and address blocks
- [ ] From the phone network, five password attempts for the pilot (wrong ones); the sixth try, even with the right password, says how long to wait. From the office network the pilot signs in at once
- [ ] Ten wrong passwords for the viewer spread over two networks, then the right one on a trusted device; it still asks for a code
- [ ] Repeat the ten wrong passwords, wait 16 minutes, then the right one on a trusted device; it still asks for a code. After entering it, the next sign-in on that device needs none
- [ ] Fifteen wrong passwords from the phone network within 15 minutes (any usernames); further sign-ins from it are refused for 15 minutes, and the Audit Log shows the block by System
- [ ] Sign-in Security lists the block; choose Lift and sign in from the phone network at once; the Audit Log shows the lift
- [ ] Trust the phone network's address under Trusted addresses; fifteen more wrong passwords from it start no block. Remove it again
- [ ] Trying to trust `10.0.0.0/16` or a range wider than /16 is refused with a message in words

### 46.5 Forgot your password
- [ ] On the sign-in page choose Forgot your password?, enter the pilot's username; the answer is the same as for a made-up username
- [ ] The reset email arrives with a link that works once, within 1 hour; the address bar no longer shows the token after it opens
- [ ] Setting the new password signs the pilot out in every browser and forgets trusted devices; the new password works
- [ ] Ask twice; both links arrive, either works once, and both end 1 hour after the first was sent. After one is used, the other is refused
- [ ] The link opens with the token after "#"; the server's log (`docker logs`) shows the page request without the token
- [ ] A user whose address is not confirmed gets no email

### 46.6 Email address changes
- [ ] The pilot types a new email under My Profile; a Current password box appears. Saving with a wrong password is refused in words and sends nothing
- [ ] With the right password, the new address gets a confirmation link, the old one a notice, and the profile shows the address it is waiting for
- [ ] Until the link is opened, codes still go to the old address; opening it (Confirm This Address) switches it and signs out the pilot's other browsers
- [ ] As the admin, change the email of a user with a confirmed address; the Users list shows "Waiting for" and nothing changes until the link is opened
- [ ] As the admin, fix the email of a user whose address was never confirmed; it changes at once
- [ ] As the admin, open Edit user for a user whose address is not confirmed and choose Send a confirmation link; opening it confirms the address and signs no device out
- [ ] Add User refuses to create a user without an email address; the setup wizard's Continue stays greyed out until Email Address is filled
- [ ] As the supervisor, set Send to another address under Email Digest; that address gets a confirmation link, the card shows the server's message and "Waiting for confirmation", and the digest goes there only after it is opened
- [ ] Choose Save Preferences again before opening it; a new link goes out. After it is opened, the card says Confirmed and saving sends nothing
- [ ] A pilot whose account address is not confirmed gets no requirement emails and no digest until it is

### 46.7 Dormant lock
- [ ] Set Lock accounts not used for (days) to 1 and wait a day without signing in as the viewer; the right password then says the account is locked and to reset the password
- [ ] The Users list shows Locked: not used; the Audit Log shows the lock by System
- [ ] Reset the viewer's password with Forgot your password?; the viewer signs in again and the badge is gone
- [ ] The sign-in page states the rule; at 0 days the notice is gone. Set it back to 90

### 46.8 Break-glass sign-in
- [ ] On the server run `docker exec -it <container> python -m app.cli admin-signin <admin username>`; it prints a link
- [ ] Open it in a private window and choose Sign In; you are signed in without a code, and the Audit Log shows both the link being made and the sign-in
- [ ] Opening the same link again is refused; a link older than 15 minutes is refused
- [ ] The command refuses a pilot's username and an unknown one

### 46.9 Accessibility
- [ ] Sign in, the code step, Forgot your password, Choose a new password, Confirm your email address and the one-time link page work with the keyboard alone, with a visible focus ring
- [ ] With a screen reader, moving to the code step announces where the code went; a wrong code is announced as an error
- [ ] A password manager fills the username and password, and the phone offers the emailed code from its keyboard
- [ ] At 320 px wide every sign-in screen and the Sign-in Security card reflow without sideways scrolling

## 47. Security Redesign Phase 5: Secrets, Mail TLS, Encrypted Backups and the Append-only Audit Log (4.0.0)

Setup: staging upgraded from 3.7.2 with a copy of production data, a working mail server under Email Settings, an admin login, a second computer with `age` installed, and a shell on the staging server. Staging uses its own `SECRETS_KEY`, never production's.

### 47.1 Secrets key
- [ ] Start the new image without `SECRETS_KEY`; it refuses to start and the log says how to make one
- [ ] Set `SECRETS_KEY` (base64 of 32 bytes) and start; the log shows migrations 0021 and 0022 ran
- [ ] On the host, `sqlite3 <data folder>/drone_unit_manager.db "select key, substr(value,1,3) from settings where key in ('smtp_password','skydio_api_token','skydio_token_id')"` shows `v2.` for each stored value
- [ ] Email Settings sends a test email, and a Skydio sync works, with no setting entered again
- [ ] Put `SECRETS_KEY` in a file outside the data folder, set `SECRETS_KEY_FILE` to it instead, restart; it starts. A file inside `/app/data` is refused
- [ ] Start with a different `SECRETS_KEY`; the health page names the SMTP and Skydio settings to enter again, and sending mail fails without showing the stored value. Put the right key back
- [ ] Rotate: stop the container, put the new key as `SECRETS_KEY` and the old one as `SECRETS_KEY_OLD` in a `rotate.env` file, and run `docker run --rm --user 99:100 -v <data folder>:/app/data --env-file rotate.env --entrypoint python <image> -m app.cli rotate-secrets-key`; it reports the settings moved. Start the app with the new `SECRETS_KEY`; mail still sends, the health page names no setting, and a second rotate run says they are already on the new key
- [ ] With a mail login set, turn Use TLS off on port 587; the health page says email cannot sign in. Turn Use TLS back on and the warning clears

### 47.2 Mail TLS
- [ ] With Use TLS on and port 587, a test email arrives
- [ ] Point the host at a server whose certificate does not match its name (or a self-signed one); the test fails and nothing is sent
- [ ] Turn Use TLS off with a username and password set, on port 587; the test fails and the log says the login was refused because the connection is not encrypted
- [ ] Change the SMTP host without entering a password; before saving, the Password field says saving clears it; after saving, the saved-password hint is gone and the test fails until the password is entered again

### 47.3 Backup key and downloads
- [ ] On the second computer run `age-keygen -pq=false -o dum-backup-key.txt`; note the public key it prints
- [ ] Settings, General, Backup & Restore: Export Backup is off and says to set the key first
- [ ] Paste a wrong value in Backup public key and choose Save Key; the error is shown in words under the field and read out by a screen reader
- [ ] Paste the real public key and save; Export Backup turns on; the download is named `drone_unit_manager_backup_<date>.zip.age`
- [ ] On the second computer `age -d -i dum-backup-key.txt -o b.zip <file>` opens it and `b.zip` holds manifest.json and database.json; opening the `.zip.age` directly as a ZIP fails
- [ ] Keyboard only: Tab reaches the key field, Save Key and Export Backup with a visible focus ring; at 320px wide the field and button stack without sideways scrolling

### 47.4 Scheduled backups
- [ ] Clear the backup public key and run a scheduled backup (or wait for its hour); it does not run, Automated Backups shows the failure in words, one critical alert "Scheduled backups are not running" appears, and the health page warns about the key
- [ ] A second refused run adds no second alert
- [ ] Set the key and run again; a `dum-backup-*.zip.age` file appears in `/app/data/backups/app`, the alert is dismissed, and the file opens with the secret key on the second computer
- [ ] Old `dum-backup-*.zip` files from before the upgrade are still there and are not counted; delete them

### 47.5 Restore
- [ ] On a fresh staging install, Setup, Restore from a backup: choose the `.zip.age` file and leave Backup secret key empty; the restore is refused with a message asking for the key, and nothing changes
- [ ] Paste a wrong secret key; refused in words, nothing changes, and no snapshot is written
- [ ] Paste the right secret key (paste works; the field hides it) with the install token; the restore completes and the data is back
- [ ] `/app/data/backups/restore-snapshots` holds one `restore-snapshot-*.tar` with `drone_unit_manager.db`, `telemetry.db` and `uploads`; after four more restores only the newest three remain
- [ ] The container log and the Audit Log never show the secret key; the Audit Log shows the import entry naming the snapshot and an `import_finish` entry with the telemetry and file counts
- [ ] A plain `.zip` backup made by 3.7.2 restores with no secret key
- [ ] Make `/app/data/backups/restore-snapshots` unwritable and restore; it fails saying the snapshot could not be written, and the data is unchanged. Put the permissions back

### 47.6 Append-only audit log
- [ ] On the host, `sqlite3 <data folder>/drone_unit_manager.db "update audit_logs set details='x' where id=(select min(id) from audit_logs)"` fails with "audit_logs is append-only"; the same for `delete from audit_logs where id=...`
- [ ] A restore still succeeds, and afterwards the same update and delete still fail
- [ ] Ordinary work (edit a pilot, run a Skydio sync) still adds audit entries as before

## 48. Security Redesign Phase 6: API Tokens, Legal Hold Release, Outside Services and Flight Soft Delete (4.0.0)

Setup: staging upgraded from the phase 5 build with a copy of production data, an admin login, a supervisor login, a pilot login, and an API token (All areas, read and write) made by the admin. Use made-up flights for anything that deletes.

### 48.1 API tokens
- [ ] `curl -H "Authorization: Bearer <token>" https://<staging>/api/flights` works
- [ ] Make a second admin with a token of their own. In Settings, Users, disable that admin; their token returns 401 at once, Settings, API Tokens shows it revoked, and the Audit Log has a revoke entry for it. Enable the account again; the token still returns 401
- [ ] Make another token for that admin, change them to supervisor; the token is revoked the same way, and changing them back to admin does not restore it
- [ ] Renaming that admin leaves their tokens working
- [ ] With the token, `DELETE /api/documents/<id>/purge`, `DELETE /api/photos/<id>/purge` and `DELETE /api/flights/<id>/purge` each return 403 "This action needs a signed-in session"
- [ ] With the token, `PUT /api/photos/<id>/hold` with `{"legal_hold": false, "reason": "test"}` on a held photo returns 403, and the photo stays held
- [ ] Make a token with only Reports & Dashboard; `POST /api/export/flights/import` returns 403, and `GET /api/export/flights/csv` still works. A token with Flights reaches the import

### 48.2 Legal hold release
- [ ] As the supervisor, place a photo and a document on legal hold; the padlock shows. The supervisor sees no Release legal hold control on them
- [ ] As the admin, choose Release legal hold on the photo; a window asks for a reason. Release hold with the reason empty shows "Enter a reason for releasing the hold." under the field, read out by a screen reader, and nothing changes
- [ ] Type a reason and release; the padlock goes, and the Audit Log shows the release with "Reason: <your text>"
- [ ] Repeat for the document on Documents
- [ ] Link a held photo to a flight and an incident; on the flight page and the incident, detaching it is refused with a message about the hold, and the API (`DELETE /api/photos/<id>/flight/<flight id>`, `.../incident/<incident id>`) returns 409
- [ ] With a screen reader on, a failed save announces its error toast at once, and a success toast is read when the reader is idle
- [ ] In the Light theme, the release window error, the Outside Services saved message and the Held evidence badge are dark enough to read easily (4.5:1)
- [ ] Keyboard only: Tab reaches the reason field, Cancel and Release hold with a visible focus ring; Escape closes the window and focus returns to the padlock

### 48.3 Outside services
- [ ] Settings, General, Outside Services lists five switches, all ticked after the upgrade, each saying what it receives
- [ ] Untick Address lookup and save. Weather: the box is labeled Coordinates and says lookup is off; typing an address and Check Weather says so and sends nothing; clicking the map fills no address. Settings, Default Location: Search is greyed out and says why
- [ ] With Address lookup off, run a Skydio sync; new flights get no takeoff or landing addresses and the log shows no Nominatim calls. Turn it on again; the next daily track fill fills both, one lookup a second
- [ ] Start a track fill with many flights missing addresses, then turn Address lookup off; the lookups stop within a second or two, and no further addresses fill in until it is on again
- [ ] Untick Map backgrounds and save. Flights, a flight page, Weather, Airspace and a dock page show markers on a blank map with "Map backgrounds are turned off in Settings." The browser network tab shows no tile.openstreetmap.org requests
- [ ] With Map backgrounds off, the note sits at the bottom left; the zoom buttons at the top left still work, and dragging the map over the note still pans it
- [ ] Untick Aviation weather; the Weather briefing shows a note that METAR, TAF, visibility and ceiling are not shown, and the advisory reason names it. Do the same for Forecast weather
- [ ] Untick ADS-B; Airspace says no location is sent, Refresh is greyed out, and clicking the map fetches nothing
- [ ] Tick all five again and save; every page works as before
- [ ] As a pilot, Settings shows no Outside Services card, and the pages above follow the admin's switches

### 48.4 Flight soft delete
- [ ] The log shows migration 0023 ran
- [ ] As the supervisor, delete one made-up flight from its row. The confirm says it moves to Deleted. It leaves the Flights list, the Needs Review count, the dashboard, Analytics, Reports, the calendar, the pilot page, the equipment pages, search and the CSV export
- [ ] Choose Deleted on Flights; the flight is listed with date, pilot and who deleted it. Restore brings it back everywhere, with its telemetry, photos and incident links
- [ ] Signed in as the supervisor, send `POST /api/flights/bulk-delete` with 101 flight ids from the browser console or with an admin token; it returns 422 and no flight is deleted. With 100 ids it succeeds (use made-up flights). The Flights page cannot select more than one page of 100, so the cap is checked through the API
- [ ] Bulk delete 3 made-up flights; the Audit Log shows one bulk_delete entry naming the ids
- [ ] Open a deleted flight's address `/flights/<id>`; it says the flight was not found. GPX and KML downloads for it return 404
- [ ] As the supervisor, Deleted shows no Purge. As the admin, Purge on a deleted flight removes it for good, and the Audit Log shows a purge entry
- [ ] Link a photo to a made-up flight, hold the photo, delete the flight; Deleted shows Held evidence and no Purge, and `DELETE /api/flights/<id>/purge` returns 409. Release the hold and purge works
- [ ] Link a held photo to an incident; deleting the incident is refused with a message about the hold
- [ ] Run a Skydio sync after deleting a synced flight; the flight does not come back as a new flight
- [ ] Grant pilots Delete flights at Own; a pilot's Deleted list shows only their own flights and they can restore them
- [ ] Keyboard only on Flights: Tab reaches Deleted, the window's Restore and Purge buttons, and Close, with a visible focus ring; at 320px wide the window fits without sideways scrolling

## 49. Security Redesign Phase 7: Caddy, Deployment and Update Scripts (4.0.0)

Setup: a test VM (Ubuntu or Debian) with Docker Engine, the Compose plugin and `age`, a test subdomain pointing at it (for 49.2), the branch's files in `/opt/drone-unit-manager`, `.env` from `.env.example` with a fresh `SECRETS_KEY`, and the branch image tagged as `ghcr.io/pineops/drone-unit-manager:latest` on the VM. An age key pair made on another computer, its public key pasted in Settings after setup. Made-up data only.

### 49.1 Layout and hardening
- [ ] `docker compose config` succeeds; `docker compose up -d` starts the app first and Caddy only once the app is healthy
- [ ] `docker compose ps` shows published ports only on `caddy` (80, 443, 443/udp); `curl http://<vm address>:3014/` and `:8000` are refused
- [ ] `docker inspect drone-unit-manager --format '{{.HostConfig.CapDrop}} {{.HostConfig.CapAdd}} {{.HostConfig.SecurityOpt}} {{.HostConfig.Memory}}'` shows ALL dropped, only CHOWN, DAC_OVERRIDE, FOWNER, SETUID and SETGID added, no-new-privileges, and 2147483648; the same for `caddy` shows only NET_BIND_SERVICE added
- [ ] `docker compose exec drone-unit-manager grep NoNewPrivs /proc/1/status` prints 1, and `stat -c %u /proc/1` is not 0
- [ ] `docker inspect` of both containers shows the json-file log driver with max-size 10m and max-file 5
- [ ] `docker compose exec drone-unit-manager env | grep TRUSTED_PROXIES` shows `172.30.28.2/32`, and the app log has no TRUSTED_PROXIES warning
- [ ] `docker network inspect <folder>_edge` shows Caddy at `172.30.28.2` and the app at an address from `172.30.28.4/30`; `docker inspect drone-unit-manager --format '{{json .NetworkSettings.Networks}}'` lists the edge network only
- [ ] Set `TRUSTED_PROXIES=172.17.0.1` in `.env`, `docker compose up -d`: the app log warns that it holds Docker's default bridge gateway. Set it to `10.0.0.0/8`: it warns about a wide private range. Set it to `172.30.28.0/29`: it warns that the range holds its gateway `172.30.28.1`. Remove it again: no warning
- [ ] In-app restore near the size limit, under the 2 GB memory limit: make an app backup (Settings, Backup & Restore) of close to 500 MiB (add large made-up attachments), then restore it in the app. It finishes, and `docker inspect drone-unit-manager --format '{{.State.OOMKilled}}'` is false. If the app is killed for memory instead (`OOMKilled` true, or the log ends abruptly and the container restarts), raise `mem_limit` for `drone-unit-manager` in `docker-compose.override.yml` (for example `mem_limit: 4g`), `docker compose up -d`, retry, and note the size that worked for the release notes
- [ ] `docker compose exec caddy wget -qO- http://localhost:2019/config/` fails (the admin API is off)
- [ ] `nginx.conf` is gone from the repository and nothing mentions it but history

### 49.2 HTTPS with the test subdomain
- [ ] `SITE_DOMAIN=<test subdomain>`, `PUBLIC_ORIGIN=https://<test subdomain>`, `docker compose up -d`; Caddy gets a certificate (`docker compose logs caddy`)
- [ ] `curl -I http://<vm address>/` answers 301 to `https://<test subdomain>/`; so does `curl -I http://<test subdomain>/some/path` (path kept)
- [ ] `curl -I https://<test subdomain>/` carries exactly one `Strict-Transport-Security` header, and the app's other security headers
- [ ] `docker compose stop drone-unit-manager`; `curl -I https://<test subdomain>/` answers 502 with `Strict-Transport-Security`; start it again
- [ ] Sign in with an emailed code; the session cookie is `__Host-dum_session` and Secure
- [ ] Uploading a file over 501 MiB to `/api/backup/import` is refused by Caddy (413) before the app sees it; a normal flight log import still works
- [ ] `caddy-data` holds `access.log` with JSON lines; no line has a `Referer` or `Location` header, and a request to `/reset-password/abc?token=xyz` is logged with `REDACTED` in place of `abc` and `xyz`

### 49.3 HTTPS from a tunnel or load balancer
- [ ] `SITE_DOMAIN` empty, `PUBLIC_ORIGIN=https://<tunnel address>`, the tunnel pointed at the VM's port 80, `CADDY_TRUSTED_PROXIES=<the connector's address>`; the site works through the tunnel
- [ ] Sign in once with a wrong password from a phone off Wi-Fi; the Audit Log shows the phone's public address, not the connector's
- [ ] Remove `CADDY_TRUSTED_PROXIES` and restart Caddy; a wrong password now records the connector's address (the forwarded one is not believed)

### 49.4 Closed local network
- [ ] `SITE_DOMAIN` empty, `PUBLIC_ORIGIN=http://<vm address>`; the site answers on plain HTTP port 80 only, nothing listens on 443
- [ ] The app log warns at start that the cookie is not Secure; the cookie is `dum_session_80` without Secure; signing in works

### 49.5 Forged forwarding headers
- [ ] From another machine: `curl -H 'X-Forwarded-For: 203.0.113.9' -H 'CF-Connecting-IP: 203.0.113.9' -H 'X-Real-IP: 203.0.113.9'` a wrong sign-in to `/api/auth/login`; the Audit Log records the machine's own address, not 203.0.113.9
- [ ] From another container on Docker's default bridge (`docker run --rm curlimages/curl ...` with the same headers, aimed at the VM's address and Caddy's port): the Audit Log records that container's path (its own address or the bridge gateway as Caddy saw it), never 203.0.113.9
- [ ] From a container attached to the `edge` network but sending straight to `drone-unit-manager:8000` with `X-Forwarded-For: 203.0.113.9`: the Audit Log records that container's own edge address, never 203.0.113.9, because the app believes the header only from Caddy's fixed address (`TRUSTED_PROXIES`, `CADDY_IP` as a /32). `docker network inspect <folder>_edge` lists only Caddy and the app
- [ ] A wrong sign-in through Caddy from a known machine records that machine's address, so Caddy's own header is still believed

### 49.6 Backup, update and revert
- [ ] Without a backup public key in Settings, `sudo scripts/backup.sh` refuses and writes nothing
- [ ] With the key set, `sudo scripts/backup.sh` writes `/var/backups/drone-unit-manager/<date>.tar.age`, owner-only; `age -d -i <secret key file>` and `tar -t` show `drone_unit_manager.db`, `telemetry.db` and `uploads/`
- [ ] `scripts/update.sh --dry-run` without sudo refuses ("run this as root"); `sudo scripts/update.sh --dry-run` prints the current image, the target, Caddy's image and the backup step, and changes nothing
- [ ] Tag an older build as `:latest` on the VM, start it, add a made-up pilot, then `sudo scripts/update.sh --image <branch image>`: it backs up first (`pre-update-*.tar.age`), writes `var/last-update` (mode 700 folder) naming the previous image, Caddy's previous image and the backup, pulls the app and Caddy, pins the app by digest and restarts; `docker inspect drone-unit-manager --format '{{.Image}}'` matches the new digest's image
- [ ] Run `sudo scripts/update.sh --image <branch image>` again: it says the app already runs that image, changes nothing, and `var/last-update` is the same as before (it still names the older image and the first backup)
- [ ] Make a backup fail (for example `--backup-key` pointing at an empty file): the update stops with "nothing was changed" and the app keeps running the old image
- [ ] After the update, add another made-up pilot, then `sudo scripts/revert.sh`; paste the secret key when asked (it is not shown). The old image runs again, Caddy runs its image from before the update, the second pilot is gone, the first is there, and `backups/restore-snapshots/` in the data volume holds a snapshot with the second pilot
- [ ] A wrong secret key for `scripts/restore.sh` or `revert.sh` stops before the app stops, and nothing changes
- [ ] `sudo scripts/restore.sh <backup>` on a second VM with the same `.env` brings the data back, and saved email settings still work (same `SECRETS_KEY`)
- [ ] On a cloud VM, `sudo scripts/block-imds.sh` adds one DOCKER-USER rule; `docker compose exec caddy wget -qT3 -O /dev/null http://169.254.169.254/` times out, and so does `docker compose exec drone-unit-manager curl -m3 -sS http://169.254.169.254/` from the app; running the script again says the rule is in place

### 49.7 API token of a dormant-locked admin
- [ ] Make a second admin with a token. Set Settings, Sign-in Security, dormant days so that admin counts as unused, and do not try to sign in as them. Their token's next request returns 401, the account now shows as locked for inactivity (the Audit Log has a System lock entry), and Settings, API Tokens still lists the token as active (not revoked)
- [ ] An admin resets that admin's password (which unlocks the account); the same token works again

## 50. Security Redesign Audit Fixes: Restore Drill, Held Links, Sign-out on Restore, Script Holds and the Proxy Warning (4.0.0)

Run on staging with made-up data only. Take a staging backup first; every check here replaces data.

### 50.1 Hold prompt with linked photos
The restore API on a running install takes a signed-in admin's browser session only. On the staging page, signed in
as an admin, open the browser console and run this; it asks for the backup file and its secret key:

    const pick = Object.assign(document.createElement('input'), { type: 'file' })
    pick.onchange = async () => {
      const form = new FormData()
      form.append('file', pick.files[0])
      form.append('backup_secret_key', prompt('Backup secret key'))
      form.append('confirm_restore', 'REPLACE ALL DATA')
      if (confirm('Add RESTORE HELD ITEMS?')) form.append('confirm_holds', 'RESTORE HELD ITEMS')
      const resp = await fetch('/api/backup/import', { method: 'POST', body: form })
      console.log(resp.status, await resp.json())
    }
    pick.click()

- [ ] Export a backup (no telemetry). Then add a made-up flight, upload a made-up photo, link it to that flight and place the photo on legal hold. Run the snippet without RESTORE HELD ITEMS: 409, `held_items` lists the photo, and the flight, the photo and the link are all still there
- [ ] Run it again with RESTORE HELD ITEMS: 200. The Audit Log has a `restore_held_item` entry for the photo and one import summary
- [ ] With a held photo linked to a flight and an incident that are both in the backup, unchanged since: no hold prompt (200 with only REPLACE ALL DATA)
- [ ] Export a backup with telemetry while a held photo is linked to a flight with a track. Re-import or refresh that flight's telemetry so its points change, then restore: 409 lists the photo
- [ ] The same request sent with an API token (`Authorization: Bearer dum_...`, from curl) gets 401 and changes nothing

### 50.2 Everyone signs in again after a restore
Before each restore below: sign in on a second browser and tick "Trust this device"; ask for a password reset link for
a made-up pilot (do not open it); start an email change for that pilot (do not open the link).
- [ ] In-app restore (50.1 snippet): afterwards the restoring admin's own tab goes to the sign-in screen on its next request, and so does the second browser
- [ ] The second browser asks for a sign-in code again (the trusted device is gone); the reset link and the email-change link both say the link has expired or was already used
- [ ] `sudo scripts/restore.sh <backup>` on the Compose staging VM: its output includes "Ended every sign-in in the restored data", and the same three checks hold after it
- [ ] `sudo scripts/revert.sh` after an update: the same three checks hold
- [ ] Setup page restore on a fresh install (empty data folder, install token, `.zip.age` and its secret key): the restore finishes on the sign-in screen and signing in works with a code

### 50.3 Restore paths in the docs and the app
- [ ] Settings, General, Backup & Restore says a backup made there is restored on the Setup page of a fresh install, and a `scripts/backup.sh` backup with `scripts/restore.sh`; no text anywhere mentions an admin token for restore
- [ ] Follow `docs/upgrading.md`, "Restoring a backup", for an app-made `.zip.age` on the Compose staging VM, step by step: the data comes back and the old data is still in the backup taken in step 1
- [ ] User manual, Backup & Restore, **Restoring a backup** describes the same path
- [ ] Restore onto staging with a different `SECRETS_KEY` from the one the backup was made with: no code can be emailed; `python -m app.cli admin-signin <username>` gets an admin in; Settings, General, **Server Warnings** names the SMTP password (and Skydio token if set); entering the SMTP password again and **Send Test Email** works, and the warning goes

### 50.4 Forwarding headers from an untrusted peer
- [ ] With `TRUSTED_PROXIES` naming only the proxy in front of the app, after a few sign-ins Settings, General shows no **Server Warnings** card (or none about forwarding headers)
- [ ] Set `TRUSTED_PROXIES` to an unrelated documentation address (for example `192.0.2.250/32`) and restart. Sign in once through the proxy: Settings, General, **Server Warnings** says forwarding headers came from the proxy's address, that it should be added to `TRUSTED_PROXIES` only if it is your own proxy, that without a proxy nothing needs changing, and points to `docs/self-hosting.md`
- [ ] The card has a heading, reads at 320 px wide without sideways scrolling, and is read out by a screen reader as a region named Server Warnings
- [ ] Put `TRUSTED_PROXIES` back and restart: the warning is gone

### 50.5 One confirmed address per account
- [ ] Two made-up users ask to change to the same new address. Open the first link: confirmed. Open the second: "Another account already uses this email address", and the second user keeps their old address and stays signed in
- [ ] Give a made-up user an unconfirmed address that another account has confirmed, then sign in as that user with an emailed code: sign-in works, and Settings shows the address still unconfirmed

### 50.6 Script restore and legal holds
On the Compose staging VM, with made-up data only.
- [ ] Take `sudo scripts/backup.sh`. Then add a made-up flight, upload a made-up photo, link it to the flight and place the photo on legal hold
- [ ] `sudo scripts/restore.sh --yes <backup>`: it lists the held photo, says nothing was changed and names `--allow-held-changes`; the app is running again, and the flight, photo and link are all still there; no new snapshot was left behind for this attempt
- [ ] `sudo scripts/revert.sh --yes` after an update made with that held photo in place: it stops the same way, and the image was not changed
- [ ] `sudo scripts/restore.sh --yes --allow-held-changes <backup>`: the restore finishes; the Audit Log has a `restore_held_item` entry for the photo, by `scripts/restore.sh`
- [ ] With a held photo whose flight, links and telemetry are all unchanged since the backup: `scripts/restore.sh` restores without asking for the flag
- [ ] Data folder files (`drone_unit_manager.db*`, `telemetry.db*`) are owned by the data folder's owner after a refused restore
- [ ] With the scripts from this release but an older image (`docker compose` pointing at a 3.7.x tag), `scripts/restore.sh` stops before the app stops and says "Nothing was changed: pull the matching image first"; the app keeps running

---

## 51. Release 4.0.0: Upgrade and Rollback

Setup: a staging copy of production data on 3.7.2 (Unraid layout, published port), the 4.0.0 image, and a computer with `age` installed. Staging uses its own `SECRETS_KEY`, never production's.

### 51.1 Upgrade in the documented order
- [ ] Follow `docs/upgrading.md`, "4.0.0: what changes on upgrade", "Before you upgrade", steps 1 to 6 in order, then "4.0.0: moving behind Caddy" for Unraid. Each step can be done as written, with nothing missing or out of order
- [ ] With auto-update on and the two variables not yet set, the container stops at 4.0.0 and starts once `PUBLIC_ORIGIN` and `SECRETS_KEY` are added, with the data unchanged
- [ ] Settings, General shows the admin "Drone Unit Manager 4.0.0" at the bottom; the supervisor sees no version line

### 51.2 Roll back to 3.7.2
- [ ] Follow `ROLLBACK.md`, "Roll production back to 3.7.2 (from 4.0.0)", step by step, including the single-container layout. Each downgrade reports the revision named in its section
- [ ] 3.7.2 starts on the same data, everyone signs in with their password, and Settings, General shows "Drone Unit Manager 3.7.2"
- [ ] A `.zip.age` backup decrypted with the `age -d` command in the 0021 section restores in 3.7.2, the way 3.7.2 restores a plain `.zip`; the SMTP password and Skydio token are then entered again in **Integrations**
- [ ] Switching back to 4.0.0 applies the migrations on start and the app works again

## 52. Security Redesign Review Fixes (4.0.0)

Setup: two plain-http instances on one test host, production on port 3014 and staging on 3015, each with its own `PUBLIC_ORIGIN`.

### 52.1 Cookies per instance
- [ ] Signed in to both, the browser's developer tools show `dum_session_3014` and `dum_session_3015`; signing in to staging leaves production signed in, and the other way round
- [ ] `PUBLIC_ORIGIN=http://[0:0:0:0:0:0:0:1]:3014` starts, and signing in at `http://[::1]:3014` works

### 52.2 Sign-out and photos
- [ ] With the server stopped, **Log out** shows an error message and the page stays signed in; once the server is back, **Log out** signs out
- [ ] The same from Settings, General, **Signed-in Devices**, **Sign out** on the row marked **This device**
- [ ] In developer tools, a photo's full image, its thumbnail, a placeholder thumbnail, and a document opened or downloaded from Documents all carry `Cache-Control: no-store`
- [ ] An admin who saves an email address in **My Profile** sees **Email Readiness** update without reloading the page

### 52.3 Rollback
- [ ] After `alembic downgrade 0018_rolling_requirements`, every `users.token_version` is one higher than before; a 3.7.2 login token saved from before the upgrade is refused, and API tokens still work
- [ ] On 4.0.0, with the SMTP password saved under another `SECRETS_KEY`, Settings, General warns "SECRETS_KEY does not open these settings"; entering the password again in **Integrations** clears the warning, and the rollback then runs through 0021 without stopping
- [ ] After the 0022 downgrade, saving a setting in 4.0.0 fails, as `ROLLBACK.md` says; `alembic upgrade head` brings the schema back and saving works again
- [ ] A decrypted 4.0.0 `.zip` restored in 3.7.2: test email and Skydio sync fail until the SMTP password and Skydio token are entered again in **Integrations**, then work

### 52.4 Secrets and the backup key
- [ ] A 3.7.2 backup whose SMTP password starts with `v2.` restores in 4.0.0, and **Send Test Email** works without entering the password again
- [ ] In **Integrations**, a new SMTP host saved with the same password typed again keeps the password (test email works); after **Save**, the password field is empty
- [ ] **Backup public key** refuses an age public key with one character changed, saying to copy it exactly as age-keygen printed it; the key as printed saves
- [ ] **Backup public key** refuses a post-quantum key (`age1pq1...`, made by age-keygen 1.4 without `-pq=false`), saying to make a classic key pair with `age-keygen -pq=false`

### 52.5 Email addresses
- [ ] Two accounts share one confirmed address: **Forgot password** sends one email per account, each naming its account
- [ ] An admin sends a confirmation link to a user's unconfirmed address, then corrects the address in **Edit User**: the first link says it was already used, and the corrected address stays unconfirmed
- [ ] Signed in on a trusted device, confirming a new address in the same browser keeps it signed in, but **Signed-in Devices** no longer shows it as trusted
- [ ] With the digest address waiting for confirmation, open its link in another tab, then **Save Preferences** in the first tab: it shows **Confirmed.**
- [ ] In **Users**, choose **Send a confirmation link** in **Edit User** and close the dialog at once: it stays closed when the link is sent

### 52.6 Sign-in limits
- [ ] Ten wrong passwords for an account whose username has an accented capital letter, typed in another case, make its next sign-in ask for the emailed code

### 52.7 Ids, restores and updates
- [ ] On a 3.7.2 copy, delete the newest flight, upgrade to 4.0.0 and add a flight: its id is higher than the deleted one's. The same after rolling back through 0023
- [ ] `scripts/restore.sh` with a backup older than the dormant-lock days: every account signs in with its password, none is locked; an account locked before stays locked
- [ ] `scripts/restore.sh` with a backup where a held photo's title is `7` and the live one is `007`: it lists the photo and stops unless `--allow-held-changes` is given
- [ ] `sudo scripts/update.sh --image <a tag that does not exist>` fails at the pull; `var/last-update` is unchanged, and `scripts/revert.sh` still undoes the last real update

### 52.8 Outside services and screens
- [ ] Turn address lookup off while a sync with flights missing addresses runs: the app log shows no further Nominatim requests
- [ ] With a map open in one browser, an admin turns map backgrounds off in another: within a minute the open map shows the note and loads no more tiles
- [ ] **Release legal hold**: while the release is being sent, **Cancel** and Escape do nothing; after a failed release the dialog can be closed again
- [ ] Weather with address lookup off: **Check Weather** on the default location works; picking a map point empties the address box, and the recent location is named by its coordinates
- [ ] In **Integrations**, type a new SMTP password, choose **Save**, and type another before it finishes: the second one stays in the box
- [ ] **Email Readiness** shows its error while users cannot be read, and clears it once a later check (after a profile save) succeeds
