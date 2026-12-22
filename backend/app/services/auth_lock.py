"""The write lock that sign-in limits count and check under.

Counting an attempt and checking the count must happen as one step, or parallel
requests could each read a count under the limit and all pass. Each step runs
on a connection of its own, in a transaction that holds a write lock from its
first statement: ``BEGIN IMMEDIATE`` on SQLite (one lock for the whole
database, so every key waits its turn), and a transaction-scoped advisory lock
for the key on PostgreSQL.

The connection is separate from the request's session, so a step commits on
its own. The caller must not hold uncommitted writes in its own session while
it runs a step: on SQLite the step would wait for that session's write lock,
which is only released when the request commits.
"""

from collections.abc import Iterator
from contextlib import contextmanager

from sqlalchemy import Connection, text


@contextmanager
def key_lock(kind: str, key: str) -> Iterator[Connection]:
    """A connection in a transaction that holds the write lock for ``kind`` and
    ``key``. Commits when the block ends, rolls back if it raises."""
    from app import database  # resolved per call, so a test's engine is used
    with database.engine.connect() as conn:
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
