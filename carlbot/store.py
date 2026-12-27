"""SQLite storage for briefs, calls, transcripts and spending. Everything stays in DATA_DIR."""

from __future__ import annotations

import hashlib
import json
import sqlite3
import time
from pathlib import Path

from .brief import CallBrief

SCHEMA = """
CREATE TABLE IF NOT EXISTS briefs (id TEXT PRIMARY KEY, json TEXT NOT NULL, approved_hash TEXT, created REAL,
  task TEXT DEFAULT '', number TEXT DEFAULT '');
CREATE TABLE IF NOT EXISTS calls (id TEXT PRIMARY KEY, brief_id TEXT, number TEXT, kind TEXT, started REAL,
  ended REAL, cost REAL DEFAULT 0, outcome TEXT, summary TEXT);
CREATE UNIQUE INDEX IF NOT EXISTS one_active_call ON calls ((1)) WHERE ended IS NULL;
CREATE TABLE IF NOT EXISTS transcript (call_id TEXT REFERENCES calls(id) ON DELETE CASCADE, at REAL,
  speaker TEXT, text TEXT);
CREATE TABLE IF NOT EXISTS contacts (id INTEGER PRIMARY KEY, name TEXT, number TEXT, type TEXT, language TEXT);
CREATE TABLE IF NOT EXISTS spending (at REAL, sek REAL);
"""


def brief_hash(brief: CallBrief) -> str:
    return hashlib.sha256(brief.model_dump_json().encode()).hexdigest()


class Store:
    def __init__(self, path: Path | str):
        if path != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        # Only the event loop uses this connection; tests build the app in one thread and run it in another.
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.execute("PRAGMA foreign_keys = ON")
        self.db.execute("PRAGMA secure_delete = ON")
        self.db.executescript(SCHEMA)

    # briefs
    def save_brief(self, brief: CallBrief, task: str = "", number: str = "") -> None:
        """Saving always clears an earlier approval, because the content may have changed."""
        with self.db:
            self.db.execute("INSERT INTO briefs VALUES (?,?,NULL,?,?,?) ON CONFLICT(id) DO UPDATE SET json=excluded.json, "
                            "approved_hash=NULL, task=excluded.task, number=excluded.number",
                            (brief.id, brief.model_dump_json(), time.time(), task, number))

    def brief(self, brief_id: str) -> tuple[CallBrief, str, str] | None:
        row = self.db.execute("SELECT json, task, number FROM briefs WHERE id=?", (brief_id,)).fetchone()
        return row and (CallBrief.model_validate_json(row[0]), row[1], row[2])

    def approve_brief(self, brief: CallBrief) -> None:
        if problems := brief.problems():
            raise ValueError(problems[0])
        with self.db:
            self.db.execute("UPDATE briefs SET approved_hash=? WHERE id=? AND json=?",
                            (brief_hash(brief), brief.id, brief.model_dump_json()))

    def brief_approved(self, brief: CallBrief) -> bool:
        row = self.db.execute("SELECT approved_hash FROM briefs WHERE id=?", (brief.id,)).fetchone()
        return bool(row and row[0] == brief_hash(brief))

    # calls
    def reserve_call(self, brief: CallBrief, number, now: float) -> bool:
        """Insert the active call. A unique index allows only one, even across processes."""
        try:
            with self.db:
                self.db.execute("INSERT INTO calls (id, brief_id, number, kind, started) VALUES (?,?,?,?,?)",
                                (f"{brief.id}-{int(now * 1000)}", brief.id, number.e164, number.kind, now))
            return True
        except sqlite3.IntegrityError:
            return False

    def calls(self) -> list[dict]:
        rows = self.db.execute("SELECT c.id, c.brief_id, c.number, c.kind, c.started, c.ended, c.cost, c.outcome, "
                               "c.summary, b.json FROM calls c LEFT JOIN briefs b "
                               "ON b.id=c.brief_id ORDER BY c.started DESC")
        names = ("id", "brief_id", "number", "kind", "started", "ended", "cost", "outcome")
        return [dict(zip(names, r, strict=False), summary=json.loads(r[8]) if r[8] else None,
                     contact=json.loads(r[9])["contact_name"] if r[9] else "") for r in rows]

    def save_summary(self, call_id: str, summary: dict) -> None:
        with self.db:
            self.db.execute("UPDATE calls SET summary=? WHERE id=?", (json.dumps(summary, ensure_ascii=False), call_id))

    def add_spending(self, now: float, sek: float) -> None:
        with self.db:
            self.db.execute("INSERT INTO spending VALUES (?,?)", (now, sek))

    # contacts
    def contacts(self) -> list[dict]:
        names = ("id", "name", "number", "type", "language")
        return [dict(zip(names, r, strict=True)) for r in self.db.execute("SELECT * FROM contacts ORDER BY name")]

    def save_contact(self, name: str, number: str, kind: str, language: str) -> None:
        with self.db:
            self.db.execute("INSERT INTO contacts (name, number, type, language) VALUES (?,?,?,?)",
                            (name, number, kind, language))

    def delete_contact(self, contact_id: int) -> None:
        with self.db:
            self.db.execute("DELETE FROM contacts WHERE id=?", (contact_id,))

    def active_call(self) -> str | None:
        row = self.db.execute("SELECT id FROM calls WHERE ended IS NULL").fetchone()
        return row and row[0]

    def end_call(self, call_id: str, now: float, cost: float, outcome: str, summary: dict | None = None) -> None:
        with self.db:
            self.db.execute("UPDATE calls SET ended=?, cost=?, outcome=?, summary=? WHERE id=?",
                            (now, cost, outcome, json.dumps(summary, ensure_ascii=False) if summary else None, call_id))
            self.db.execute("INSERT INTO spending VALUES (?,?)", (now, cost))

    def calls_to(self, number: str, since: float) -> list[float]:
        return [r[0] for r in self.db.execute("SELECT started FROM calls WHERE number=? AND started>=?",
                                              (number, since))]

    def spent(self, since: float) -> float:
        """Kept apart from calls, so deleting a call does not free up the daily cap."""
        return self.db.execute("SELECT COALESCE(SUM(sek),0) FROM spending WHERE at>=?", (since,)).fetchone()[0]

    # transcripts
    def add_line(self, call_id: str, speaker: str, text: str) -> None:
        with self.db:
            self.db.execute("INSERT INTO transcript VALUES (?,?,?,?)", (call_id, time.time(), speaker, text))

    def transcript(self, call_id: str) -> list[tuple[str, str]]:
        return self.db.execute("SELECT speaker, text FROM transcript WHERE call_id=? ORDER BY rowid",
                               (call_id,)).fetchall()

    # deletion
    def delete_call(self, call_id: str) -> None:
        with self.db:
            row = self.db.execute("SELECT brief_id FROM calls WHERE id=?", (call_id,)).fetchone()
            self.db.execute("DELETE FROM calls WHERE id=?", (call_id,))
            if row and not self.db.execute("SELECT 1 FROM calls WHERE brief_id=?", row).fetchone():
                self.db.execute("DELETE FROM briefs WHERE id=?", row)

    def purge(self, now: float, days: int) -> int:
        cutoff = now - days * 86400
        old = [r[0] for r in self.db.execute("SELECT id FROM calls WHERE ended IS NOT NULL AND ended<?", (cutoff,))]
        for call_id in old:
            self.delete_call(call_id)
        with self.db:
            self.db.execute("DELETE FROM briefs WHERE created<? AND id NOT IN (SELECT brief_id FROM calls)", (cutoff,))
            self.db.execute("DELETE FROM spending WHERE at<?", (min(cutoff, now - 86400),))
        return len(old)
