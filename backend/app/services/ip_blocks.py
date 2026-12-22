# Ported from pineops/signal90 src/domain/auth/ip-block.ts, src/domain/auth/ip-key.ts and src/domain/auth/trusted-address.ts at a4c206d.
"""Address blocks at sign-in, and the trusted addresses that never get one.

Fifteen failed passwords from one client address inside the 15-minute window,
across every account, block the address: 15 minutes, then 1 hour, then 24
hours for every block after. A block that starts 24 hours or more after the
last one ended is 15 minutes again. An IPv6 address counts as its /64, since
one connection gets a whole /64 and can move inside it at will.

Private, loopback and link-local addresses are never counted or blocked: as
the client address they mean the real one is unknown (a proxy in front is not
trusted, so every visitor would share it) or the install is reachable only on
its own network. Neither is an address an admin trusts (an office range).
"""

import ipaddress
from datetime import datetime, timedelta

from fastapi import HTTPException
from sqlalchemy import Connection, delete, insert, select, update
from sqlalchemy.orm import Session

from app.models.audit_log import AuditLog
from app.models.sign_in import AuthThrottle, IpBlock, TrustedAddress
from app.services.auth_lock import key_lock
from app.services.sign_in_policy import IP_FAILURE_LIMIT, THROTTLE_LIMITS, _aware, _count, now_utc, take_attempt_in

BLOCK_STEPS = (timedelta(minutes=15), timedelta(hours=1), timedelta(hours=24))
LEVEL_RESET = timedelta(hours=24)

# Private and local networks. "::" is listed because IPv6 loopback reaches the
# limits as its /64, written in full as all zeros. The IPv4 private ranges are
# built from their numbers: they are ranges to compare against, not hosts.
_LOCAL_RANGES = (
    ipaddress.IPv4Network((10 << 24, 8)),  # 10.0.0.0/8
    ipaddress.IPv4Network(((172 << 24) | (16 << 16), 12)),  # 172.16.0.0/12
    ipaddress.IPv4Network(((192 << 24) | (168 << 16), 16)),  # 192.168.0.0/16
    ipaddress.IPv4Network(((169 << 24) | (254 << 16), 16)),  # 169.254.0.0/16
) + tuple(ipaddress.ip_network(n) for n in ("127.0.0.0/8", "::1/128", "::/128", "fc00::/7", "fe80::/10"))

NOT_AN_ADDRESS = "Enter an address such as 203.0.113.7, or a range such as 203.0.113.0/24."
TOO_WIDE = "That range is too wide. Use /16 or narrower for IPv4, /32 or narrower for IPv6."
PRIVATE_NOT_NEEDED = "Private and local addresses are never blocked, so they need no entry."
# The widest ranges an admin can trust; IPv6 stops at /64 because a whole /64 counts as one address.
_TRUST_LIMITS = {4: (16, 32), 6: (32, 64)}


def _parse(address: str):
    try:
        return ipaddress.ip_address(address)
    except ValueError:
        return None


def ip_ban_key(address: str) -> str:
    """The key the block counts by: an IPv4 address as itself (also when written
    as IPv4-mapped IPv6), an IPv6 address as its /64 network ("2001:db8:1:2::/64").
    A key is its own key. Anything that is not an address is returned as it is."""
    a = address.strip().lower()
    bare = (a[:-3] if a.endswith("/64") else a).split("%")[0]
    parsed = _parse(bare)
    if not isinstance(parsed, ipaddress.IPv6Address):
        return str(parsed) if parsed is not None else a
    if parsed.ipv4_mapped is not None:
        return str(parsed.ipv4_mapped)
    return f"{ipaddress.ip_network(f'{parsed}/64', strict=False).network_address}/64"


def ip_ban_applies(address: str) -> bool:
    """Whether the block counts and blocks this client address: never a private
    or local one, and never anything that is not an address ("unknown")."""
    key = ip_ban_key(address)
    parsed = _parse(key[:-3] if key.endswith("/64") else key)
    if parsed is None:
        return False
    return not any(parsed.version == net.version and parsed in net for net in _LOCAL_RANGES)


def _trusted_networks(conn) -> list:
    rows = conn.execute(select(TrustedAddress.network)).scalars().all()
    return [ipaddress.ip_network(n, strict=False) for n in rows]


def is_trusted_address(conn, address: str) -> bool:
    """Whether the client address (or a key from ip_ban_key) is in a trusted network."""
    networks = _trusted_networks(conn)
    if not networks:
        return False
    key = ip_ban_key(address)
    parsed = _parse(key[:-3] if key.endswith("/64") else key)
    return parsed is not None and any(parsed.version == n.version and parsed in n for n in networks)


def active_block(conn, address: str, now: datetime | None = None):
    """The block in force for the address, if any. Never one for a private,
    local or trusted address."""
    if not ip_ban_applies(address) or is_trusted_address(conn, address):
        return None
    now = now or now_utc()
    return conn.execute(
        select(IpBlock.id, IpBlock.blocked_until)
        .where(IpBlock.address == ip_ban_key(address), IpBlock.lifted_at.is_(None), IpBlock.blocked_until > now)
        .order_by(IpBlock.blocked_until.desc()).limit(1)
    ).first()


def refuse_if_blocked(db: Session, address: str) -> None:
    """429 while the address is blocked, saying how long is left."""
    from app.services.sign_in_policy import wait_text
    now = now_utc()
    block = active_block(db, address, now)
    if block is not None:
        left = wait_text(_aware(block.blocked_until) - now)
        raise HTTPException(429, f"Too many failed sign-ins from this network. Try again in {left}.")


def _audit(conn: Connection, user_id, user_name, action: str, block_id: int, details: str) -> None:
    conn.execute(insert(AuditLog).values(
        user_id=user_id, user_name=user_name, action=action, entity_type="ip_block", entity_id=block_id,
        details=details,
    ))


def start_block(conn: Connection, address: str, now: datetime) -> int:
    """Block the address (a key from ip_ban_key), audited as the system. One
    level up from the last block when that one ended (or was lifted) less than
    24 hours ago, otherwise back to 15 minutes. The caller holds the lock."""
    last = conn.execute(
        select(IpBlock.level, IpBlock.blocked_until, IpBlock.lifted_at)
        .where(IpBlock.address == address).order_by(IpBlock.started_at.desc()).limit(1)
    ).first()
    level = 1
    if last is not None and now - _aware(last.lifted_at or last.blocked_until) < LEVEL_RESET:
        level = last.level + 1
    until = now + BLOCK_STEPS[min(level, len(BLOCK_STEPS)) - 1]
    block_id = conn.execute(
        insert(IpBlock).values(address=address, level=level, started_at=now, blocked_until=until)
    ).inserted_primary_key[0]
    _audit(conn, None, "System", "ip_block", block_id,
           f"Address {address} blocked until {until:%Y-%m-%d %H:%M} UTC (level {level}): "
           f"{IP_FAILURE_LIMIT} failed sign-ins in 15 minutes")
    return block_id


def count_ip_failure(address: str, now: datetime | None = None) -> None:
    """Count a failed password check against the client address, after the
    check, under the address's lock. The failure that reaches the limit blocks
    the address and starts a new count. A failure that finishes while the
    address is already blocked (its check began before the block) is not
    counted, and neither is a private, local or trusted address."""
    if not ip_ban_applies(address):
        return
    key = ip_ban_key(address)
    with key_lock("ip", key) as conn:
        now = now or now_utc()
        if is_trusted_address(conn, key) or active_block(conn, key, now) is not None:
            return
        take_attempt_in(conn, "ip", key, now)
        if _count(conn, "ip", key, now)[0] < THROTTLE_LIMITS["ip"]:
            return
        start_block(conn, key, now)
        conn.execute(delete(AuthThrottle).where(AuthThrottle.kind == "ip", AuthThrottle.key == key))


def active_blocks(db: Session, now: datetime | None = None) -> list[IpBlock]:
    """The blocks in force, newest first."""
    now = now or now_utc()
    return (db.query(IpBlock).filter(IpBlock.lifted_at.is_(None), IpBlock.blocked_until > now)
            .order_by(IpBlock.started_at.desc(), IpBlock.id.desc()).all())


def lift_block(admin, block_id: int, now: datetime | None = None) -> bool:
    """End a block in force at once, audited. False when it already ended."""
    with key_lock("ip_block", str(block_id)) as conn:
        now = now or now_utc()
        row = conn.execute(
            update(IpBlock)
            .where(IpBlock.id == block_id, IpBlock.lifted_at.is_(None), IpBlock.blocked_until > now)
            .values(lifted_at=now, lifted_by_id=admin.id)
            .returning(IpBlock.address)
        ).first()
        if row is None:
            return False
        _audit(conn, admin.id, admin.display_name, "ip_block_lift", block_id,
               f"Lifted the block on {row.address}")
        return True


def prune_blocks(db: Session, now: datetime | None = None) -> int:
    """Drop blocks that ended (or were lifted) 24 hours or more ago: they no
    longer lengthen the next one. Commits."""
    cutoff = (now or now_utc()) - LEVEL_RESET
    rows = db.query(IpBlock).all()
    old = [b.id for b in rows if _aware(b.lifted_at or b.blocked_until) <= cutoff]
    if old:
        db.query(IpBlock).filter(IpBlock.id.in_(old)).delete(synchronize_session=False)
    db.commit()
    return len(old)


# Trusted addresses ------------------------------------------------------------

def trusted_network(text: str) -> str:
    """The canonical network for what an admin typed: an IPv4 address as /32, an
    IPv6 address as its /64, a range with its host bits cleared. Raises
    ValueError (with words for the person) for anything else, for ranges wider
    than /16 (IPv4) or /32 (IPv6), and for private or local networks."""
    parts = text.strip().lower().split("/")
    if len(parts) > 2 or (len(parts) == 2 and not (parts[1].isdigit() and len(parts[1]) <= 3)):
        raise ValueError(NOT_AN_ADDRESS)
    # An IPv4 address written as IPv6 (::ffff:203.0.113.7) is the IPv4 address, as the block keys it.
    mapped = _parse(ip_ban_key(parts[0]))
    parsed = mapped if mapped is not None and mapped.version == 4 else _parse(parts[0])
    if parsed is None:
        raise ValueError(NOT_AN_ADDRESS)
    low, high = _TRUST_LIMITS[parsed.version]
    bits = 32 if parsed.version == 4 else 128
    asked = int(parts[1]) if len(parts) == 2 else high
    if asked > bits:
        raise ValueError(NOT_AN_ADDRESS)
    if asked < low:
        raise ValueError(TOO_WIDE)
    network = ipaddress.ip_network(f"{parsed}/{min(asked, high)}", strict=False)
    if not ip_ban_applies(str(network.network_address)):
        raise ValueError(PRIVATE_NOT_NEEDED)
    return f"{network.network_address}/{network.prefixlen}"
