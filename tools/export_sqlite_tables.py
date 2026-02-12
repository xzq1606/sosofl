import argparse
import base64
import csv
import os
import re
import sqlite3
from pathlib import Path


def _safe_name(s: str) -> str:
    s = re.sub(r"[^\w.\-]+", "_", s, flags=re.UNICODE)
    return s.strip("._") or "db"


def _coerce_cell(v):
    if v is None:
        return None
    if isinstance(v, memoryview):
        v = v.tobytes()
    if isinstance(v, (bytes, bytearray)):
        return "base64:" + base64.b64encode(bytes(v)).decode("ascii")
    return v


def _find_db_files(root: Path) -> list[Path]:
    if root.is_file():
        return [root]
    db_files: list[Path] = []
    for pattern in ("*.vscdb", "*.db"):
        db_files.extend(root.rglob(pattern))
    return sorted({p.resolve() for p in db_files})


def _list_tables(con: sqlite3.Connection) -> list[str]:
    cur = con.cursor()
    rows = cur.execute(
        "select name from sqlite_master where type='table' and name not like 'sqlite_%' order by name"
    ).fetchall()
    return [r[0] for r in rows]


def export_db(db_path: Path, out_root: Path) -> dict:
    db_path = db_path.resolve()
    out_dir = out_root / _safe_name(f"{db_path.parent.name}__{db_path.name}")
    out_dir.mkdir(parents=True, exist_ok=True)

    con = sqlite3.connect(str(db_path))
    con.row_factory = sqlite3.Row
    try:
        tables = _list_tables(con)
        summary = {"db": str(db_path), "out_dir": str(out_dir), "tables": []}

        for t in tables:
            cur = con.cursor()
            try:
                row_count = cur.execute(f'SELECT COUNT(1) FROM "{t}"').fetchone()[0]
            except sqlite3.Error:
                row_count = None

            out_csv = out_dir / f"{_safe_name(t)}.csv"
            summary["tables"].append(
                {"table": t, "rows": row_count, "csv": str(out_csv)}
            )

            cur = con.cursor()
            cur.execute(f'SELECT * FROM "{t}"')
            fieldnames = [d[0] for d in cur.description] if cur.description else []

            with out_csv.open("w", encoding="utf-8-sig", newline="") as f:
                w = csv.DictWriter(f, fieldnames=fieldnames, extrasaction="ignore")
                w.writeheader()
                while True:
                    rows = cur.fetchmany(2000)
                    if not rows:
                        break
                    for r in rows:
                        rr = {k: _coerce_cell(r[k]) for k in fieldnames}
                        w.writerow(rr)

        return summary
    finally:
        con.close()


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument(
        "path",
        help="SQLite db file path, or a directory to scan for *.vscdb/*.db",
    )
    ap.add_argument(
        "--out",
        default="sqlite_exports",
        help="Output directory (default: ./sqlite_exports)",
    )
    args = ap.parse_args()

    src = Path(args.path).expanduser()
    out_root = Path(args.out).expanduser()
    if not out_root.is_absolute():
        out_root = (Path.cwd() / out_root).resolve()
    out_root.mkdir(parents=True, exist_ok=True)

    db_files = _find_db_files(src)
    if not db_files:
        raise SystemExit(f"No *.vscdb or *.db found under: {src}")

    print(f"Found {len(db_files)} db file(s). Exporting to: {out_root}")
    for i, db in enumerate(db_files, 1):
        print(f"[{i}/{len(db_files)}] {db}")
        summary = export_db(db, out_root)
        print(f"  -> {summary['out_dir']} ({len(summary['tables'])} tables)")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())

