"""Test setup for the append-only audit log."""

from sqlalchemy import text

from app.models.audit_log import APPEND_ONLY_TRIGGERS, AuditLog


def clear_audit_log(db) -> None:
    """Empty the audit log for a test's setup. Its triggers refuse that to the
    app, so they are lifted for this one step and put back."""
    for name, _sql in APPEND_ONLY_TRIGGERS:
        db.execute(text(f"DROP TRIGGER IF EXISTS {name}"))
    db.execute(AuditLog.__table__.delete())
    for _name, sql in APPEND_ONLY_TRIGGERS:
        db.execute(text(sql))
    db.commit()
