"""Password reset, the break-glass link, the sign-in page's notice, and the admin
pages for address blocks and trusted addresses.

Everything here is under /api/auth, which no API token scope reaches.
"""

from datetime import datetime

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field

from app import database
from app.deps import AdminUser, DBSession
from app.models.sign_in import TrustedAddress
from app.models.user import User
from app.responses import responses
from app.routers.auth import _validate_password, check_sign_in_origin, complete_sign_in, hash_password
from app.schemas.user import ForgotPasswordRequest, LoginResponse, ResetPasswordRequest, TokenRequest
from app.services import auth_mail, ip_blocks, rate_limits
from app.services import password_reset as reset_service
from app.services import sign_in_policy as policy
from app.services.audit import log_action
from app.services.audit_capture import set_actor

router = APIRouter(prefix="/api/auth", tags=["auth"])

RESET_ANSWER = "If an account matches, a reset link is on its way to that account's email address."
LINK_EXPIRED = "This link has expired or was already used. Ask for a new one."


@router.get("/sign-in-info")
def sign_in_info(db: DBSession):
    """What the sign-in page states before anyone signs in: the dormant rule,
    and for how long "Trust this device" lasts (0: the box is not offered)."""
    days = policy.dormant_days(db)
    return {"dormant_days": days, "dormant_notice": policy.inactivity_notice(days) if days else None,
            "trusted_device_days": policy.trusted_device_days(db)}


def _send_reset_links(user_ids: list[int]) -> None:
    """Make and email a reset link for each account, after the answer went out,
    so how long the answer takes says nothing about whether an account matched."""
    db = database.SessionLocal()
    try:
        for user_id in user_ids:
            user = db.get(User, user_id)
            if user is None or not policy.take_attempt("reset_send", str(user.id)).ok:
                continue
            token = reset_service.issue_reset(db, user)
            log_action(db, None, "System", "password_reset_requested", "user", user.id, user.username,
                       details="Reset link emailed to the account's confirmed address")
            db.commit()
            auth_mail.send_reset_link(db, user.email, token, user.username)
    finally:
        db.close()


@router.post("/forgot-password", responses=responses(429),
             dependencies=[Depends(rate_limits.ceiling("reset-request"))])
def forgot_password(data: ForgotPasswordRequest, request: Request, background: BackgroundTasks, db: DBSession):
    """Email a reset link to the account a username or address names. Always the
    same answer, so it cannot be used to learn which accounts exist. A link
    goes only to an active account's confirmed address."""
    check_sign_in_origin(request)
    ids = [u.id for u in reset_service.reset_candidates(db, data.identifier)]
    if ids:
        background.add_task(_send_reset_links, ids)
    return {"ok": True, "message": RESET_ANSWER}


@router.post("/reset-password", responses=responses(400, 429),
             dependencies=[Depends(rate_limits.ceiling("link"))])
def reset_password(data: ResetPasswordRequest, request: Request, db: DBSession):
    """Set a new password from a reset link. Every session of the account ends,
    no device stays trusted, and a dormant lock clears. The person then signs in."""
    check_sign_in_origin(request)
    row = reset_service.find_reset(db, data.token)
    if row is None:
        raise HTTPException(400, LINK_EXPIRED)
    _validate_password(data.new_password)
    set_actor(db, db.get(User, row.user_id))
    user = reset_service.complete_reset(db, row, hash_password(data.new_password))
    if user is None:
        db.rollback()
        raise HTTPException(400, LINK_EXPIRED)
    db.commit()
    policy.clear_counts_after_reset(user.username)
    return {"ok": True, "message": "Your password is changed. Sign in with it now."}


@router.post("/sign-in-link", response_model=LoginResponse, responses=responses(400, 429),
             dependencies=[Depends(rate_limits.ceiling("link"))])
def use_sign_in_link(data: TokenRequest, request: Request, response: Response, db: DBSession):
    """Sign in with a break-glass link made on the server's command line. Skips
    the emailed code and clears a dormant lock, since whoever made it has the
    server. One use, 15 minutes, audited."""
    check_sign_in_origin(request)
    user = reset_service.use_sign_in_link(db, data.token)
    db.commit()
    if user is None:
        raise HTTPException(400, LINK_EXPIRED)
    set_actor(db, user)
    policy.unlock(db, user, "Unlocked by a sign-in link made on the server")
    return complete_sign_in(db, request, response, user,
                            details="Signed in with a one-time link made on the server's command line")


# Admin: address blocks and trusted addresses ------------------------------------

class IpBlockOut(BaseModel):
    id: int
    address: str
    level: int
    started_at: datetime
    blocked_until: datetime


class TrustedAddressIn(BaseModel):
    address: str = Field(max_length=64)
    label: str = Field(max_length=200)


class TrustedAddressOut(BaseModel):
    id: int
    network: str
    label: str
    created_at: datetime

    model_config = {"from_attributes": True}


@router.get("/ip-blocks", response_model=list[IpBlockOut])
def list_ip_blocks(_admin: AdminUser, db: DBSession):
    """Addresses blocked at sign-in right now, newest first. Admin only."""
    return [IpBlockOut(id=b.id, address=b.address, level=b.level, started_at=b.started_at,
                       blocked_until=b.blocked_until) for b in ip_blocks.active_blocks(db)]


@router.post("/ip-blocks/{block_id}/lift", responses=responses(400))
def lift_ip_block(block_id: int, admin: AdminUser):
    """End a block at once. Admin only, audited."""
    if not ip_blocks.lift_block(admin, block_id):
        raise HTTPException(400, "This block has already ended.")
    return {"ok": True}


@router.get("/trusted-addresses", response_model=list[TrustedAddressOut])
def list_trusted_addresses(_admin: AdminUser, db: DBSession):
    """Addresses and ranges never counted or blocked at sign-in. Admin only."""
    return db.query(TrustedAddress).order_by(TrustedAddress.label, TrustedAddress.network).all()


@router.post("/trusted-addresses", response_model=TrustedAddressOut, responses=responses(400, 409))
def add_trusted_address(data: TrustedAddressIn, admin: AdminUser, db: DBSession):
    """Trust an office address or range under a name. Admin only, audited. A
    block in force on it stops applying at once."""
    try:
        network = ip_blocks.trusted_network(data.address)
    except ValueError as e:
        raise HTTPException(400, str(e)) from None
    label = data.label.strip()
    if not label:
        raise HTTPException(400, "Give the address a name, such as Main office.")
    if len(label) > 80:
        raise HTTPException(400, "Keep the name to 80 characters or fewer.")
    if db.query(TrustedAddress).filter(TrustedAddress.network == network).first():
        raise HTTPException(409, "That address is already trusted.")
    row = TrustedAddress(network=network, label=label, created_by_id=admin.id, created_at=policy.now_utc())
    db.add(row)
    db.flush()
    log_action(db, admin.id, admin.display_name, "create", "trusted_address", row.id, label,
               details=f"Trusted {network} at sign-in")
    db.commit()
    db.refresh(row)
    return row


@router.delete("/trusted-addresses/{address_id}", responses=responses(404))
def remove_trusted_address(address_id: int, admin: AdminUser, db: DBSession):
    """Stop trusting a network; the sign-in limits apply to it again. Admin only, audited."""
    row = db.get(TrustedAddress, address_id)
    if row is None:
        raise HTTPException(404, "That address is no longer trusted.")
    log_action(db, admin.id, admin.display_name, "delete", "trusted_address", row.id, row.label,
               details=f"Stopped trusting {row.network} at sign-in")
    db.delete(row)
    db.commit()
    return {"ok": True}



@router.get("/sign-in-status")
def sign_in_status(_admin: AdminUser, db: DBSession):
    """Whether sign-in emails can go out. Admin only: when they cannot, the way
    in is the one-time link from the server's command line."""
    return {"smtp_configured": auth_mail.smtp_configured(db)}
