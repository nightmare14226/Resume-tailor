"""The history database: one row per tailored resume.

It is Postgres, such as Supabase, when DATABASE_URL is set. Otherwise it is a SQLite file.
"""

import re
import sqlite3
import time
from collections import deque
from collections.abc import Iterator
from contextlib import closing, contextmanager
from pathlib import Path

import psycopg
from psycopg.rows import dict_row

from app.config import ServiceError, Settings
from app.models import History, HistoryEntry

_COLUMNS = """
    id TEXT PRIMARY KEY,
    created DOUBLE PRECISION NOT NULL,
    role TEXT NOT NULL,
    company TEXT NOT NULL,
    base_resume_id TEXT NOT NULL,
    ats INTEGER NOT NULL,
    keyword_match INTEGER NOT NULL,
    role_match INTEGER,
    tokens INTEGER NOT NULL,
    cached_tokens INTEGER NOT NULL,
    cost DOUBLE PRECISION,
    saved DOUBLE PRECISION,
    estimated BOOLEAN NOT NULL"""
_NAMES = re.findall(r"^    (\w+)", _COLUMNS, re.MULTILINE)
_SAVE = (
    f"INSERT INTO tailorings ({', '.join(_NAMES)}) "
    f"VALUES ({', '.join(f':{name}' for name in _NAMES)}) "
    "ON CONFLICT (id) DO UPDATE SET "
    + ", ".join(f"{name} = excluded.{name}" for name in _NAMES[1:])
)
# Row level security without a policy: Supabase's public Data API cannot read the table. The app
# signs in as the owner, which the rule does not limit. "tailored_at" is a date for people.
_CREATE_POSTGRES = f"""
CREATE TABLE IF NOT EXISTS public.tailorings ({_COLUMNS},
    tailored_at TIMESTAMPTZ GENERATED ALWAYS AS (to_timestamp(created)) STORED
);
ALTER TABLE public.tailorings ENABLE ROW LEVEL SECURITY"""

TRUSTED_FOR = 30
"""Seconds that an unused connection is taken to be still open."""
_idle: deque[tuple[str, float, psycopg.Connection]] = deque()
"""Open connections that no request is using, with their address and when they were last used."""


class HistoryDatabase:
    def __init__(self, settings: Settings):
        self.url = settings.database_url.strip()
        self.file: Path = settings.data_dir / "history.db"

    @contextmanager
    def _open(self) -> Iterator[sqlite3.Connection | psycopg.Connection]:
        """A connection that saves its changes at the end. Every failure is a ServiceError."""
        try:
            if not self.url:
                with closing(sqlite3.connect(self.file)) as database, database:
                    database.row_factory = sqlite3.Row
                    database.execute(
                        f"CREATE TABLE IF NOT EXISTS tailorings ({_COLUMNS})"
                    )
                    yield database
                return
            database = self._connect()
            try:
                yield database
            except BaseException:
                database.close()
                raise
            _idle.append((self.url, time.monotonic(), database))
        except (sqlite3.Error, psycopg.Error) as error:
            raise ServiceError(self._explain(error), 503) from error

    def _connect(self) -> psycopg.Connection:
        """A connection left open by an earlier request, or a new one, which takes seconds."""
        while _idle:
            url, since, database = _idle.pop()
            try:
                if url == self.url:
                    if time.monotonic() - since > TRUSTED_FOR:
                        database.execute("SELECT 1")
                    return database
            except psycopg.Error:
                pass  # The other side closed it.
            database.close()
        database = psycopg.connect(
            self._address(), autocommit=True, row_factory=dict_row
        )
        try:
            database.prepare_threshold = None  # Supabase's pooler can refuse them.
            found = database.execute("SELECT to_regclass('public.tailorings') AS t")
            if found.fetchone()["t"] is None:
                database.execute(_CREATE_POSTGRES)
        except BaseException:
            database.close()
            raise
        return database

    def _address(self) -> str:
        """The address with safe defaults: encrypted, and no endless wait."""
        given = psycopg.conninfo.conninfo_to_dict(self.url)
        is_local = given.get("host") in ("localhost", "127.0.0.1")
        defaults = {
            "connect_timeout": 8,
            "sslmode": "prefer" if is_local else "require",
        }
        return psycopg.conninfo.make_conninfo(**{**defaults, **given})

    def _explain(self, error: Exception) -> str:
        """What to do about it. The error's own text can hold parts of the address."""
        text = str(error)
        if not self.url:
            return "The history file cannot be read."
        if isinstance(error, psycopg.errors.UndefinedTable):
            return (
                "The history table was deleted. Open this page again to make a new one."
            )
        if isinstance(error, psycopg.ProgrammingError) or "[YOUR" in self.url.upper():
            return (
                "DATABASE_URL is not a usable address. Copy the Session pooler string from "
                "Connect in Supabase, put in the database password without the brackets, and "
                "write special characters in it as codes, such as %23 for #."
            )
        if "password" in text or "authentication" in text:
            return "Supabase refused the database password. Check it in DATABASE_URL."
        if re.search(r"@db\.\w+\.supabase\.co\b", self.url):
            return (
                "DATABASE_URL has Supabase's direct address, which needs IPv6. In Supabase, "
                "choose Connect, then Session pooler, and use that address instead."
            )
        return (
            "Could not reach the history database. Check DATABASE_URL, and that the Supabase "
            "project is not paused. Your resumes are not affected."
        )

    def _run(self, database, query: str, values: dict | None = None):
        if self.url:
            query = re.sub(r":(\w+)", r"%(\1)s", query)
        return database.execute(query, values or {})

    def save(self, entries: list[HistoryEntry]) -> None:
        """Add these rows, or update the ones that are there."""
        with self._open() as database:
            for entry in entries:
                self._run(database, _SAVE, entry.model_dump(include=set(_NAMES)))

    def ids(self) -> set[str]:
        with self._open() as database:
            return {
                row["id"] for row in self._run(database, "SELECT id FROM tailorings")
            }

    def find(self, search: str, limit: int, offset: int) -> History:
        """The newest first, for the roles and companies that hold the search text."""
        text = re.sub(r"([!%_])", r"!\1", search.lower())
        where = "WHERE lower(role || ' ' || company) LIKE :text ESCAPE '!'"
        chosen = {"text": f"%{text}%"}
        with self._open() as database:
            rows = self._run(
                database,
                f"SELECT {', '.join(_NAMES)} FROM tailorings {where} "
                "ORDER BY created DESC, id LIMIT :limit OFFSET :offset",
                {**chosen, "limit": limit, "offset": offset},
            ).fetchall()
            sums = self._run(
                database,
                "SELECT count(*) AS count, coalesce(sum(tokens), 0) AS tokens, "
                "coalesce(sum(cached_tokens), 0) AS cached_tokens, "
                "coalesce(sum(cost), 0) AS cost, coalesce(sum(saved), 0) AS saved "
                f"FROM tailorings {where}",
                chosen,
            ).fetchone()
        entries = [HistoryEntry.model_validate(dict(row)) for row in rows]
        return History(entries=entries, **dict(sums))
