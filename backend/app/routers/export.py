import csv
import io
import json
import logging
import tempfile
import xml.etree.ElementTree as ET
import zipfile
from datetime import date, datetime, timezone
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from openpyxl.utils.exceptions import InvalidFileException
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import UploadFile
from sqlalchemy.orm import joinedload

from app.models.flight import Flight
from app.models.flight_requirement import FlightRequirement, FlightRequirementLapse, FlightRequirementResult
from app.services.local_time import display_zone, stamped_on_or_after, stamped_on_or_before
from app.services.pilot_contacts import hides_contacts, redact_audit_changes, redact_audit_details
from app.services.requirement_results import overall_totals, per_model_text
from app.models.pilot import Pilot
from app.models.vehicle import Vehicle
from app.models.vehicle_registration import VehicleRegistration
from app.models.maintenance import MaintenanceRecord
from app.models.certification import PilotCertification, CertificationType
from app.models.training_log import TrainingLog
from app.models.training_log_pilot import TrainingLogPilot
from app.models.mission_log import MissionLog
from app.models.mission_log_pilot import MissionLogPilot
from app.models.battery import Battery
from app.models.controller import Controller
from app.models.dock import Dock
from app.models.sensor import SensorPackage
from app.models.attachment import Attachment
from app.models.other_equipment import OtherEquipment
from app.models.user import User
from app.config import settings
from app.constants import APP_TITLE, FILE_TOO_LARGE, ROW_NOT_IMPORTED
from app.logsafe import for_log
from app.deps import AdminForm, DBSession
from app.routers.auth import require_permission
from app.services.audit import log_action
from app.services.audit_capture import machine_run
from app.services.flight_scope import live_flight_clause, vehicle_flight_totals
from app.services.permissions import can
from app.services.import_service import ImportTooLarge
from app.responses import responses

router = APIRouter(prefix="/api/export", tags=["export"])

logger = logging.getLogger(__name__)

# Every export needs reports.export (ExportUser) and the view key of what it holds.
ExportUser = Annotated[User, Depends(require_permission("reports.export"))]
FlightsView = Annotated[User, Depends(require_permission("flights.view"))]
FleetView = Annotated[User, Depends(require_permission("fleet.view"))]
LogsView = Annotated[User, Depends(require_permission("logs.view"))]
PilotsManage = Annotated[User, Depends(require_permission("pilots.manage"))]
MaintenanceView = Annotated[User, Depends(require_permission("maintenance.view"))]
ChecklistsView = Annotated[User, Depends(require_permission("checklists.view"))]
CertificationsView = Annotated[User, Depends(require_permission("certifications.view"))]
IncidentsView = Annotated[User, Depends(require_permission("incidents.view"))]
FlightPlansView = Annotated[User, Depends(require_permission("flight_plans.view"))]
AuditView = Annotated[User, Depends(require_permission("audit.view"))]
RequirementsView = Annotated[User, Depends(require_permission("requirements.view"))]

CSV_MEDIA_TYPE = "text/csv"

# Hard cap on rows in a single CSV export. Generous so normal exports are
# unaffected; protects against an unbounded query streaming the whole table.
MAX_EXPORT_ROWS = 50000

# Leading characters that spreadsheet apps interpret as the start of a formula.
_CSV_INJECTION_PREFIXES = ("=", "+", "-", "@", "\t", "\r", "\n")


def _csv_safe(value):
    """Neutralize CSV formula injection in user-controlled text fields.

    Prefixes a leading apostrophe to any string cell beginning with a
    formula trigger character (= + - @ tab CR LF), also after leading spaces. Non-string values pass
    through unchanged.
    """
    if isinstance(value, str):
        stripped = value.lstrip(" ")
        if stripped and stripped[0] in _CSV_INJECTION_PREFIXES:
            return "'" + value
    return value


def _cap_rows(rows: list, export_name: str) -> list:
    """Truncate an export result set to MAX_EXPORT_ROWS, logging a warning."""
    if len(rows) > MAX_EXPORT_ROWS:
        logger.warning(
            "%s export truncated: %d rows exceeds cap of %d",
            export_name, len(rows), MAX_EXPORT_ROWS,
        )
        return rows[:MAX_EXPORT_ROWS]
    return rows

# CSV column header constants (S1192 - duplicated strings)
COL_CASE_NUMBER = "Case Number"
COL_ENTITY_TYPE = "Entity Type"
COL_ENTITY_ID = "Entity ID"
COL_DURATION_S = "Duration (s)"
COL_TAKEOFF_LAT = "Takeoff Lat"
COL_TAKEOFF_LON = "Takeoff Lon"
COL_MAX_ALTITUDE_M = "Max Altitude (m)"
COL_MAX_SPEED_MPS = "Max Speed (m/s)"
# Skydio flight-list export / import header tokens (used for round-trip).
SKYDIO_FLIGHT_ID_COL = "Flight ID"
SKYDIO_LOCAL_TAKEOFF_COL = "Local Takeoff Time"
EXCEL_EXTENSIONS = ('.xlsx', '.xls')


def _csv_fmt_utc(dt):
    """A stored (already-UTC) datetime rendered as-is, or empty."""
    return dt.strftime("%Y-%m-%d %H:%M") if dt else ""


def _csv_fmt_local(dt, local_tz, fmt="%Y-%m-%d %H:%M"):
    """A stored UTC datetime converted to the configured local zone, or empty."""
    if not dt:
        return ""
    from datetime import timezone
    return dt.replace(tzinfo=timezone.utc).astimezone(local_tz).strftime(fmt)


def _csv_eq(v):
    """Equipment field: 'N/A' when empty (matches the Skydio export)."""
    return v if v else "N/A"


def _flight_csv_row(f, local_tz, with_email: bool = True):
    """One flights-export row in the Skydio column order. The pilot column is
    the email (what the importer matches on) unless the caller may not see it."""
    pilot_str = ""
    if f.pilot:
        name = f"{f.pilot.first_name or ''} {f.pilot.last_name or ''}".strip()
        pilot_str = (f.pilot.email if with_email else None) or name
    vehicle_str = f.vehicle.serial_number if f.vehicle and f.vehicle.serial_number else ""
    return [
        _csv_safe(f.external_id or ""),
        _csv_safe(vehicle_str),
        _csv_safe(pilot_str),
        _csv_fmt_local(f.takeoff_time, local_tz),
        _csv_fmt_utc(f.takeoff_time),
        _csv_safe(f.takeoff_address or ""),
        f.takeoff_lat if f.takeoff_lat is not None else "",
        f.takeoff_lon if f.takeoff_lon is not None else "",
        _csv_fmt_utc(f.landing_time),
        f.duration_seconds if f.duration_seconds is not None else "",
        _csv_safe(_csv_eq(f.battery_serial)),
        _csv_safe(_csv_eq(f.sensor_package)),
        _csv_safe(_csv_eq(f.attachment_top)),
        _csv_safe(_csv_eq(f.attachment_bottom)),
        _csv_safe(_csv_eq(f.attachment_left)),
        _csv_safe(_csv_eq(f.attachment_right)),
        _csv_safe(_csv_eq(f.carrier)),
        _csv_safe(f.purpose or ""),
        f.date.isoformat() if f.date else "",
        _csv_safe(f.case_number or ""),
        _csv_safe(f.notes or ""),
    ]


@router.get("/flights/csv")
def export_flights_csv(
    db: DBSession,
    user: ExportUser,
    _view: FlightsView,
    date_from: date | None = None,
    date_to: date | None = None,
    pilot_id: int | None = None,
    vehicle_id: int | None = None,
    purpose: str | None = None,
    review_status: str | None = None,
    search: str | None = None):
    """Export flights as CSV in the Skydio flight-list column order (plus Purpose).

    Takes the Flights page's filters, so the file holds the flights in view.

    Columns match the Skydio Cloud export so the file round-trips through the
    Skydio importer, with Purpose, Date, Case Number and Notes appended at the
    end (Date keeps the day of a flight entered without a takeoff time). Equipment slots use
    "N/A" when empty, matching the Skydio convention. Takeoff and Land are the
    stored UTC values; Local Takeoff Time is converted to the configured
    display timezone.
    """
    local_tz = display_zone(db)
    with_email = not hides_contacts(db, user)

    from app.routers.flights import filtered_flights
    q = filtered_flights(db, pilot_id, vehicle_id, purpose, date_from, date_to, review_status, search)
    q = q.options(joinedload(Flight.pilot), joinedload(Flight.vehicle))
    flights = _cap_rows(q.order_by(Flight.date.desc()).all(), "flights")

    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow([
        SKYDIO_FLIGHT_ID_COL, "Vehicle", "Pilot", SKYDIO_LOCAL_TAKEOFF_COL, "Takeoff",
        "Takeoff Address", "Takeoff Latitude", "Takeoff Longitude",
        "Land", "Duration (seconds)", "Battery", "Sensor Package",
        "Attachment (TOP)", "Attachment (BOTTOM)", "Attachment (LEFT)",
        "Attachment (RIGHT)", "Carrier(s)", "Purpose", "Date", "Case Number", "Notes",
    ])
    for f in flights:
        writer.writerow(_flight_csv_row(f, local_tz, with_email))

    output.seek(0)
    return StreamingResponse(
        iter([output.getvalue()]),
        media_type=CSV_MEDIA_TYPE,
        headers={"Content-Disposition": "attachment; filename=flights_export.csv"},
    )


# Contact details for the whole roster in one file: pilots.manage only, on the
# record, and blank without pilots.contacts.
@router.get("/pilots/csv", responses=responses(401, 403))
def export_pilots_csv(db: DBSession, user: ExportUser, _manage: PilotsManage):
    with_contacts = not hides_contacts(db, user)
    pilots = _cap_rows(db.query(Pilot).order_by(Pilot.last_name).all(), "pilots")
    log_action(db, user.id, user.display_name, "export", "pilot", details=f"pilots.csv, {len(pilots)} rows")
    db.commit()
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(["First Name", "Last Name", "Email", "Phone", "Badge Number", "Status", "Notes"])
    for p in pilots:
        writer.writerow([
            _csv_safe(p.first_name), _csv_safe(p.last_name),
            _csv_safe(p.email or "") if with_contacts else "",
            _csv_safe(p.phone or "") if with_contacts else "",
            _csv_safe(p.badge_number or ""), _csv_safe(p.status), _csv_safe(p.notes or ""),
        ])
    output.seek(0)
    return StreamingResponse(
        iter([output.getvalue()]),
        media_type=CSV_MEDIA_TYPE,
        headers={"Content-Disposition": "attachment; filename=pilots_export.csv"},
    )


@router.get("/requirements/{requirement_id}/csv", responses=responses(401, 403, 404))
def export_requirement_csv(requirement_id: int, db: DBSession, user: ExportUser, _view: RequirementsView,
                           pilot_id: int | None = None):
    """A requirement's saved results, one row per pilot and period, then its
    lapses, one row each; only one pilot's with ``pilot_id``."""
    req = db.query(FlightRequirement).filter(FlightRequirement.id == requirement_id).first()
    if req is None:
        raise HTTPException(status_code=404, detail="Requirement not found")
    q = db.query(FlightRequirementResult, Pilot).join(
        Pilot, Pilot.id == FlightRequirementResult.pilot_id).filter(
        FlightRequirementResult.requirement_id == requirement_id,
        FlightRequirementResult.saved_at.isnot(None))
    filename = f"requirement_{requirement_id}"
    lapses_q = db.query(FlightRequirementLapse, Pilot).join(Pilot, Pilot.id == FlightRequirementLapse.pilot_id).filter(
        FlightRequirementLapse.requirement_id == requirement_id)
    if pilot_id is not None:
        q = q.filter(FlightRequirementResult.pilot_id == pilot_id)
        lapses_q = lapses_q.filter(FlightRequirementLapse.pilot_id == pilot_id)
        filename += f"_pilot_{pilot_id}"
    results = _cap_rows(q.order_by(FlightRequirementResult.period_start, Pilot.last_name, Pilot.first_name).all(),
                        "requirement results")
    lapses = _cap_rows(lapses_q.order_by(FlightRequirementLapse.lapsed_on, Pilot.last_name, Pilot.first_name).all(),
                       "requirement lapses")
    log_action(db, user.id, user.display_name, "export", "flight_requirement", requirement_id,
               f"{filename}.csv, {len(results) + len(lapses)} rows")
    db.commit()
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(["Requirement", "Period start", "Period end", "Pilot", "Status", "Minutes", "Flights",
                     "Per model", "Excused reason"])
    for row, pilot in results:
        overall = overall_totals(row.totals)
        writer.writerow([
            _csv_safe(req.name), row.period_start, row.period_end, _csv_safe(pilot.full_name), row.status,
            overall["minutes"], overall["flights"], _csv_safe(per_model_text(row.totals)),
            _csv_safe(row.excused_reason or ""),
        ])
    for lapse, pilot in lapses:
        writer.writerow([_csv_safe(req.name), lapse.lapsed_on, lapse.recovered_on or "", _csv_safe(pilot.full_name),
                         "lapsed", "", "", "", ""])
    return StreamingResponse(
        iter([output.getvalue()]),
        media_type=CSV_MEDIA_TYPE,
        headers={"Content-Disposition": f"attachment; filename={filename}_export.csv"},
    )


@router.get("/vehicles/csv", responses=responses(401))
def export_vehicles_csv(db: DBSession, user: ExportUser, _view: FleetView):
    vehicles = _cap_rows(db.query(Vehicle).order_by(Vehicle.manufacturer).all(), "vehicles")
    # Counted flights, the same scope as the vehicle stats; blank without flights.view.
    totals = vehicle_flight_totals(db) if can(db, user, "flights.view") else None
    # FAA Reg is the current registration's number, as on the Fleet page, with
    # the legacy field as the fallback (and the only source without registrations.view).
    current_regs = {}
    if can(db, user, "registrations.view"):
        current_regs = {r.vehicle_id: r.registration_number for r in db.query(VehicleRegistration).filter(
            VehicleRegistration.is_current.is_(True)).all()}
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(["Serial", "Manufacturer", "Model", "Nickname", "FAA Reg", "Status", "Flights", "Hours",
                     "Acquired", "Decommissioned", "Hourly Operating Cost"])
    for v in vehicles:
        flights, hours = totals.get(v.id, (0, 0.0)) if totals is not None else ("", None)
        writer.writerow([
            _csv_safe(v.serial_number), _csv_safe(v.manufacturer), _csv_safe(v.model),
            _csv_safe(v.nickname or ""), _csv_safe(current_regs.get(v.id) or v.faa_registration or ""),
            _csv_safe(v.status), flights, round(hours, 1) if hours is not None else "",
            v.acquired_date or "", v.decommissioned_date or "",
            "" if v.hourly_operating_cost is None else f"{v.hourly_operating_cost:.2f}",
        ])
    output.seek(0)
    return StreamingResponse(
        iter([output.getvalue()]),
        media_type=CSV_MEDIA_TYPE,
        headers={"Content-Disposition": "attachment; filename=vehicles_export.csv"},
    )


# Six fleet tabs export the same shape, so they share one builder rather than
# six near-identical endpoints: the formula-injection guard and the row cap stay
# in a single place, and a new equipment type is a spec rather than a copy.
#
# Each entry is (model, order column, label, columns). The label is a literal
# rather than the URL path parameter: it feeds the log line and the download
# filename, and user-controlled data should reach neither.
EQUIPMENT_EXPORTS = {
    "batteries": (Battery, Battery.serial_number, "batteries", [
        ("Serial", "serial_number"), ("Nickname", "nickname"),
        ("Manufacturer", "manufacturer"), ("Model", "model"),
        ("Vehicle Model", "vehicle_model"), ("Cycles", "cycle_count"),
        ("Health %", "health_pct"), ("Status", "status"),
        ("Acquired", "acquired_date"), ("Decommissioned", "decommissioned_date"),
    ]),
    "controllers": (Controller, Controller.serial_number, "controllers", [
        ("Serial", "serial_number"), ("Nickname", "nickname"),
        ("Manufacturer", "manufacturer"), ("Model", "model"), ("Status", "status"),
        ("Acquired", "acquired_date"), ("Decommissioned", "decommissioned_date"),
    ]),
    "docks": (Dock, Dock.serial_number, "docks", [
        ("Serial", "serial_number"), ("Name", "name"),
        ("Location", "location_name"), ("Status", "status"),
        ("Acquired", "acquired_date"), ("Decommissioned", "decommissioned_date"),
    ]),
    "sensors": (SensorPackage, SensorPackage.serial_number, "sensors", [
        ("Serial", "serial_number"), ("Name", "name"), ("Type", "type"),
        ("Manufacturer", "manufacturer"), ("Model", "model"), ("Status", "status"),
        ("Acquired", "acquired_date"), ("Decommissioned", "decommissioned_date"),
    ]),
    "attachments": (Attachment, Attachment.serial_number, "attachments", [
        ("Serial", "serial_number"), ("Name", "name"), ("Type", "type"),
        ("Manufacturer", "manufacturer"), ("Model", "model"), ("Status", "status"),
        ("Acquired", "acquired_date"), ("Decommissioned", "decommissioned_date"),
    ]),
    "other-equipment": (OtherEquipment, OtherEquipment.name, "other_equipment", [
        ("Name", "name"), ("Category", "category"), ("Serial", "serial_number"),
        ("Status", "status"), ("Acquired", "acquired_date"),
        ("Decommissioned", "decommissioned_date"),
    ]),
}


# Namespaced under /fleet/ deliberately. A bare /{equipment_type}/csv would be a
# catch-all registered before the named CSV routes below it and would swallow
# every one of them, and any future named route added underneath.
@router.get("/fleet/{equipment_type}/csv", responses=responses(401, 404))
def export_equipment_csv(equipment_type: str, db: DBSession, user: ExportUser, _view: FleetView):
    """Export one fleet equipment table as CSV.

    Deliberately exports the whole table rather than whatever the Fleet page is
    currently filtered to: the page's status filter is a viewing convenience,
    and an export silently missing retired kit would be a poor audit record.
    """
    spec = EQUIPMENT_EXPORTS.get(equipment_type)
    if not spec:
        raise HTTPException(404, "Unknown equipment type")
    model_class, order_col, label, columns = spec

    rows = _cap_rows(db.query(model_class).order_by(order_col).all(), label)
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow([header for header, _ in columns])
    for row in rows:
        # Blank only when empty: a zero is written as 0.
        values = [getattr(row, attr, None) for _, attr in columns]
        writer.writerow([_csv_safe("" if v is None else v) for v in values])
    output.seek(0)
    return StreamingResponse(
        iter([output.getvalue()]),
        media_type=CSV_MEDIA_TYPE,
        headers={"Content-Disposition": f"attachment; filename={label}_export.csv"},
    )


@router.get("/maintenance/csv")
def export_maintenance_csv(
    db: DBSession,
    user: ExportUser,
    _view: MaintenanceView,
    date_from: date | None = None,
    date_to: date | None = None,
    entity_type: str | None = None):
    q = db.query(MaintenanceRecord)
    if date_from:
        q = q.filter(MaintenanceRecord.performed_date >= date_from)
    if date_to:
        q = q.filter(MaintenanceRecord.performed_date <= date_to)
    if entity_type:
        q = q.filter(MaintenanceRecord.entity_type == entity_type)
    records = _cap_rows(q.order_by(MaintenanceRecord.performed_date.desc()).all(), "maintenance")

    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow([
        COL_ENTITY_TYPE, COL_ENTITY_ID, "Maintenance Type", "Description",
        "Performed By", "Performed Date", "Next Due Date", "Cost", "Notes",
    ])
    for r in records:
        writer.writerow([
            _csv_safe(r.entity_type), r.entity_id, _csv_safe(r.maintenance_type), _csv_safe(r.description or ""),
            _csv_safe(r.performed_by or ""), r.performed_date or "", r.next_due_date or "",
            r.cost or "", _csv_safe(r.notes or ""),
        ])
    output.seek(0)
    return StreamingResponse(
        iter([output.getvalue()]),
        media_type=CSV_MEDIA_TYPE,
        headers={"Content-Disposition": "attachment; filename=maintenance_export.csv"},
    )


@router.get("/checklists/csv", responses=responses(401))
def export_checklists_csv(db: DBSession, user: ExportUser, _view: ChecklistsView):
    from app.models.checklist import ChecklistCompletion, ChecklistTemplate
    completions = _cap_rows(
        db.query(ChecklistCompletion).order_by(ChecklistCompletion.completed_at.desc()).all(),
        "checklists",
    )

    local_tz = display_zone(db)
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(["Date", "Pilot", "Vehicle", "Template", "Passed", "Notes"])
    for c in completions:
        pilot = db.query(Pilot).filter(Pilot.id == c.pilot_id).first()
        vehicle = db.query(Vehicle).filter(Vehicle.id == c.vehicle_id).first() if c.vehicle_id else None
        template = db.query(ChecklistTemplate).filter(ChecklistTemplate.id == c.template_id).first()
        writer.writerow([
            _csv_fmt_local(c.completed_at, local_tz),
            _csv_safe(pilot.full_name) if pilot else "",
            _csv_safe(f"{vehicle.manufacturer} {vehicle.model}") if vehicle else "",
            _csv_safe(template.name) if template else "",
            "Yes" if c.all_passed else "No",
            _csv_safe(c.notes or ""),
        ])
    output.seek(0)
    return StreamingResponse(
        iter([output.getvalue()]),
        media_type=CSV_MEDIA_TYPE,
        headers={"Content-Disposition": "attachment; filename=checklists_export.csv"},
    )


@router.get("/certifications/csv")
def export_certifications_csv(
    db: DBSession,
    user: ExportUser,
    _view: CertificationsView,
    pilot_id: int | None = None,
    status: str | None = None):
    q = db.query(PilotCertification)
    if pilot_id:
        q = q.filter(PilotCertification.pilot_id == pilot_id)
    if status:
        q = q.filter(PilotCertification.status == status)
    certs = _cap_rows(q.all(), "certifications")

    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow([
        "Pilot", "Certification", "Category", "Status",
        "Issue Date", "Expiration Date", "Certificate Number", "Notes",
    ])
    for c in certs:
        pilot = db.query(Pilot).filter(Pilot.id == c.pilot_id).first()
        cert_type = db.query(CertificationType).filter(CertificationType.id == c.certification_type_id).first()
        writer.writerow([
            _csv_safe(pilot.full_name) if pilot else "",
            _csv_safe(cert_type.name) if cert_type else "",
            _csv_safe(cert_type.category) if cert_type else "",
            _csv_safe(c.status),
            c.issue_date or "", c.expiration_date or "",
            _csv_safe(c.certificate_number or ""), _csv_safe(c.notes or ""),
        ])
    output.seek(0)
    return StreamingResponse(
        iter([output.getvalue()]),
        media_type=CSV_MEDIA_TYPE,
        headers={"Content-Disposition": "attachment; filename=certifications_export.csv"},
    )


@router.get("/training-logs/csv")
def export_training_logs_csv(
    db: DBSession,
    user: ExportUser,
    _view: LogsView,
    date_from: date | None = None,
    date_to: date | None = None,
    pilot_id: int | None = None,
    training_type: str | None = None):
    q = db.query(TrainingLog)
    if date_from:
        q = q.filter(TrainingLog.date >= date_from)
    if date_to:
        q = q.filter(TrainingLog.date <= date_to)
    if pilot_id:
        q = q.join(TrainingLogPilot).filter(TrainingLogPilot.pilot_id == pilot_id)
    if training_type:
        q = q.filter(TrainingLog.training_type == training_type)
    logs = _cap_rows(q.order_by(TrainingLog.date.desc()).all(), "training_logs")

    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow([
        "Date", "Title", "Training Type", "Instructor", "Location",
        "Man Hours", "Outcome", "Pilots", "Description", "Notes",
    ])
    for t in logs:
        pilot_names = []
        for tp in t.pilots:
            p = db.query(Pilot).filter(Pilot.id == tp.pilot_id).first()
            if p:
                pilot_names.append(p.full_name)
        writer.writerow([
            t.date, _csv_safe(t.title), _csv_safe(t.training_type), _csv_safe(t.instructor or ""),
            _csv_safe(t.location or ""), t.man_hours, _csv_safe(t.outcome),
            _csv_safe("; ".join(pilot_names)), _csv_safe(t.description or ""), _csv_safe(t.notes or ""),
        ])
    output.seek(0)
    return StreamingResponse(
        iter([output.getvalue()]),
        media_type=CSV_MEDIA_TYPE,
        headers={"Content-Disposition": "attachment; filename=training_logs_export.csv"},
    )


@router.get("/mission-logs/csv")
def export_mission_logs_csv(
    db: DBSession,
    user: ExportUser,
    _view: LogsView,
    date_from: date | None = None,
    date_to: date | None = None,
    pilot_id: int | None = None):
    q = db.query(MissionLog)
    if date_from:
        q = q.filter(MissionLog.date >= date_from)
    if date_to:
        q = q.filter(MissionLog.date <= date_to)
    if pilot_id:
        q = q.join(MissionLogPilot).filter(MissionLogPilot.pilot_id == pilot_id)
    logs = _cap_rows(q.order_by(MissionLog.date.desc()).all(), "mission_logs")

    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow([
        "Date", "Title", "Reason", "Location", COL_CASE_NUMBER,
        "Man Hours", "Status", "Pilots", "Description", "Notes",
    ])
    for m in logs:
        pilot_names = []
        for mp in m.pilots:
            p = db.query(Pilot).filter(Pilot.id == mp.pilot_id).first()
            if p:
                pilot_names.append(p.full_name)
        writer.writerow([
            m.date, _csv_safe(m.title), _csv_safe(m.reason or ""), _csv_safe(m.location or ""),
            _csv_safe(m.case_number or ""), m.man_hours, _csv_safe(m.status),
            _csv_safe("; ".join(pilot_names)), _csv_safe(m.description or ""), _csv_safe(m.notes or ""),
        ])
    output.seek(0)
    return StreamingResponse(
        iter([output.getvalue()]),
        media_type=CSV_MEDIA_TYPE,
        headers={"Content-Disposition": "attachment; filename=mission_logs_export.csv"},
    )


def _incident_csv_row(inc, db):
    """One incidents-export row."""
    pilot = db.query(Pilot).filter(Pilot.id == inc.pilot_id).first() if inc.pilot_id else None
    return [
        inc.date, _csv_safe(inc.title), _csv_safe(pilot.full_name) if pilot else "",
        _csv_safe(getattr(inc, 'report_type', 'incident') or 'incident'),
        _csv_safe(inc.severity), _csv_safe(inc.category), _csv_safe(inc.description or ""),
        _csv_safe(inc.location or ""), _csv_safe(inc.status), _csv_safe(inc.resolution or ""),
        "Yes" if inc.equipment_grounded else "No",
        _csv_safe(inc.damage_description or ""), inc.estimated_cost or "", _csv_safe(inc.notes or ""),
    ]


@router.get("/incidents/csv")
def export_incidents_csv(
    db: DBSession,
    user: ExportUser,
    _view: IncidentsView,
    date_from: date | None = None,
    date_to: date | None = None,
    report_type: str | None = None):
    from app.models.incident import Incident
    q = db.query(Incident)
    if date_from:
        q = q.filter(Incident.date >= date_from)
    if date_to:
        q = q.filter(Incident.date <= date_to)
    if report_type:
        q = q.filter(Incident.report_type == report_type)
    incidents = _cap_rows(q.order_by(Incident.date.desc()).all(), "incidents")

    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow([
        "Date", "Title", "Pilot", "Report Type", "Severity", "Category", "Description",
        "Location", "Status", "Resolution", "Equipment Grounded",
        "Damage Description", "Estimated Cost", "Notes",
    ])
    for inc in incidents:
        writer.writerow(_incident_csv_row(inc, db))
    output.seek(0)
    return StreamingResponse(
        iter([output.getvalue()]),
        media_type=CSV_MEDIA_TYPE,
        headers={"Content-Disposition": "attachment; filename=incidents_export.csv"},
    )


def _flight_plan_csv_row(p, db, local_tz):
    """One flight-plans-export row; the planned time in the unit's local time."""
    pilot = db.query(Pilot).filter(Pilot.id == p.pilot_id).first() if p.pilot_id else None
    vehicle = db.query(Vehicle).filter(Vehicle.id == p.vehicle_id).first() if p.vehicle_id else None
    return [
        _csv_safe(p.title), _csv_fmt_local(p.date_planned, local_tz),
        _csv_safe(pilot.full_name) if pilot else "",
        _csv_safe(f"{vehicle.manufacturer} {vehicle.model}") if vehicle else "",
        _csv_safe(p.location or ""), _csv_safe(p.purpose or ""), _csv_safe(p.case_number or ""),
        _csv_safe(p.status), p.max_altitude_planned or "", p.estimated_duration_min or "",
        _csv_safe(p.notes or ""),
    ]


@router.get("/flight-plans/csv")
def export_flight_plans_csv(
    db: DBSession,
    user: ExportUser,
    _view: FlightPlansView,
    date_from: date | None = None,
    date_to: date | None = None):
    from app.models.flight_approval import FlightPlan
    local_tz = display_zone(db)
    q = db.query(FlightPlan)
    if date_from:
        q = q.filter(stamped_on_or_after(FlightPlan.date_planned, date_from, local_tz))
    if date_to:
        q = q.filter(stamped_on_or_before(FlightPlan.date_planned, date_to, local_tz))
    plans = _cap_rows(q.order_by(FlightPlan.date_planned.desc()).all(), "flight_plans")

    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow([
        "Title", "Date Planned", "Pilot", "Vehicle", "Location", "Purpose",
        COL_CASE_NUMBER, "Status", "Max Altitude", "Est Duration (min)", "Notes",
    ])
    for p in plans:
        writer.writerow(_flight_plan_csv_row(p, db, local_tz))
    output.seek(0)
    return StreamingResponse(
        iter([output.getvalue()]),
        media_type=CSV_MEDIA_TYPE,
        headers={"Content-Disposition": "attachment; filename=flight_plans_export.csv"},
    )


AUDIT_CSV_BATCH = 500
_EMPTY = "(empty)"


def _change_text(change):
    """One field's change as text. Pairs read ``old -> new``; other values,
    such as the bulk and machine summaries, are shown as they are."""
    if isinstance(change, dict) and ("old" in change or "new" in change):
        old, new = change.get("old"), change.get("new")
        return f"{_EMPTY if old is None else old} -> {_EMPTY if new is None else new}"
    if isinstance(change, (dict, list)):
        return json.dumps(change, default=str)
    return str(change)


def _changes_text(changes):
    """All of an entry's changes as one cell, whatever shape they were stored in."""
    if not changes:
        return ""
    if not isinstance(changes, dict):
        return _change_text(changes)
    return "; ".join(f"{field}: {_change_text(change)}" for field, change in changes.items())


def _audit_csv_row(log, local_tz, hide):
    changes = redact_audit_changes(log.changes) if hide else log.changes
    return [
        _csv_fmt_local(log.created_at, local_tz, "%Y-%m-%d %H:%M:%S"),
        _csv_safe(log.user_name or ""), _csv_safe(log.user_username or ""),
        _csv_safe(log.action), _csv_safe(log.entity_type),
        log.entity_id or "", _csv_safe(log.entity_name or ""),
        _csv_safe((redact_audit_details(log.details) if hide else log.details) or ""),
        _csv_safe(_changes_text(changes)),
        _csv_safe(log.ip_address or ""),
        "Yes" if log.imported else "No",
    ]


def _audit_csv_stream(query, local_tz, hide):
    """The CSV in pieces, a batch of rows at a time, so the whole log is never
    held in memory."""
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow([
        "Timestamp", "User", "Username", "Action", COL_ENTITY_TYPE, COL_ENTITY_ID,
        "Entity Name", "Details", "Changes", "IP Address", "Imported",
    ])
    for count, log in enumerate(query.yield_per(AUDIT_CSV_BATCH), start=1):
        writer.writerow(_audit_csv_row(log, local_tz, hide))
        if count % AUDIT_CSV_BATCH == 0:
            yield buffer.getvalue()
            buffer.seek(0)
            buffer.truncate()
    yield buffer.getvalue()


@router.get("/audit/csv")
def export_audit_csv(
    db: DBSession,
    user: ExportUser,
    _view: AuditView,
    date_from: date | None = None,
    date_to: date | None = None,
    user_id: int | None = None,
    entity_type: str | None = None,
    action: str | None = None):
    """The audit log as CSV, with the Audit Log page's filters."""
    from app.models.audit_log import AuditLog
    from app.routers.audit import filtered_audit_logs
    local_tz = display_zone(db)
    q = filtered_audit_logs(db, entity_type=entity_type, user_id=user_id, action=action,
                            date_from=date_from, date_to=date_to)
    filters = {"date_from": date_from, "date_to": date_to, "user_id": user_id,
               "entity_type": entity_type, "action": action}
    shown = ", ".join(f"{k}={v}" for k, v in filters.items() if v not in (None, ""))
    # The file holds the log as it stood when asked for, not this export's own entry.
    from sqlalchemy import func
    q = q.filter(AuditLog.id <= (db.query(func.max(AuditLog.id)).scalar() or 0))
    log_action(db, user.id, user.display_name, "export", "audit_log",
               details=f"audit_log_export.csv, {shown or 'all entries'}")
    db.commit()
    q = q.order_by(AuditLog.created_at.desc(), AuditLog.id.desc()).execution_options(stream_results=True)
    return StreamingResponse(
        _audit_csv_stream(q, local_tz, hides_contacts(db, user)),
        media_type=CSV_MEDIA_TYPE,
        headers={"Content-Disposition": "attachment; filename=audit_log_export.csv"},
    )


def _equipment_checkout_csv_row(c, db, local_tz):
    """One equipment-checkouts-export row. Out and in are server-stamped (UTC);
    the expected return is a wall-clock time someone typed in."""
    pilot_out = db.query(Pilot).filter(Pilot.id == c.checked_out_by_id).first() if c.checked_out_by_id else None
    return [
        _csv_safe(c.entity_type), _csv_safe(c.entity_name or ""),
        _csv_safe(pilot_out.full_name) if pilot_out else "",
        _csv_fmt_local(c.checked_out_at, local_tz),
        c.expected_return.strftime("%Y-%m-%d %H:%M") if c.expected_return else "",
        _csv_fmt_local(c.checked_in_at, local_tz),
        _csv_safe(c.condition_out or ""), _csv_safe(c.condition_in or ""),
        _csv_safe(c.notes_out or ""), _csv_safe(c.notes_in or ""),
    ]


@router.get("/equipment-checkouts/csv")
def export_equipment_checkouts_csv(
    db: DBSession,
    user: ExportUser,
    _view: FleetView,
    date_from: date | None = None,
    date_to: date | None = None):
    from app.models.equipment_checkout import EquipmentCheckout
    local_tz = display_zone(db)
    q = db.query(EquipmentCheckout)
    if date_from:
        q = q.filter(stamped_on_or_after(EquipmentCheckout.checked_out_at, date_from, local_tz))
    if date_to:
        q = q.filter(stamped_on_or_before(EquipmentCheckout.checked_out_at, date_to, local_tz))
    checkouts = _cap_rows(q.order_by(EquipmentCheckout.checked_out_at.desc()).all(), "equipment_checkouts")

    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow([
        COL_ENTITY_TYPE, "Entity Name", "Checked Out By", "Checked Out At",
        "Expected Return", "Checked In At", "Condition Out", "Condition In",
        "Notes Out", "Notes In",
    ])
    for c in checkouts:
        writer.writerow(_equipment_checkout_csv_row(c, db, local_tz))
    output.seek(0)
    return StreamingResponse(
        iter([output.getvalue()]),
        media_type=CSV_MEDIA_TYPE,
        headers={"Content-Disposition": "attachment; filename=equipment_checkouts_export.csv"},
    )


def _lookup_pilot_by_name(db, full_name: str) -> int | None:
    """Look up a pilot ID by 'First Last' name string."""
    parts = full_name.split(" ", 1)
    if len(parts) != 2:
        return None
    pilot = db.query(Pilot).filter(
        Pilot.first_name == parts[0], Pilot.last_name == parts[1]
    ).first()
    return pilot.id if pilot else None


def _parse_csv_flight_row(row: dict, db) -> Flight:
    """Parse a single CSV row into a Flight object with pilot lookup."""
    date_text = (row.get("Date") or "").strip()
    flight = Flight(
        # A string here fails on insert, so every row of the app's own export
        # was refused on the way back in. A bad value fails the row by name.
        date=date.fromisoformat(date_text[:10]) if date_text else None,
        purpose=row.get("Purpose") or None,
        duration_seconds=int(row[COL_DURATION_S]) if row.get(COL_DURATION_S) else None,
        takeoff_address=row.get("Takeoff Address") or None,
        takeoff_lat=float(row[COL_TAKEOFF_LAT]) if row.get(COL_TAKEOFF_LAT) else None,
        takeoff_lon=float(row[COL_TAKEOFF_LON]) if row.get(COL_TAKEOFF_LON) else None,
        max_altitude_m=float(row[COL_MAX_ALTITUDE_M]) if row.get(COL_MAX_ALTITUDE_M) else None,
        max_speed_mps=float(row[COL_MAX_SPEED_MPS]) if row.get(COL_MAX_SPEED_MPS) else None,
        case_number=row.get(COL_CASE_NUMBER) or None,
        notes=row.get("Notes") or None,
        review_status="needs_review",
        pilot_confirmed=True,
    )
    pilot_name = row.get("Pilot", "").strip()
    if pilot_name:
        flight.pilot_id = _lookup_pilot_by_name(db, pilot_name)
    return flight


def _import_run(db, details: str, importer, *args) -> dict:
    """Run an importer as one machine run: a file's rows get one summary entry."""
    try:
        with machine_run(db, "import", "flight", details=details):
            result = importer(*args)
    except ImportTooLarge as e:
        raise HTTPException(413, str(e)) from e
    except (zipfile.BadZipFile, InvalidFileException) as e:
        raise HTTPException(400, "This file could not be read: it is not a valid Excel workbook or ZIP archive") from e
    db.commit()
    return result


def _import_flights_csv_content(db, content: bytes) -> dict:
    """Import a flights CSV: a Skydio flight-list export, or the app's own
    exported flights CSV. Synchronous; the route runs it off the event loop."""
    text = content.decode('utf-8-sig')
    reader = csv.DictReader(io.StringIO(text))
    headers = set(reader.fieldnames or [])

    # A Skydio flight-list export → full importer that creates pilots, vehicles,
    # and equipment. The app's own exported flights CSV uses different columns
    # (Date, Case Number, ...) and falls through to the round-trip path below.
    if {SKYDIO_FLIGHT_ID_COL, "Vehicle", "Pilot"} <= headers and (
        SKYDIO_LOCAL_TAKEOFF_COL in headers or "Takeoff" in headers
    ):
        from app.services.excel_import import import_skydio_csv
        return import_skydio_csv(db, content)

    imported = 0
    errors = []
    for i, row in enumerate(reader):
        try:
            flight = _parse_csv_flight_row(row, db)
            db.add(flight)
            imported += 1
        except Exception as e:
            logger.warning("Flights CSV row %d not imported: %s", i + 1, for_log(e))
            errors.append(f"Row {i+1}: {ROW_NOT_IMPORTED}")

    db.commit()
    return {"imported": imported, "errors": errors}


@router.post("/flights/import", responses=responses(400, 413))
async def import_flights_csv(
    db: DBSession,
    upload: AdminForm,
):
    file = upload.file
    if not file.filename.endswith('.csv'):
        raise HTTPException(400, "Only CSV files are supported")

    content = await file.read()
    if len(content) > settings.MAX_UPLOAD_SIZE:
        raise HTTPException(413, f"File too large. Maximum size is {settings.MAX_UPLOAD_SIZE // (1024*1024)}MB")
    return await run_in_threadpool(_import_run, db, "Flights CSV upload", _import_flights_csv_content, db, content)


@router.post("/excel/import", responses=responses(400, 413))
async def import_excel_file(
    db: DBSession,
    upload: AdminForm,
):
    """Import a Skydio export and create fleet, pilots, accessories, and flights.

    Accepts the same export as either an Excel workbook (.xlsx, multi-sheet:
    flights + pilot certifications) or a flight-list CSV. Both run the full
    Skydio importer so equipment and pilots are created, not just flights.
    """
    file = upload.file
    if not file.filename.endswith(EXCEL_EXTENSIONS + ('.csv',)):
        raise HTTPException(400, "Only Skydio .xlsx, .xls, or .csv files are supported")
    spooled = await _spool_upload(file, settings.MAX_UPLOAD_SIZE)
    try:
        content = spooled.read()
    finally:
        spooled.close()
    from app.services.excel_import import import_excel, import_skydio_csv
    importer = import_skydio_csv if file.filename.endswith('.csv') else import_excel
    return await run_in_threadpool(_import_run, db, "Skydio export upload", importer, db, content)


# Below this the upload stays in memory; above it, the spool writes to disk.
SPOOL_TO_DISK_ABOVE = 8 * 1024 * 1024


async def _spool_upload(file: UploadFile, limit: int):
    """Read an upload into a temp file, refusing it as soon as it passes `limit`.

    Reading it all with `await file.read()` and measuring afterwards means a
    client can make the server hold the whole thing before the check runs,
    which is the check doing nothing. Counting while reading rejects an
    oversized upload after one chunk instead of all of it.

    Returns a file object positioned at the start; the caller closes it.
    """
    spooled = tempfile.SpooledTemporaryFile(max_size=SPOOL_TO_DISK_ABOVE)
    total = 0
    try:
        while chunk := await file.read(1024 * 1024):
            total += len(chunk)
            if total > limit:
                raise HTTPException(413, FILE_TOO_LARGE.format(limit // (1024 * 1024)))
            # Once the spool passes SPOOL_TO_DISK_ABOVE these writes hit the
            # disk, and a synchronous write on the event loop stalls every other
            # request behind it.
            await run_in_threadpool(spooled.write, chunk)
    except BaseException:
        spooled.close()
        raise
    await run_in_threadpool(spooled.seek, 0)
    return spooled


def _import_zip_flight_logs(archive, db, do_import, get_telemetry_db, user_id: int) -> dict:
    """Bulk import flight logs from a ZIP file containing JSON files.

    Takes a file object rather than bytes: ZipFile reads entries on demand, so
    a 200MB export costs the largest single entry rather than the whole archive.
    """
    with zipfile.ZipFile(archive) as zf:
        json_files = [n for n in zf.namelist() if n.endswith('.json') and not n.startswith('__')]
        results = {"total": len(json_files), "imported": 0, "skipped": 0, "errors": []}
        for fname in json_files:
            try:
                # Refuse an entry on its declared decompressed size, before
                # reading it: an archive can be small and claim gigabytes.
                if zf.getinfo(fname).file_size > settings.MAX_ARCHIVE_ENTRY_SIZE:
                    results["errors"].append(f"{fname}: entry too large")
                    continue
                file_content = zf.read(fname)
                telemetry_db = next(get_telemetry_db())
                try:
                    result = do_import(file_content, db, telemetry_db, format_hint="airdata_json", user_id=user_id)
                finally:
                    telemetry_db.close()
                if result.get("skipped"):
                    results["skipped"] += 1
                elif result.get("error"):
                    results["errors"].append(f"{fname}: {result['error']}")
                else:
                    results["imported"] += 1
            except Exception as e:
                logger.warning("Flight log %s not imported: %s", for_log(fname), for_log(e))
                results["errors"].append(f"{fname}: {ROW_NOT_IMPORTED}")
                # Each entry commits on its own, so this drops only the failed one.
                db.rollback()
        return results


@router.post("/flights/import/log", responses=responses(400, 413))
async def import_flight_log(
    db: DBSession,
    upload: AdminForm,
    format: str = "auto",
):
    """Import a flight log file (DJI .txt, Litchi CSV, Airdata CSV/JSON, or ZIP).

    Auto-detects format from file content, or use the format parameter
    to specify explicitly. Creates a Flight record and TelemetryPoints.

    Args:
        upload: The form, whose file is the flight log (.txt, .csv, .json, or .zip).
        format: Format hint - "auto", "dji", "litchi", "airdata", or "airdata_json".

    Returns:
        Import result with flight_id, points_imported, and format_detected.
    """
    file = upload.file
    admin = upload.user
    if not file.filename.endswith(('.txt', '.csv', '.json', '.zip') + EXCEL_EXTENSIONS):
        raise HTTPException(400, "Only .txt, .csv, .json, .zip, and .xlsx files are supported")

    # An archive is a bulk import and gets its own, larger cap: it is streamed
    # to disk and its entries are read one at a time, so what it costs in memory
    # is the largest entry rather than the archive.
    is_archive = file.filename.endswith('.zip')
    limit = settings.MAX_ARCHIVE_SIZE if is_archive else settings.MAX_UPLOAD_SIZE
    spooled = await _spool_upload(file, limit)

    if is_archive:
        from app.services.flight_log_import import import_flight_log as do_import
        from app.database import get_telemetry_db
        try:
            # Off the event loop: this is minutes of synchronous parsing and
            # database work for a full export, and on the loop it would freeze
            # every other request in the app for the duration.
            return await run_in_threadpool(
                _import_run, db, "Flight log archive upload",
                _import_zip_flight_logs, spooled, db, do_import, get_telemetry_db, admin.id)
        finally:
            spooled.close()

    try:
        content = spooled.read()
    finally:
        spooled.close()
    return await run_in_threadpool(
        _import_run, db, "Flight log upload", _import_single_log, db, file.filename, content, format, admin.id)


def _import_single_log(db, filename: str, content: bytes, format: str, user_id: int) -> dict:
    """Import one uploaded log or flight list, routed by file type and header.
    Synchronous; the route runs it off the event loop."""
    # Handle Excel files — route to Excel import
    if filename.endswith(EXCEL_EXTENSIONS):
        from app.services.excel_import import import_excel
        result = import_excel(db, content)
        result["format_detected"] = "excel"
        return result

    # Skydio flight-list CSV (multi-row export) — route to the bulk Skydio
    # importer, which creates pilots/vehicles/equipment. Without this, auto-detect
    # mistakes it for single-flight Litchi telemetry.
    if filename.endswith('.csv'):
        try:
            first_line = content.decode('utf-8-sig').splitlines()[0]
        except (UnicodeDecodeError, IndexError):
            first_line = ""
        cols = {c.strip() for c in first_line.split(",")}

        # BRINC flight-list CSV (multi-row export, no telemetry). Same shape as
        # the Skydio list export, so it is routed to a bulk importer rather than
        # the single-flight log path.
        from app.services.brinc_import import is_brinc_csv
        if is_brinc_csv(cols):
            from app.services.brinc_import import import_brinc_csv
            result = import_brinc_csv(db, content)
            result["format_detected"] = "brinc_csv"
            return result

        if {SKYDIO_FLIGHT_ID_COL, "Vehicle", "Pilot"} <= cols and (SKYDIO_LOCAL_TAKEOFF_COL in cols or "Takeoff" in cols):
            from app.services.excel_import import import_skydio_csv
            result = import_skydio_csv(db, content)
            result["format_detected"] = "skydio_csv"
            return result

    from app.services.flight_log_import import import_flight_log as do_import
    from app.database import get_telemetry_db

    telemetry_db = next(get_telemetry_db())
    try:
        result = do_import(content, db, telemetry_db, format_hint=format, user_id=user_id)
    finally:
        telemetry_db.close()

    if result.get("error"):
        raise HTTPException(400, result["error"])

    return result


@router.get("/flights/{flight_id}/gpx", responses=responses(404))
def export_flight_gpx(
    flight_id: int,
    db: DBSession,
    user: ExportUser,
    _view: FlightsView,
):
    """Export a flight's telemetry as a GPX file for Google Earth / GPS tools."""
    from app.database import get_telemetry_db
    from app.models.telemetry import TelemetryPoint

    flight = db.query(Flight).filter(Flight.id == flight_id, live_flight_clause()).first()
    if not flight:
        raise HTTPException(404, "Flight not found")

    tel_db = next(get_telemetry_db())
    try:
        points = tel_db.query(TelemetryPoint).filter(
            TelemetryPoint.flight_id == flight_id
        ).order_by(TelemetryPoint.timestamp_ms).all()
    finally:
        tel_db.close()

    if not points:
        raise HTTPException(404, "No telemetry data for this flight")

    gpx = ET.Element("gpx", version="1.1", creator=APP_TITLE,
                     xmlns="http://www.topografix.com/GPX/1/1")

    metadata = ET.SubElement(gpx, "metadata")
    ET.SubElement(metadata, "name").text = f"Flight {flight.external_id or flight.id}"
    ET.SubElement(metadata, "time").text = (flight.takeoff_time or flight.created_at).isoformat()

    trk = ET.SubElement(gpx, "trk")
    ET.SubElement(trk, "name").text = f"Flight {flight.external_id or flight.id}"
    if flight.purpose:
        ET.SubElement(trk, "desc").text = flight.purpose

    trkseg = ET.SubElement(trk, "trkseg")
    for pt in points:
        if pt.lat is None or pt.lon is None:
            continue
        trkpt = ET.SubElement(trkseg, "trkpt", lat=str(pt.lat), lon=str(pt.lon))
        if pt.altitude_m is not None:
            ET.SubElement(trkpt, "ele").text = str(round(pt.altitude_m, 2))
        ts = datetime.fromtimestamp(pt.timestamp_ms / 1000, tz=timezone.utc)
        ET.SubElement(trkpt, "time").text = ts.isoformat()
        if pt.speed_mps is not None:
            extensions = ET.SubElement(trkpt, "extensions")
            ET.SubElement(extensions, "speed").text = str(round(pt.speed_mps, 2))

    xml_bytes = ET.tostring(gpx, encoding="unicode", xml_declaration=True)
    flight_date = flight.date.isoformat() if flight.date else "unknown"
    filename = f"flight_{flight_id}_{flight_date}.gpx"

    return StreamingResponse(
        io.BytesIO(xml_bytes.encode("utf-8")),
        media_type="application/gpx+xml",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'}
    )


@router.get("/flights/{flight_id}/kml", responses=responses(404))
def export_flight_kml(
    flight_id: int,
    db: DBSession,
    user: ExportUser,
    _view: FlightsView,
):
    """Export a flight's telemetry as a KML file for Google Earth."""
    from app.database import get_telemetry_db
    from app.models.telemetry import TelemetryPoint

    flight = db.query(Flight).filter(Flight.id == flight_id, live_flight_clause()).first()
    if not flight:
        raise HTTPException(404, "Flight not found")

    tel_db = next(get_telemetry_db())
    try:
        points = tel_db.query(TelemetryPoint).filter(
            TelemetryPoint.flight_id == flight_id
        ).order_by(TelemetryPoint.timestamp_ms).all()
    finally:
        tel_db.close()

    if not points:
        raise HTTPException(404, "No telemetry data for this flight")

    kml_ns = "http://www.opengis.net/kml/2.2"
    kml = ET.Element("kml", xmlns=kml_ns)
    doc = ET.SubElement(kml, "Document")
    ET.SubElement(doc, "name").text = f"Flight {flight.external_id or flight.id}"

    desc_parts = []
    if flight.purpose:
        desc_parts.append(f"Purpose: {flight.purpose}")
    if flight.date:
        desc_parts.append(f"Date: {flight.date.isoformat()}")
    if flight.duration_seconds:
        mins = flight.duration_seconds // 60
        secs = flight.duration_seconds % 60
        desc_parts.append(f"Duration: {mins}m {secs}s")
    if desc_parts:
        ET.SubElement(doc, "description").text = "\n".join(desc_parts)

    # Style for the flight path line
    style = ET.SubElement(doc, "Style", id="flightPath")
    line_style = ET.SubElement(style, "LineStyle")
    ET.SubElement(line_style, "color").text = "ff0000ff"  # Red in ABGR
    ET.SubElement(line_style, "width").text = "3"

    placemark = ET.SubElement(doc, "Placemark")
    ET.SubElement(placemark, "name").text = "Flight Path"
    ET.SubElement(placemark, "styleUrl").text = "#flightPath"

    linestring = ET.SubElement(placemark, "LineString")
    ET.SubElement(linestring, "altitudeMode").text = "absolute"

    coords = []
    for pt in points:
        if pt.lat is None or pt.lon is None:
            continue
        alt = pt.altitude_m if pt.altitude_m is not None else 0
        coords.append(f"{pt.lon},{pt.lat},{alt}")

    ET.SubElement(linestring, "coordinates").text = "\n".join(coords)

    xml_bytes = ET.tostring(kml, encoding="unicode", xml_declaration=True)
    flight_date = flight.date.isoformat() if flight.date else "unknown"
    filename = f"flight_{flight_id}_{flight_date}.kml"

    return StreamingResponse(
        io.BytesIO(xml_bytes.encode("utf-8")),
        media_type="application/vnd.google-earth.kml+xml",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'}
    )
