from datetime import datetime
from typing import Optional
from sqlalchemy import DDL, Boolean, Index, String, Text, Integer, ForeignKey, JSON, event, false, text, true
from sqlalchemy.orm import Mapped, mapped_column
from app.database import Base
from app.models.types import UTCDateTime

# The audit log is append-only: once sealed, an entry cannot be changed or
# removed. Entries are sealed when the transaction that wrote them commits
# (app.services.audit_capture). A restore is the one writer that suspends
# these, inside its own transaction (app.routers.backup). A migration that
# rebuilds audit_logs drops the triggers with the old table and must create
# them again; test_audit_append_only checks they exist at head.
APPEND_ONLY_TRIGGERS = (
    ("audit_logs_no_update",
     "CREATE TRIGGER audit_logs_no_update BEFORE UPDATE ON audit_logs WHEN OLD.sealed = 1 "
     "BEGIN SELECT RAISE(ABORT, 'audit_logs is append-only'); END"),
    ("audit_logs_no_delete",
     "CREATE TRIGGER audit_logs_no_delete BEFORE DELETE ON audit_logs WHEN OLD.sealed = 1 "
     "BEGIN SELECT RAISE(ABORT, 'audit_logs is append-only'); END"),
)
# Static statements, so nothing is built from a string at run time.
DROP_APPEND_ONLY_TRIGGERS = (
    "DROP TRIGGER IF EXISTS audit_logs_no_update",
    "DROP TRIGGER IF EXISTS audit_logs_no_delete",
)


class AuditLog(Base):
    __tablename__ = "audit_logs"
    __table_args__ = (
        # Keeps the startup sweep of rows a crash left open (seal_all) cheap.
        Index("ix_audit_logs_unsealed", "id", sqlite_where=text("sealed = 0")),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[Optional[int]] = mapped_column(ForeignKey("users.id"), nullable=True)
    user_name: Mapped[Optional[str]] = mapped_column(String(200), nullable=True)
    user_username: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    action: Mapped[str] = mapped_column(String(50))  # create, update, delete, login, sync, approve, deny
    entity_type: Mapped[str] = mapped_column(String(50))  # flight, pilot, vehicle, certification, etc.
    entity_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    entity_name: Mapped[Optional[str]] = mapped_column(String(300), nullable=True)
    changes: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True)  # {"field": {"old": x, "new": y}}
    ip_address: Mapped[Optional[str]] = mapped_column(String(45), nullable=True)
    details: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=datetime.utcnow, index=True)
    # True for an entry that came from a restored backup.
    imported: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    # False only while the transaction that wrote it is open (see above).
    sealed: Mapped[bool] = mapped_column(Boolean, default=True, server_default=true())


for _name, _sql in APPEND_ONLY_TRIGGERS:
    event.listen(AuditLog.__table__, "after_create", DDL(_sql).execute_if(dialect="sqlite"))
