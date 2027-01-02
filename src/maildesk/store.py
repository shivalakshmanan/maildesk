"""One SQLite file shared by the worker and the website. It never holds a mailbox password. Of ordinary email it never
holds the text; of the newsletters you list for the weekly issue it does, because that is what you read."""
from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterable
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

from .domains import FREE_MAIL, owned
from .mail import Mail

SCHEMA = """
CREATE TABLE IF NOT EXISTS mail(
  id TEXT PRIMARY KEY, checked_at TEXT NOT NULL, result TEXT NOT NULL,      -- safe, blocked, suspicious, bad
  received_at TEXT, from_name TEXT, from_addr TEXT, who TEXT, verified INT, subject TEXT, reasons TEXT,
  ai TEXT,                                                                  -- what the AI said, if it was asked
  told_at TEXT, settled TEXT);                                              -- when you were told; your own decision
CREATE TABLE IF NOT EXISTS senders(
  addr TEXT PRIMARY KEY, name TEXT, first_seen TEXT, received INT, opened INT);
CREATE TABLE IF NOT EXISTS contacts(addr TEXT PRIMARY KEY, name TEXT);      -- people you have written to
CREATE TABLE IF NOT EXISTS rules(who TEXT PRIMARY KEY, decision TEXT NOT NULL, added_at TEXT, last_mail TEXT);
CREATE TABLE IF NOT EXISTS domains(domain TEXT PRIMARY KEY, registered TEXT, looked_up TEXT);
CREATE TABLE IF NOT EXISTS ai_calls(at TEXT, usd REAL);
CREATE TABLE IF NOT EXISTS runs(slot TEXT PRIMARY KEY, kind TEXT, finished_at TEXT, failed TEXT, told INT);
CREATE TABLE IF NOT EXISTS passkeys(id BLOB PRIMARY KEY, public_key BLOB, sign_count INT, added_at TEXT);
CREATE TABLE IF NOT EXISTS sessions(hash TEXT PRIMARY KEY, expires_at TEXT);
CREATE TABLE IF NOT EXISTS codes(hash TEXT PRIMARY KEY, kind TEXT, expires_at TEXT);
CREATE TABLE IF NOT EXISTS challenges(hash TEXT PRIMARY KEY, challenge BLOB, purpose TEXT, expires_at TEXT);
CREATE TABLE IF NOT EXISTS attempts(at TEXT);
CREATE TABLE IF NOT EXISTS issues(
  id INTEGER PRIMARY KEY, day TEXT UNIQUE NOT NULL, made_at TEXT, emails INT, senders INT, notes TEXT,
  verdict TEXT, comment TEXT);                                              -- your own words at the end of the issue
CREATE TABLE IF NOT EXISTS stories(
  id TEXT PRIMARY KEY, issue INT NOT NULL, place TEXT NOT NULL,             -- pick, surprise, line, more
  rank INT, section TEXT, topic TEXT, source TEXT, domain TEXT, kind TEXT, title TEXT, blurb TEXT, url TEXT, open_url TEXT,
  body TEXT, minutes INT, seen_in INT, score REAL, parts TEXT, why TEXT,
  region TEXT DEFAULT '');
CREATE INDEX IF NOT EXISTS stories_by_issue ON stories(issue, place, rank);
CREATE TABLE IF NOT EXISTS marks(                                           -- what you did with a story
  story TEXT, mark TEXT, at TEXT, seconds INT DEFAULT 0, PRIMARY KEY(story, mark));
CREATE TABLE IF NOT EXISTS reading_cost(at TEXT, usd REAL);
"""
TRUST_LAPSES = timedelta(days=365)


def now() -> datetime:
    return datetime.now(UTC)


def stamp(at: datetime | None = None) -> str:
    return (at or now()).astimezone(UTC).isoformat(timespec="seconds")


def _name(name: str) -> str:
    return " ".join(name.lower().replace(",", " ").split())


class Store:
    def __init__(self, path: str):
        if path != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        # The website handles requests in several threads; SQLite itself serialises the writes.
        self.db = sqlite3.connect(path, timeout=30, isolation_level=None, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.executescript(SCHEMA)
        if not any(r["name"] == "region" for r in self.db.execute("PRAGMA table_info(stories)")):
            try:
                self.db.execute("ALTER TABLE stories ADD COLUMN region TEXT DEFAULT ''")     # made before regions existed
            except sqlite3.OperationalError as e:                # the other container was first
                if "duplicate column" not in str(e):
                    raise

    def one(self, sql: str, *args) -> sqlite3.Row | None:
        return self.db.execute(sql, args).fetchone()

    def all(self, sql: str, *args) -> list[sqlite3.Row]:
        return self.db.execute(sql, args).fetchall()

    def run(self, sql: str, *args) -> int:
        return self.db.execute(sql, args).rowcount

    # ---------- mail ----------

    def seen(self, mail_id: str) -> bool:
        return self.one("SELECT 1 FROM mail WHERE id=?", mail_id) is not None

    def save(self, mail: Mail, result: str, reasons: list[str], ai: str | None = None) -> None:
        """Keeps the sender and subject only for emails worth a look. A safe one leaves just its number."""
        if result in {"safe", "blocked"} and not ai:
            self.run("INSERT OR IGNORE INTO mail(id,checked_at,result) VALUES(?,?,?)", mail.id, stamp(), result)
        else:
            self.run("INSERT OR IGNORE INTO mail(id,checked_at,result,received_at,from_name,from_addr,who,verified,subject,"
                     "reasons,ai) VALUES(?,?,?,?,?,?,?,?,?,?,?)", mail.id, stamp(), result, stamp(mail.received_at),
                     mail.from_name, mail.from_addr, mail.who, mail.verified, mail.subject[:200], json.dumps(reasons), ai)

    def untold(self) -> list[sqlite3.Row]:
        return self.all("SELECT * FROM mail WHERE result IN ('bad','suspicious') AND told_at IS NULL AND settled IS NULL "
                        "ORDER BY result='bad' DESC, received_at DESC")

    def tell(self, ids: Iterable[str]) -> None:
        for mail_id in ids:
            self.run("UPDATE mail SET told_at=? WHERE id=?", stamp(), mail_id)

    def tidy(self) -> None:
        """Forget flagged emails after a year, and the numbers of old safe ones after 60 days."""
        self.run("DELETE FROM mail WHERE checked_at<? AND from_addr IS NULL", stamp(now() - timedelta(days=60)))
        self.run("DELETE FROM mail WHERE checked_at<?", stamp(now() - timedelta(days=365)))
        for table in ("sessions", "codes", "challenges"):
            self.run(f"DELETE FROM {table} WHERE expires_at<?", stamp())  # noqa: S608 - fixed table names

    # ---------- people ----------

    def remember(self, senders: dict[str, dict], contacts: dict[str, str]) -> None:
        """Merges one mailbox's 90-day history. Counts are replaced, the earliest date and all contacts are kept."""
        for addr, s in senders.items():
            self.run("INSERT INTO senders VALUES(?,?,?,?,?) ON CONFLICT(addr) DO UPDATE SET name=excluded.name,"
                     "first_seen=min(first_seen,excluded.first_seen),received=excluded.received,opened=excluded.opened",
                     addr, s["name"], s["first_seen"].isoformat(), s["received"], s["opened"])
        for addr, name in contacts.items():
            self.run("INSERT INTO contacts VALUES(?,?) ON CONFLICT(addr) DO UPDATE SET "
                     "name=CASE WHEN excluded.name='' THEN name ELSE excluded.name END", addr, _name(name))

    def first_seen(self, addr: str) -> date | None:
        """When this address first wrote, ignoring senders who have an unsettled warning against them."""
        if self.one("SELECT 1 FROM mail WHERE from_addr=? AND result IN ('bad','suspicious') AND settled IS NOT 'safe'", addr):
            return None
        row = self.one("SELECT first_seen FROM senders WHERE addr=?", addr)
        return date.fromisoformat(row[0]) if row else None

    def met(self, mail: Mail) -> bool:
        """A verified sender whose earlier email the AI found harmless."""
        return mail.verified and self.one(
            "SELECT 1 FROM mail WHERE who=? AND verified=1 AND ai LIKE 'safe:%'", mail.who) is not None

    def replied_to(self, addr: str) -> bool:
        return self.one("SELECT 1 FROM contacts WHERE addr=?", addr) is not None

    def contact_named(self, name: str) -> set[str]:
        """Every address you know for a person you have written to."""
        name = _name(name)
        return {r[0] for r in self.all("SELECT addr FROM contacts WHERE name=? AND name<>'' UNION SELECT s.addr FROM senders s "
                                       "JOIN contacts c ON c.addr=s.addr WHERE lower(s.name)=?", name, name)}

    # ---------- your decisions ----------

    def decision(self, mail: Mail) -> str | None:
        rows = self.all("SELECT * FROM rules WHERE who IN (?,?)", mail.from_addr, mail.who)
        if any(r["decision"] == "block" for r in rows):
            return "block"
        live = [r for r in rows if r["decision"] == "safe" and r["last_mail"] > stamp(now() - TRUST_LAPSES)]
        for r in live:
            self.run("UPDATE rules SET last_mail=? WHERE who=?", stamp(), r["who"])
        return "safe" if live else None

    def decide(self, who: str, decision: str) -> None:
        self.run("INSERT OR REPLACE INTO rules VALUES(?,?,?,?)", who, decision, stamp(), stamp())

    def suggestions(self, limit: int = 8) -> list[sqlite3.Row]:
        """Senders you open often and have neither written to nor decided on."""
        rows = self.all("SELECT * FROM senders WHERE received>=4 AND opened*2>=received AND addr NOT IN "
                        "(SELECT addr FROM contacts) ORDER BY opened DESC")
        decided, out, offered = {r[0] for r in self.all("SELECT who FROM rules")}, [], set()
        for r in rows:
            who = who_for(r["addr"])
            if who not in decided and who not in offered and r["addr"] not in decided:
                offered.add(who)
                out.append(r)
        return out[:limit]

    # ---------- domain ages and AI spending ----------

    def spent(self) -> float:
        month = now().strftime("%Y-%m")
        return self.one("SELECT coalesce(sum(usd),0) FROM ai_calls WHERE substr(at,1,7)=?", month)[0]

    def record_cost(self, usd: float) -> None:
        self.run("INSERT INTO ai_calls VALUES(?,?)", stamp(), usd)


def who_for(addr: str) -> str:
    domain = owned(addr.rsplit("@", 1)[-1])
    return addr if domain in FREE_MAIL else domain
