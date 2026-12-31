"""Execute a real SQLite backup/restore against an isolated, fictional local fixture."""
import sqlite3
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from gate import canonical, sha


def snapshot(db):
    return {"schema_version": db.execute("PRAGMA user_version").fetchone()[0],
            "schema": list(db.execute(
                "SELECT name,sql FROM sqlite_master WHERE type='table' ORDER BY name")),
            "rows": list(db.execute("SELECT station,temperature FROM observations ORDER BY station"))}


def health(db):
    return (db.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
            and db.execute("PRAGMA user_version").fetchone()[0] == 1
            and db.execute("SELECT COUNT(*) FROM observations").fetchone()[0] == 2)


def demonstrate(fault=None):
    if fault not in (None, "corrupt-backup", "missing-baseline-row"):
        raise ValueError("unknown fault")
    with TemporaryDirectory(prefix="release-drill-") as tmp:
        root = Path(tmp)
        live = sqlite3.connect(root / "fixture.sqlite")
        try:
            live.executescript("CREATE TABLE observations(station TEXT PRIMARY KEY,temperature INTEGER);"
                               "INSERT INTO observations VALUES('fictional-north',18),('fictional-south',20);"
                               "PRAGMA user_version=1;")
            before = sha(canonical(snapshot(live)))
            backup_path = root / "baseline.sqlite"
            with closing(sqlite3.connect(backup_path)) as backup:
                live.backup(backup)
            live.executescript("ALTER TABLE observations ADD COLUMN quality TEXT DEFAULT 'unverified';"
                               "UPDATE observations SET temperature=99;"
                               "PRAGMA user_version=2;")
            candidate_changed = sha(canonical(snapshot(live))) != before
            if fault == "corrupt-backup":
                backup_path.write_bytes(b"invalid synthetic database")
            elif fault == "missing-baseline-row":
                with closing(sqlite3.connect(backup_path)) as backup:
                    backup.execute("DELETE FROM observations WHERE station='fictional-south'")
                    backup.commit()
            restored_digest = None
            restored_ok = False
            restored = sqlite3.connect(root / "restored.sqlite")
            try:
                backup = sqlite3.connect(backup_path.resolve().as_uri() + "?mode=ro", uri=True)
                try:
                    backup.backup(restored)
                finally:
                    backup.close()
                restored_digest = sha(canonical(snapshot(restored)))
                restored_ok = health(restored)
            except sqlite3.Error:
                pass
            finally:
                restored.close()
            return {"result": "PASS" if candidate_changed and before == restored_digest and restored_ok else "FAIL",
                    "fixture": "weather-observations-v1",
                    "changed_state": candidate_changed, "baseline_sha256": before,
                    "restored_sha256": restored_digest, "restored_health": restored_ok,
                    "fault": fault or "none"}
        finally:
            live.close()
