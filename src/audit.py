"""Local audit trail. Store structured metadata only, never messages or tool outputs."""
import json
import sqlite3
from collections.abc import Iterator
from contextlib import closing, contextmanager
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

DB_PATH = Path(__file__).resolve().parents[1] / "data" / "audit.sqlite3"
SOLUTIONS = ("FEASIBLE", "OPTIMAL")
REASONS = ("Retard excessif", "Trop de déplacements", "Ressource indisponible",
           "Contraintes métier non représentées", "Autre")
EVENTS = ("Simulation", "Planning initial", "Solveur", "Agent", "Outil", "Décision")
PARAMS = {"machine_id", "down_start", "down_end", "current_time", "time_limit_sec",
          "job_id", "operation", "duration", "arrival_time", "rush_due_date",
          "w_makespan", "w_tardiness", "w_nervousness"}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def _parameters(params: dict) -> dict:
    safe = {k: v for k, v in params.items()
            if k in PARAMS and (v is None or type(v) in (int, float))}
    if "rush_operations" in params:
        safe["rush_operations"] = [
            {k: op[k] for k in ("machine", "processing_time") if type(op.get(k)) is int}
            for op in params["rush_operations"]
        ]
    return safe


class AuditLog:
    def __init__(self, path: Path | None = None) -> None:
        self.path = path or DB_PATH
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.connection() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS simulations (
                    id TEXT PRIMARY KEY, instance TEXT NOT NULL, scenario TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS events (
                    id INTEGER PRIMARY KEY, simulation TEXT NOT NULL REFERENCES simulations(id),
                    utc TEXT NOT NULL, kind TEXT NOT NULL, status TEXT NOT NULL,
                    duration_ms REAL, details TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS by_simulation ON events(simulation, id);
                CREATE UNIQUE INDEX IF NOT EXISTS once_per_run ON events(simulation, kind)
                    WHERE kind IN ('Simulation','Planning initial','Solveur','Décision');
            """)

    @contextmanager
    def connection(self) -> Iterator[sqlite3.Connection]:
        # No shared connection between Streamlit sessions or LangGraph workers.
        with closing(sqlite3.connect(self.path, timeout=5)) as db, db:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA foreign_keys=ON")
            yield db

    @staticmethod
    def _insert(db: sqlite3.Connection, sid: str, kind: str, status: str,
                details: dict, duration_ms: float | None = None) -> None:
        db.execute("""INSERT INTO events(simulation,utc,kind,status,duration_ms,details)
                      VALUES(?,?,?,?,?,?)""",
                   (sid, _now(), kind, status, duration_ms, json.dumps(details, ensure_ascii=False)))

    def start(self, instance: str, scenario: str, params: dict) -> str:
        sid = uuid4().hex
        with self.connection() as db:
            db.execute("INSERT INTO simulations VALUES(?,?,?)", (sid, instance, scenario))
            self._insert(db, sid, "Simulation", "Lancée", _parameters(params))
        return sid

    def record(self, sid: str, kind: str, status: str, details: dict,
               duration_ms: float | None = None) -> None:
        if kind not in EVENTS or kind in ("Décision", "Simulation"):
            raise ValueError("Type d’événement invalide")
        with self.connection() as db:
            self._insert(db, sid, kind, status, details, duration_ms)

    def decide(self, sid: str, decision: str, reason: str | None = None) -> None:
        if decision not in ("Accepté", "Refusé") or (reason and reason not in REASONS):
            raise ValueError("Décision ou motif invalide")
        with self.connection() as db:
            # Check and insert under a single write lock, including across sessions.
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT status FROM events WHERE simulation=? AND kind='Solveur'",
                             (sid,)).fetchone()
            if not row or row["status"] not in SOLUTIONS:
                raise ValueError("Aucun planning réalisable à valider.")
            if self._decision(db, sid):
                raise ValueError("Décision déjà enregistrée.")
            details = {"motif": reason} if decision == "Refusé" and reason else {}
            self._insert(db, sid, "Décision", decision, details)

    @staticmethod
    def _decision(db: sqlite3.Connection, sid: str) -> str | None:
        row = db.execute("SELECT status FROM events WHERE simulation=? AND kind='Décision'",
                         (sid,)).fetchone()
        return row["status"] if row else None

    def decision(self, sid: str) -> str | None:
        with self.connection() as db:
            return self._decision(db, sid)

    def history(self, sid: str = "", kind: str = "", offset: int = 0) -> list[dict]:
        with self.connection() as db:
            rows = db.execute("""
                SELECT e.utc, e.simulation, s.instance, s.scenario, e.kind, e.status,
                       e.duration_ms, e.details
                FROM events e JOIN simulations s ON s.id=e.simulation
                WHERE (?='' OR e.simulation=?) AND (?='' OR e.kind=?)
                ORDER BY e.id DESC LIMIT 100 OFFSET ?
            """, (sid, sid, kind, kind, offset))
            return [dict(row) for row in rows]
