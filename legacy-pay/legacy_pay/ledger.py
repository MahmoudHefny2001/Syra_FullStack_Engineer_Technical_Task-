import sqlite3
from contextlib import closing
from uuid import uuid4


class Ledger:
    def __init__(self, path):
        self.path = path

    def connect(self):
        connection = sqlite3.connect(self.path, timeout=5)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA synchronous = FULL")
        return connection

    def initialize(self):
        with closing(self.connect()) as connection:
            connection.execute("PRAGMA journal_mode = WAL")
            connection.execute("""
                CREATE TABLE IF NOT EXISTS refunds (
                    idempotency_key TEXT PRIMARY KEY,
                    order_number TEXT NOT NULL,
                    amount_minor INTEGER NOT NULL CHECK (amount_minor > 0),
                    currency TEXT NOT NULL CHECK (currency = 'EGP'),
                    status TEXT NOT NULL CHECK (status IN ('paid', 'declined')),
                    reference TEXT UNIQUE,
                    CHECK ((status = 'paid') = (reference IS NOT NULL))
                )
            """)

    def lookup(self, connection, key):
        row = connection.execute(
            "SELECT * FROM refunds WHERE idempotency_key = ?", (key,)
        ).fetchone()
        return dict(row) if row is not None else None

    def find(self, key):
        with closing(self.connect()) as connection:
            return self.lookup(connection, key)

    def record(self, key, request, status):
        reference = f"legacy_{uuid4().hex}" if status == "paid" else None
        with closing(self.connect()) as connection, connection:
            # This insert is the simulated debit and the idempotency record in one commit.
            result = connection.execute(
                """
                INSERT INTO refunds (idempotency_key, order_number, amount_minor, currency,
                                     status, reference)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(idempotency_key) DO NOTHING
                """,
                (
                    key,
                    request.order_number,
                    request.amount_minor,
                    request.currency,
                    status,
                    reference,
                ),
            )
            return self.lookup(connection, key), result.rowcount == 1
