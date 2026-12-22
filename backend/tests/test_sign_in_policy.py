# Ported from pineops/signal90 tests/unit/auth/ip-key.test.ts, tests/unit/auth/inactivity.test.ts,
# tests/integration/auth/ip-block.test.ts and tests/integration/auth/trusted-addresses.test.ts at a4c206d.
"""The sign-in limits, address blocks, trusted addresses, the dormant rule and
the write lock they share."""

import threading
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select

from app.models.audit_log import AuditLog
from app.models.setting import Setting
from app.models.sign_in import AuthThrottle, IpBlock, RateLimit, TrustedAddress
from app.models.user import User
from app.services import ip_blocks, rate_limits
from app.services import sign_in_policy as policy

NOW = datetime(2026, 11, 22, 12, 0, tzinfo=timezone.utc)


def _days_ago(days):
    return NOW - timedelta(days=days)


# The write lock (the spike) ---------------------------------------------------

def test_parallel_attempts_never_pass_the_limit(db):
    """Twenty requests at once for one key, limit five: exactly five pass.
    Each count and check runs under BEGIN IMMEDIATE on its own connection."""
    results = []
    start = threading.Barrier(20)

    def attempt():
        start.wait()
        results.append(policy.take_attempt("code_send", "42").ok)

    threads = [threading.Thread(target=attempt) for _ in range(20)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert results.count(True) == policy.THROTTLE_LIMITS["code_send"]
    assert db.query(AuthThrottle).filter(AuthThrottle.kind == "code_send").count() == 5


def test_parallel_failures_from_one_address_start_one_block(db):
    start = threading.Barrier(policy.IP_FAILURE_LIMIT + 5)

    def fail():
        start.wait()
        ip_blocks.count_ip_failure("203.0.113.9")

    threads = [threading.Thread(target=fail) for _ in range(policy.IP_FAILURE_LIMIT + 5)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert db.query(IpBlock).count() == 1


def test_lock_steps_finish_while_requests_hold_every_pooled_connection(db):
    """Each request holds a pooled connection while it takes a lock step. The
    steps use connections of their own, so with every pooled connection held
    (5 plus 10 overflow) they still finish, at once rather than after the
    pool's 30-second wait."""
    from app import database
    db.close()  # the test's own session holds none of them
    holders = 15
    ready = threading.Barrier(holders)
    results = []

    def request(i):
        session = database.SessionLocal()
        try:
            session.execute(select(1))  # holds a pooled connection until closed
            ready.wait(timeout=30)
            results.append(policy.take_attempt("code_send", f"user-{i}").ok)
        except Exception as e:  # pragma: no cover - reported by the assert below
            results.append(e)
        finally:
            session.close()

    threads = [threading.Thread(target=request, args=(i,)) for i in range(holders)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=60)
    assert results == [True] * holders


def test_a_lock_step_rolls_back_when_it_raises(db):
    from app.services.auth_lock import key_lock
    from sqlalchemy import insert
    with pytest.raises(RuntimeError):
        with key_lock("password", "x") as conn:
            conn.execute(insert(AuthThrottle).values(kind="password", key="x", at=NOW))
            raise RuntimeError("boom")
    assert db.query(AuthThrottle).count() == 0


# Counted attempts ---------------------------------------------------------------

def test_the_sixth_attempt_in_the_window_is_refused_with_the_wait(db):
    for i in range(5):
        assert policy.take_attempt("password_ip", "pilot|203.0.113.5", NOW + timedelta(minutes=i)).ok
    refused = policy.take_attempt("password_ip", "pilot|203.0.113.5", NOW + timedelta(minutes=5))
    assert not refused.ok
    assert refused.retry_after == timedelta(minutes=10)
    assert policy.take_attempt("password_ip", "pilot|203.0.113.5", NOW + timedelta(minutes=15, seconds=1)).ok


def test_attempts_older_than_the_window_leave_the_count(db):
    for _ in range(5):
        policy.take_attempt("password_ip", "k", NOW)
    assert policy.take_attempt("password_ip", "k", NOW + policy.THROTTLE_WINDOW + timedelta(seconds=1)).ok


def _password_failures(db):
    return db.query(AuthThrottle).filter(AuthThrottle.kind == "password", AuthThrottle.key == "pilot").count()


def test_password_failures_count_by_username_without_case_or_space(db, pilot_user):
    for name in ("Pilot", " pilot", "PILOT ", "pilot", "piLot", "pilot", "pilot", "pilot", "pilot", "pilot"):
        policy.count_password_failure(name, NOW)
    assert _password_failures(db) == policy.THROTTLE_LIMITS["password"]
    db.expire_all()
    assert db.get(User, pilot_user.id).code_forced_at is not None
    policy.clear_password_counts("PILOT")
    assert _password_failures(db) == 0


def test_an_ipv6_address_counts_as_its_64(db):
    one, other = "2001:db8:1:2::1", "2001:db8:1:2:ffff:ffff:ffff:ffff"
    assert policy.password_ip_key("pilot", one) == policy.password_ip_key("pilot", other)
    assert policy.password_ip_key("pilot", "2001:db8:1:3::1") != policy.password_ip_key("pilot", one)
    rule = rate_limits.IP_RATE_LIMITS["reset-request"]
    for i in range(rule.max):
        assert rate_limits.consume(one if i % 2 else other, "reset-request", NOW) is None
    assert rate_limits.consume(f"2001:db8:1:2::{rule.max + 1:x}", "reset-request", NOW) is not None
    assert rate_limits.consume("2001:db8:1:3::1", "reset-request", NOW) is None


def test_prune_drops_only_attempts_past_the_window(db):
    # Two keys: a new attempt already drops its own key's old ones, so the
    # scheduler's prune is for keys nobody tries again.
    policy.take_attempt("ip", "203.0.113.1", NOW - timedelta(hours=1))
    policy.take_attempt("ip", "203.0.113.2", policy.now_utc())
    assert policy.prune_throttle(db) == 1
    assert db.query(AuthThrottle).count() == 1


@pytest.mark.parametrize(("wait", "text"), [
    (timedelta(seconds=0.2), "1 second"),
    (timedelta(seconds=40), "40 seconds"),
    (timedelta(seconds=60), "1 minute"),
    (timedelta(seconds=61), "2 minutes"),
    (timedelta(minutes=12), "12 minutes"),
])
def test_wait_text(wait, text):
    assert policy.wait_text(wait) == text


# Who needs the code -------------------------------------------------------------

@pytest.mark.parametrize("role", ["admin", "supervisor"])
def test_admins_and_supervisors_always_need_the_code(db, role):
    db.add(Setting(key="sign_in_code_pilot", value="false"))
    db.add(Setting(key="sign_in_code_viewer", value="false"))
    db.commit()
    assert policy.role_needs_code(db, role)


@pytest.mark.parametrize("role", ["pilot", "viewer"])
def test_pilots_and_viewers_follow_their_own_switch(db, role):
    assert policy.role_needs_code(db, role)
    db.add(Setting(key=f"sign_in_code_{role}", value="false"))
    db.commit()
    assert not policy.role_needs_code(db, role)
    other = "viewer" if role == "pilot" else "pilot"
    assert policy.role_needs_code(db, other)


def test_days_settings_fall_back_and_cap(db):
    assert policy.trusted_device_days(db) == 30
    assert policy.dormant_days(db) == 90
    db.add(Setting(key="trusted_device_days", value="0"))
    db.add(Setting(key="dormant_lock_days", value="99999"))
    db.commit()
    assert policy.trusted_device_days(db) == 0
    assert policy.dormant_days(db) == policy.MAX_SETTING_DAYS


# Dormant rule -------------------------------------------------------------------

@pytest.mark.parametrize(("days", "text"), [
    (90, "3 months"), (180, "6 months"), (30, "1 month"), (360, "12 months"),
    (45, "45 days"), (1, "1 day"), (100, "100 days"),
])
def test_inactivity_period_text(days, text):
    assert policy.inactivity_period_text(days) == text


@pytest.mark.parametrize(("days", "notice"), [
    (90, "Accounts not signed in within the past 3 months require a password reset."),
    (180, "Accounts not signed in within the past 6 months require a password reset."),
    (45, "Accounts not signed in within the past 45 days require a password reset."),
])
def test_inactivity_notice_follows_the_setting(days, notice):
    assert policy.inactivity_notice(days) == notice


def test_is_inactive_uses_the_last_sign_in():
    assert not policy.is_inactive(_days_ago(89), _days_ago(400), None, 90, NOW)
    assert policy.is_inactive(_days_ago(91), _days_ago(400), None, 90, NOW)


def test_is_inactive_falls_back_to_creation_when_never_signed_in():
    assert not policy.is_inactive(None, _days_ago(10), None, 90, NOW)
    assert policy.is_inactive(None, _days_ago(91), None, 90, NOW)


def test_a_recent_password_set_counts_as_activity():
    assert not policy.is_inactive(_days_ago(200), _days_ago(400), _days_ago(1), 90, NOW)


# Address keys ---------------------------------------------------------------------

@pytest.mark.parametrize(("address", "key"), [
    ("2001:db8:1:2::5", "2001:db8:1:2::/64"),
    ("2001:db8:1:2:aaaa:bbbb:cccc:dddd", "2001:db8:1:2::/64"),
    ("2001:db8:1:3::5", "2001:db8:1:3::/64"),
    ("2001:0DB8:0001:0002:0000:0000:0000:0001", "2001:db8:1:2::/64"),
    ("2001:0db8:0001:0002:0000:0000:0000:0000", "2001:db8:1:2::/64"),
    ("2001:db8:0:0:1::1", "2001:db8::/64"),
    ("2001:0:0:5::1", "2001:0:0:5::/64"),
    ("::1", "::/64"),
    ("fe80::1%eth0", "fe80::/64"),
    ("2001:db8:1:2::/64", "2001:db8:1:2::/64"),
    ("2001:0db8:0001:0002::/64", "2001:db8:1:2::/64"),
    ("192.0.2.1", "192.0.2.1"),
    ("::ffff:192.0.2.1", "192.0.2.1"),
    ("::FFFF:c000:201", "192.0.2.1"),
    ("0:0:0:0:0:ffff:192.0.2.1", "192.0.2.1"),
    ("unknown", "unknown"),
])
def test_ip_ban_key(address, key):
    assert ip_blocks.ip_ban_key(address) == key


@pytest.mark.parametrize("address", [
    "203.0.113.5", "8.8.8.8", "172.32.0.1", "11.0.0.1", "::ffff:203.0.113.5", "2001:db8:1:2::5",
    "2001:0db8:0001:0002:0000:0000:0000:0000", "2001:db8:1:2::/64",
])
def test_a_public_address_is_counted_in_any_form(address):
    assert ip_blocks.ip_ban_applies(address)


@pytest.mark.parametrize("address", [
    "10.0.0.1", "10.255.255.255", "172.16.0.1", "172.31.255.255", "192.168.1.20", "127.0.0.1", "169.254.10.1",
    "::ffff:10.1.2.3", "::ffff:c0a8:0114", "::1", "::", "0000:0000:0000:0000:0000:0000:0000:0000",
    "fd12:3456:789a:1::1", "fc00::1", "fe80::1", "fe80::1%eth0", "febf:ffff::1", "fd12:3456:789a:1::/64",
    "unknown", "", "testclient",
])
def test_a_private_local_or_unknown_address_is_never_counted(address):
    assert not ip_blocks.ip_ban_applies(address)


# Address blocks ---------------------------------------------------------------------

def _fail(address, times, at=NOW):
    for _ in range(times):
        ip_blocks.count_ip_failure(address, at)


def _blocked(db, address, at=NOW):
    return ip_blocks.active_block(db, address, at) is not None


def test_fourteen_failures_leave_the_address_open_the_fifteenth_blocks(db):
    _fail("203.0.113.5", policy.IP_FAILURE_LIMIT - 1)
    assert not _blocked(db, "203.0.113.5")
    _fail("203.0.113.5", 1)
    assert _blocked(db, "203.0.113.5")
    assert not _blocked(db, "203.0.113.6")


def test_the_block_is_audited_as_the_system(db):
    _fail("203.0.113.5", policy.IP_FAILURE_LIMIT)
    entry = db.query(AuditLog).filter(AuditLog.action == "ip_block").one()
    assert entry.user_id is None and entry.user_name == "System"
    assert "203.0.113.5" in entry.details and "level 1" in entry.details


def test_blocks_in_a_row_last_15_minutes_1_hour_then_24_hours(db):
    at = NOW
    lengths = []
    for _ in range(4):
        _fail("203.0.113.5", policy.IP_FAILURE_LIMIT, at)
        block = db.query(IpBlock).order_by(IpBlock.id.desc()).first()
        lengths.append(policy._aware(block.blocked_until) - at)
        at = policy._aware(block.blocked_until) + timedelta(minutes=1)
    assert lengths == [timedelta(minutes=15), timedelta(hours=1), timedelta(hours=24), timedelta(hours=24)]


def test_a_block_24_hours_after_the_last_ended_starts_again_at_15_minutes(db):
    _fail("203.0.113.5", policy.IP_FAILURE_LIMIT, NOW)
    later = NOW + timedelta(minutes=15) + timedelta(hours=24)
    _fail("203.0.113.5", policy.IP_FAILURE_LIMIT, later)
    block = db.query(IpBlock).order_by(IpBlock.id.desc()).first()
    assert block.level == 1


def test_failures_while_blocked_are_not_counted(db):
    _fail("203.0.113.5", policy.IP_FAILURE_LIMIT + 10)
    assert db.query(IpBlock).count() == 1
    assert db.query(AuthThrottle).filter(AuthThrottle.kind == "ip").count() == 0


def test_ipv6_addresses_in_one_64_share_the_count(db):
    for i in range(policy.IP_FAILURE_LIMIT):
        ip_blocks.count_ip_failure(f"2001:db8:1:2::{i + 1:x}", NOW)
    assert _blocked(db, "2001:db8:1:2::ffff")
    assert not _blocked(db, "2001:db8:1:3::1")


def test_ipv4_mapped_ipv6_counts_as_the_ipv4_address(db):
    _fail("::ffff:203.0.113.5", policy.IP_FAILURE_LIMIT - 1)
    _fail("203.0.113.5", 1)
    assert _blocked(db, "203.0.113.5")


def test_private_addresses_are_never_blocked(db):
    _fail("10.1.2.3", policy.IP_FAILURE_LIMIT * 2)
    assert db.query(IpBlock).count() == 0


def test_an_admin_lifts_a_block_and_the_lift_is_audited(db, admin_user):
    _fail("203.0.113.5", policy.IP_FAILURE_LIMIT, policy.now_utc())
    block = db.query(IpBlock).one()
    assert ip_blocks.lift_block(admin_user, block.id)
    assert not ip_blocks.lift_block(admin_user, block.id)
    db.expire_all()
    assert not _blocked(db, "203.0.113.5", policy.now_utc())
    entry = db.query(AuditLog).filter(AuditLog.action == "ip_block_lift").one()
    assert entry.user_id == admin_user.id


def test_prune_drops_blocks_that_ended_a_day_ago(db):
    _fail("203.0.113.5", policy.IP_FAILURE_LIMIT, policy.now_utc() - timedelta(days=2))
    _fail("203.0.113.6", policy.IP_FAILURE_LIMIT, policy.now_utc())
    assert ip_blocks.prune_blocks(db) == 1
    assert [b.address for b in db.query(IpBlock)] == ["203.0.113.6"]


# Trusted addresses ---------------------------------------------------------------------

@pytest.mark.parametrize(("typed", "network"), [
    ("192.0.2.150", "192.0.2.150/32"),
    ("198.51.100.0/24", "198.51.100.0/24"),
    ("198.51.100.77/24", "198.51.100.0/24"),
    ("::ffff:192.0.2.180", "192.0.2.180/32"),
    ("2001:db8:5:6::9", "2001:db8:5:6::/64"),
    ("2001:db8:5::/48", "2001:db8:5::/48"),
])
def test_trusted_network_canonical_form(typed, network):
    assert ip_blocks.trusted_network(typed) == network


@pytest.mark.parametrize(("typed", "message"), [
    ("not an address", ip_blocks.NOT_AN_ADDRESS),
    ("192.0.2.1/33", ip_blocks.NOT_AN_ADDRESS),
    ("192.0.2.1/x", ip_blocks.NOT_AN_ADDRESS),
    ("198.0.0.0/8", ip_blocks.TOO_WIDE),
    ("2001:db8::/16", ip_blocks.TOO_WIDE),
    ("10.0.0.0/16", ip_blocks.PRIVATE_NOT_NEEDED),
    ("fd12::1", ip_blocks.PRIVATE_NOT_NEEDED),
])
def test_trusted_network_refusals(typed, message):
    with pytest.raises(ValueError, match=message.split(".")[0]):
        ip_blocks.trusted_network(typed)


def test_a_trusted_network_is_never_counted_and_lifts_a_block_in_force(db):
    _fail("192.0.2.150", policy.IP_FAILURE_LIMIT)
    assert _blocked(db, "192.0.2.150")
    db.add(TrustedAddress(network="192.0.2.0/24", label="Main office", created_at=NOW))
    db.commit()
    assert not _blocked(db, "192.0.2.150")
    _fail("192.0.2.7", policy.IP_FAILURE_LIMIT)
    assert db.query(IpBlock).filter(IpBlock.address == "192.0.2.7").count() == 0
    db.query(TrustedAddress).delete()
    db.commit()
    assert _blocked(db, "192.0.2.150")


# Per-address ceilings ---------------------------------------------------------------------

def test_a_ceiling_refuses_past_its_count_and_resets_after_its_window(db):
    rule = rate_limits.IP_RATE_LIMITS["reset-request"]
    for _ in range(rule.max):
        assert rate_limits.consume("203.0.113.5", "reset-request", NOW) is None
    assert rate_limits.consume("203.0.113.5", "reset-request", NOW + timedelta(minutes=1)) == rule.window - \
        timedelta(minutes=1)
    assert rate_limits.consume("203.0.113.6", "reset-request", NOW) is None
    assert rate_limits.consume("203.0.113.5", "reset-request", NOW + rule.window) is None


def test_ceilings_store_no_address(db):
    rate_limits.consume("203.0.113.5", "sign-in", NOW)
    assert "203.0.113.5" not in db.query(RateLimit).one().key


def test_parallel_requests_never_pass_a_ceiling(db, monkeypatch):
    monkeypatch.setitem(rate_limits.IP_RATE_LIMITS, "link", rate_limits.RateLimitRule(timedelta(minutes=1), 5))
    results = []
    start = threading.Barrier(20)

    def hit():
        start.wait()
        results.append(rate_limits.consume("203.0.113.5", "link") is None)

    threads = [threading.Thread(target=hit) for _ in range(20)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert results.count(True) == 5
