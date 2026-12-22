"""The write lock that sign-in limits count and check under.

Counting an attempt and checking the count must happen as one step, or parallel
requests could each read a count under the limit and all pass. Each step runs
on a connection of its own, in a transaction that holds a write lock from its
first statement: ``BEGIN IMMEDIATE`` on SQLite (one lock for the whole
database, so every key waits its turn), and a transaction-scoped advisory lock
for the key on PostgreSQL.

The connection comes from an engine of its own with no pool, never from the
request pool: a request already holds one pooled connection while it takes a
step, so with every pooled connection held by requests waiting for a step, no
step could ever get one. A step commits on its own. The caller must not hold
uncommitted writes in its own session while it runs a step: on SQLite the step
would wait for that session's write lock, which is only released when the
request commits.
"""

from collections.abc import Iterator
from contextlib import contextmanager

from sqlalchemy import Connection, Engine, create_engine, event, text
from sqlalchemy.pool import NullPool

_lock_engine: tuple[str, Engine] | None = None


def _engine() -> Engine:
    """An unpooled engine on the app's database, made once per database URL
    (a test's temporary database gets its own)."""
    global _lock_engine
    from app import database  # resolved per call, so a test's engine is used
    url = database.engine.url.render_as_string(hide_password=False)
    if _lock_engine is None or _lock_engine[0] != url:
        if database.engine.dialect.name == "sqlite":
            engine = create_engine(url, poolclass=NullPool, connect_args={"check_same_thread": False})

            @event.listens_for(engine, "connect")
            def _pragmas(dbapi_connection, _record):
                cursor = dbapi_connection.cursor()
                cursor.execute("PRAGMA foreign_keys=ON")
                cursor.execute(f"PRAGMA busy_timeout={database.BUSY_TIMEOUT_MS}")
                cursor.close()
        else:
            engine = create_engine(url, poolclass=NullPool)
        _lock_engine = (url, engine)
    return _lock_engine[1]


@contextmanager
def key_lock(kind: str, key: str) -> Iterator[Connection]:
    """A connection in a transaction that holds the write lock for ``kind`` and
    ``key``. Commits when the block ends, rolls back if it raises."""
    with _engine().connect() as conn:
        if conn.dialect.name == "sqlite":
            # The driver opens no transaction of its own for this statement, so
            # this one is the transaction, and it takes the write lock at once
            # (waiting up to the busy timeout for another writer to finish).
            conn.exec_driver_sql("BEGIN IMMEDIATE")
        else:
            conn.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:k, 0))"), {"k": f"{kind}:{key}"})
        try:
            yield conn
        except BaseException:
            conn.rollback()
            raise
        conn.commit()
