"""One-way import of an authorized classroom backup into a new shared instance.

Preserves existing access-code digests, enrollment, attendance and evidence.
Never overwrites a live server database; never merges competing offline databases.
All output is aggregate counts, not roster data or credentials.
"""
from __future__ import annotations
import argparse, os, sqlite3, tempfile
from contextlib import closing
from pathlib import Path
from core import load_roster
from web import Context

def _readonly(path):
    return sqlite3.connect(Path(path).resolve().as_uri()+"?mode=ro",uri=True,timeout=30)

def _schema(conn):
    tables=[r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name")]
    return {t:tuple(conn.execute('PRAGMA table_info("'+t.replace('"','""')+'")')) for t in tables}

def _validate(conn,expected_schema,expected_roster):
    conn.execute("PRAGMA trusted_schema=OFF")
    if conn.execute("PRAGMA integrity_check").fetchall()!=[("ok",)]:raise ValueError("Database integrity check failed")
    if conn.execute("PRAGMA foreign_key_check").fetchone() is not None:raise ValueError("Foreign key violation")
    if conn.execute("SELECT 1 FROM sqlite_master WHERE type IN ('trigger','view') LIMIT 1").fetchone():raise ValueError("Unexpected database triggers/views")
    if _schema(conn)!=expected_schema:raise ValueError("Database schema differs from the supported 5.0/5.1 schema")
    if set(conn.execute("SELECT student_id,name FROM students"))!=expected_roster:raise ValueError("Roster differs; do not import a demo or another class database")
    return {t:conn.execute('SELECT count(*) FROM "'+t+'"').fetchone()[0] for t in expected_schema}

def import_backup(source,roster,destination):
    source,roster,destination=map(lambda p:Path(p).resolve(),(source,roster,destination))
    if not source.is_file():raise FileNotFoundError("Source backup missing")
    if destination.exists() or source==destination:raise FileExistsError("Target already exists; migration refuses to overwrite data")
    destination.parent.mkdir(parents=True,exist_ok=True)
    expected_roster=set(load_roster(roster))
    with tempfile.TemporaryDirectory(prefix="classroom-schema-") as tmp:
        ref=Path(tmp)/"reference.db";Context(ref,roster,"schema-reference-only")
        with closing(_readonly(ref)) as c:expected_schema=_schema(c)
    fd,tmpname=tempfile.mkstemp(prefix=".classroom-import-",suffix=".db",dir=destination.parent);os.close(fd)
    staged=Path(tmpname)
    try:
        with closing(_readonly(source)) as origin, closing(sqlite3.connect(staged)) as target:
            origin.backup(target);target.commit()
        with closing(_readonly(staged)) as conn:counts=_validate(conn,expected_schema,expected_roster)
        os.chmod(staged,0o600)
        # Atomic no-replace publication on the same filesystem.
        os.link(staged,destination)
        return counts
    finally:staged.unlink(missing_ok=True)

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--source",required=True,type=Path)
    p.add_argument("--roster",required=True,type=Path)
    p.add_argument("--destination",required=True,type=Path)
    a=p.parse_args()
    try:counts=import_backup(a.source,a.roster,a.destination)
    except (OSError,ValueError,sqlite3.Error) as e:p.exit(1,"Migration refused: "+str(e)+"\n")
    print("Migration successful: one authoritative database, all credentials preserved.")
    for table,n in sorted(counts.items()):print(table+":",n)
if __name__=="__main__":main()
