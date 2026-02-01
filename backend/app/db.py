import os
from contextlib import contextmanager

import psycopg
from psycopg.rows import dict_row


DEFAULT_DATABASE_URL = "postgresql://climate:climate@localhost:5432/climate"


def _database_url() -> str:
    return os.getenv("DATABASE_URL", DEFAULT_DATABASE_URL)


def connect():
    return psycopg.connect(_database_url(), row_factory=dict_row)


@contextmanager
def get_conn():
    conn = connect()
    try:
        yield conn
    finally:
        conn.close()


def fetch_all(query: str, params: dict | None = None):
    with get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute(query, params or {})
            return cur.fetchall()


def fetch_one(query: str, params: dict | None = None):
    with get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute(query, params or {})
            return cur.fetchone()


def execute(query: str, params: dict | None = None):
    with get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute(query, params or {})
            conn.commit()


def execute_returning(query: str, params: dict | None = None):
    with get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute(query, params or {})
            row = cur.fetchone()
            conn.commit()
            return row