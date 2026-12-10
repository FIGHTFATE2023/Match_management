"""独立er_表，不覆盖旧比赛；每个写命令在单个SQLite事务内完成。"""
import json
import sqlite3
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS er_events (
 id TEXT PRIMARY KEY, name TEXT NOT NULL, config_json TEXT NOT NULL, config_hash TEXT NOT NULL,
 roster_json TEXT, state TEXT NOT NULL DEFAULT 'preparing', revision INTEGER NOT NULL DEFAULT 0,
 active INTEGER NOT NULL DEFAULT 0, created_at TEXT NOT NULL, final_json TEXT,
 live_room TEXT NOT NULL DEFAULT '');
CREATE TABLE IF NOT EXISTS er_live_feeds (
 id TEXT PRIMARY KEY, event_id TEXT NOT NULL REFERENCES er_events(id),
 court TEXT NOT NULL, room TEXT NOT NULL, label TEXT NOT NULL DEFAULT '',
 UNIQUE(event_id,court));
CREATE TABLE IF NOT EXISTS er_stages (
 id TEXT PRIMARY KEY, event_id TEXT NOT NULL REFERENCES er_events(id), ordinal INTEGER NOT NULL,
 rules_json TEXT NOT NULL, state TEXT NOT NULL DEFAULT 'pending', entries_json TEXT NOT NULL DEFAULT '[]',
 groups_json TEXT NOT NULL DEFAULT '{}', results_json TEXT, draw_json TEXT,
 UNIQUE(event_id, ordinal));
CREATE TABLE IF NOT EXISTS er_entries (
 id TEXT PRIMARY KEY, event_id TEXT NOT NULL REFERENCES er_events(id), name TEXT NOT NULL,
 members_json TEXT NOT NULL, captain TEXT, UNIQUE(event_id,name));
CREATE TABLE IF NOT EXISTS er_people (
 id TEXT PRIMARY KEY, event_id TEXT NOT NULL REFERENCES er_events(id), name TEXT NOT NULL,
 roles_json TEXT NOT NULL, entry_id TEXT REFERENCES er_entries(id), pin_hash TEXT NOT NULL,
 UNIQUE(event_id,name));
CREATE TABLE IF NOT EXISTS er_matches (
 id TEXT PRIMARY KEY, event_id TEXT NOT NULL REFERENCES er_events(id), stage_id TEXT NOT NULL REFERENCES er_stages(id),
 round_no INTEGER NOT NULL, bracket TEXT NOT NULL, slot_no INTEGER NOT NULL, purpose TEXT NOT NULL DEFAULT 'main',
 source_a_json TEXT NOT NULL, source_b_json TEXT NOT NULL, entry_a TEXT, entry_b TEXT,
 state TEXT NOT NULL DEFAULT 'waiting', winner TEXT, loser TEXT, court_input TEXT NOT NULL DEFAULT '', referee_id TEXT,
 statistics_json TEXT, result_kind TEXT NOT NULL DEFAULT 'played', result_reason TEXT NOT NULL DEFAULT '', publications_json TEXT NOT NULL DEFAULT '[]',
 UNIQUE(stage_id,bracket,round_no,slot_no));
CREATE TABLE IF NOT EXISTS er_projects (
 id TEXT PRIMARY KEY, match_id TEXT NOT NULL REFERENCES er_matches(id), sequence INTEGER NOT NULL,
 kind TEXT NOT NULL, weight INTEGER NOT NULL, state TEXT NOT NULL DEFAULT 'pending', winner TEXT,
 lineup_a_json TEXT NOT NULL DEFAULT '[]', lineup_b_json TEXT NOT NULL DEFAULT '[]',
 court_input TEXT NOT NULL DEFAULT '', referee_id TEXT,
 UNIQUE(match_id,sequence));
CREATE TABLE IF NOT EXISTS er_sets (
 id TEXT PRIMARY KEY, project_id TEXT NOT NULL REFERENCES er_projects(id), number INTEGER NOT NULL,
 state TEXT NOT NULL DEFAULT 'running', start_a INTEGER NOT NULL, start_b INTEGER NOT NULL,
 score_a INTEGER NOT NULL, score_b INTEGER NOT NULL, switched INTEGER NOT NULL DEFAULT 0, version INTEGER NOT NULL DEFAULT 0,
 UNIQUE(project_id,number));
CREATE TABLE IF NOT EXISTS er_points (
 id TEXT PRIMARY KEY, set_id TEXT NOT NULL REFERENCES er_sets(id), sequence INTEGER NOT NULL,
 side TEXT NOT NULL, voided INTEGER NOT NULL DEFAULT 0, created_at TEXT NOT NULL, UNIQUE(set_id,sequence));
CREATE TABLE IF NOT EXISTS er_confirmations (
 event_id TEXT NOT NULL REFERENCES er_events(id), person_id TEXT NOT NULL REFERENCES er_people(id),
 result_version INTEGER NOT NULL, created_at TEXT NOT NULL, PRIMARY KEY(event_id,person_id,result_version));
CREATE TABLE IF NOT EXISTS er_celebration_dismissals (
 event_id TEXT NOT NULL REFERENCES er_events(id), person_id TEXT NOT NULL REFERENCES er_people(id) ON DELETE CASCADE,
 result_key TEXT NOT NULL, created_at TEXT NOT NULL, PRIMARY KEY(event_id,person_id,result_key));
CREATE TABLE IF NOT EXISTS er_guesses (
 id TEXT PRIMARY KEY, event_id TEXT NOT NULL REFERENCES er_events(id), person_id TEXT NOT NULL REFERENCES er_people(id),
 kind TEXT NOT NULL, ref TEXT NOT NULL, pick TEXT NOT NULL, stake INTEGER NOT NULL DEFAULT 1,
 UNIQUE(event_id,person_id,kind,ref));
CREATE TABLE IF NOT EXISTS er_commands (
 event_id TEXT NOT NULL, request_id TEXT NOT NULL, fingerprint TEXT NOT NULL, response_json TEXT NOT NULL,
 PRIMARY KEY(event_id,request_id));
CREATE TABLE IF NOT EXISTS er_audit (
 id INTEGER PRIMARY KEY AUTOINCREMENT, event_id TEXT NOT NULL, actor TEXT NOT NULL,
 action TEXT NOT NULL, payload_json TEXT NOT NULL, created_at TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS er_matches_event ON er_matches(event_id,stage_id);
CREATE INDEX IF NOT EXISTS er_projects_match ON er_projects(match_id);
"""


def identifier():
    return uuid.uuid4().hex


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def encode(value):
    return json.dumps(value, ensure_ascii=False)


def decode(value, default=None):
    return json.loads(value) if value else default


class Store:
    def __init__(self, path):
        self.path = path

    def database_path(self):
        return Path(self.path() if callable(self.path) else self.path)

    def initialize(self):
        self.database_path().parent.mkdir(parents=True, exist_ok=True)
        with self.connection() as conn:
            conn.executescript(SCHEMA)
            set_columns = {row[1] for row in conn.execute("PRAGMA table_info(er_sets)")}
            if "break_started_at" not in set_columns:
                conn.execute("ALTER TABLE er_sets ADD COLUMN break_started_at REAL")
            columns = {row[1] for row in conn.execute("PRAGMA table_info(er_events)")}
            if "live_room" not in columns:
                conn.execute("ALTER TABLE er_events ADD COLUMN live_room TEXT NOT NULL DEFAULT ''")
            columns = {row[1] for row in conn.execute("PRAGMA table_info(er_projects)")}
            for name, definition in (("court_input", "TEXT NOT NULL DEFAULT ''"), ("referee_id", "TEXT")):
                if name not in columns:
                    conn.execute("ALTER TABLE er_projects ADD COLUMN " + name + " " + definition)
            columns = {row[1] for row in conn.execute("PRAGMA table_info(er_matches)")}
            if "result_reason" not in columns:
                conn.execute("ALTER TABLE er_matches ADD COLUMN result_reason TEXT NOT NULL DEFAULT ''")
            # 修正旧编排中轮空位跳过造成的场次编号空缺：每组每轮按实际场次从 1 连续编号。
            groups = conn.execute(
                "SELECT DISTINCT stage_id, bracket, round_no FROM er_matches"
            ).fetchall()
            for group in groups:
                key = (group["stage_id"], group["bracket"], group["round_no"])
                fixtures = conn.execute(
                    "SELECT id, slot_no FROM er_matches WHERE stage_id=? AND bracket=? AND round_no=? ORDER BY slot_no, id",
                    key,
                ).fetchall()
                if [item["slot_no"] for item in fixtures] == list(range(1, len(fixtures) + 1)):
                    continue
                for index, item in enumerate(fixtures, 1):
                    conn.execute("UPDATE er_matches SET slot_no=? WHERE id=?", (-index, item["id"]))
                for index, item in enumerate(fixtures, 1):
                    conn.execute("UPDATE er_matches SET slot_no=? WHERE id=?", (index, item["id"]))

    @contextmanager
    def connection(self, write=False):
        conn = sqlite3.connect(self.database_path(), timeout=15)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys=ON")
        try:
            if write:
                conn.execute("BEGIN IMMEDIATE")
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()


def one(conn, sql, args=()):
    row = conn.execute(sql, args).fetchone()
    return dict(row) if row else None


def rows(conn, sql, args=()):
    return [dict(row) for row in conn.execute(sql, args)]


def audit(conn, event_id, actor, action, payload):
    conn.execute("INSERT INTO er_audit(event_id,actor,action,payload_json,created_at) VALUES(?,?,?,?,?)",
                 (event_id, actor, action, encode(payload), now()))
