"""Shared string constants used across multiple modules.

Centralises commonly repeated literals to reduce duplication (SonarQube S1192)
and make future changes easier.
"""

# ── HTTP error detail messages ────────────────────────────────────────────────
PILOT_NOT_FOUND = "Pilot not found"
VEHICLE_NOT_FOUND = "Vehicle not found"
FLIGHT_NOT_FOUND = "Flight not found"
DOCUMENT_NOT_FOUND = "Document not found"
INCIDENT_NOT_FOUND = "Incident not found"
RECORD_NOT_FOUND = "Record not found"
BATTERY_NOT_FOUND = "Battery not found"
CONTROLLER_NOT_FOUND = "Controller not found"
TEMPLATE_NOT_FOUND = "Template not found"
TRAINING_LOG_NOT_FOUND = "Training log not found"
MISSION_LOG_NOT_FOUND = "Mission log not found"
FLIGHT_PLAN_NOT_FOUND = "Flight plan not found"
ALERT_NOT_FOUND = "Alert not found"
USER_NOT_FOUND = "User not found"
PHOTO_NOT_FOUND = "Photo not found"
CERTIFICATION_TYPE_NOT_FOUND = "Certification type not found"
PILOT_CERTIFICATION_NOT_FOUND = "Pilot certification not found"
EQUIPMENT_QUAL_NOT_FOUND = "Equipment qualification not found"
COMPONENT_NOT_FOUND = "Component not found"
OPERATING_AUTHORITY_NOT_FOUND = "Operating authority not found"
SENSOR_NOT_FOUND = "Sensor not found"
ATTACHMENT_NOT_FOUND = "Attachment not found"
DOCK_NOT_FOUND = "Dock not found"
CHECKOUT_NOT_FOUND = "Checkout record not found"
SCHEDULE_NOT_FOUND = "Schedule not found"

ACCESS_DENIED = "Access denied"

# ── Media types ───────────────────────────────────────────────────────────────
MIME_JPEG = "image/jpeg"
MIME_PNG = "image/png"
FILE_TYPE_NOT_ALLOWED = "File type '{}' not allowed."
FILE_TOO_LARGE = "File too large. Maximum size is {}MB"
# An import row that failed; the reason goes to the server log, not the response.
ROW_NOT_IMPORTED = "could not be imported (details are in the server log)"

# ── Status / role strings ─────────────────────────────────────────────────────
STATUS_ACTIVE = "active"
STATUS_INACTIVE = "inactive"
STATUS_RETIRED = "retired"

ROLE_ADMIN = "admin"
ROLE_SUPERVISOR = "supervisor"
ROLE_PILOT = "pilot"

REVIEW_NEEDS_REVIEW = "needs_review"
REVIEW_REVIEWED = "reviewed"

# ── API provider strings ──────────────────────────────────────────────────────
PROVIDER_SKYDIO = "skydio"
API_PROVIDER_SKYDIO = "skydio"

# ── UTC / timezone ───────────────────────────────────────────────────────────
UTC_OFFSET = "+00:00"

# ── Application metadata ────────────────────────────────────────────────────
APP_TITLE = "Drone Unit Manager"

# Reported by /api/health and shown in the API docs. It is how an operator
# tells which channel a container is running: production tracks a released
# tag, staging tracks :main, and until v3.0.0 is cut those differ here.
# Bump this in the same commit as the release tag.
APP_VERSION = "3.7.2"

# ── Folder messages ──────────────────────────────────────────────────────────
FOLDER_NOT_FOUND = "Folder not found"

# ── API paths ────────────────────────────────────────────────────────────────
LOGO_VIEW_PATH = "/api/settings/logo/view"

# ── Sync messages ────────────────────────────────────────────────────────────
API_TOKEN_NOT_CONFIGURED = "API token not configured"

# Settings whose values contain secrets. Never returned to any role, and left
# out of the audit log. Backups carry them, so a restore keeps integrations.
SECRET_KEYS = {
    "skydio_api_token", "skydio_token_id",
    "smtp_password",
}

# Fixed choices accepted on write. A stored value outside them still displays
# and exports, and an edit that leaves it unchanged still saves.
INCIDENT_SEVERITIES = ("minor", "moderate", "major", "critical")
INCIDENT_STATUSES = ("open", "investigating", "resolved", "closed")
INCIDENT_REPORT_TYPES = ("incident", "success")
# The Incidents page's category lists: incident reports, then success reports.
INCIDENT_CATEGORIES = (
    "crash", "near_miss", "equipment_failure", "injury", "airspace_violation", "other",
    "missing_person_found", "suspect_located", "evidence_collected", "community_event",
    "training_success", "other_success",
)
MISSION_STATUSES = ("planned", "in_progress", "completed", "cancelled")
# The Training Log page's lists (TRAINING_TYPES and OUTCOME_OPTIONS in TrainingLogPage.jsx).
TRAINING_TYPES = ("Initial", "Recurrent", "Proficiency", "Special")
TRAINING_OUTCOMES = ("completed", "incomplete", "failed")
