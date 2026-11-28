"""Applies the SQL files in `migrations/` in name order, each once, under an advisory lock so
two services starting together do not race."""

from __future__ import annotations

from importlib import resources

import psycopg

_LOCK = 0x7173_6866  # "qshf"


def migrate(url: str) -> list[str]:
    applied: list[str] = []
    files = sorted(
        (
            f
            for f in resources.files("quietshelf.db.migrations").iterdir()
            if f.name.endswith(".sql")
        ),
        key=lambda f: f.name,
    )
    with psycopg.connect(url) as conn:
        with conn.transaction():
            conn.execute("SELECT pg_advisory_xact_lock(%s)", (_LOCK,))
            conn.execute(
                "CREATE TABLE IF NOT EXISTS schema_migrations ("
                "name text PRIMARY KEY, applied_at timestamptz NOT NULL DEFAULT now())"
            )
            done = {r[0] for r in conn.execute("SELECT name FROM schema_migrations")}
            for f in files:
                if f.name in done:
                    continue
                conn.execute(f.read_text(encoding="utf-8"))
                conn.execute("INSERT INTO schema_migrations (name) VALUES (%s)", (f.name,))
                applied.append(f.name)
    return applied
