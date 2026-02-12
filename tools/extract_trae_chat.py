import argparse
import json
import re
import sqlite3
from pathlib import Path


def _safe_name(s: str) -> str:
    s = re.sub(r"[^\w.\-]+", "_", s, flags=re.UNICODE)
    return s.strip("._") or "db"


def _find_vscdb_files(root: Path) -> list[Path]:
    if root.is_file():
        return [root]
    return sorted({p.resolve() for p in root.rglob("*.vscdb")})


def _fetch_itemtable(con: sqlite3.Connection, key: str):
    cur = con.cursor()
    row = cur.execute('select key, value from ItemTable where key = ?', (key,)).fetchone()
    if not row:
        return None
    return row[1]


def _json_load_maybe(s: str):
    if s is None:
        return None
    s = s.strip()
    if not s:
        return None
    try:
        return json.loads(s)
    except Exception:
        return None


def _write_text(path: Path, text: str):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def extract_from_db(db_path: Path, out_root: Path) -> dict:
    db_path = db_path.resolve()
    out_dir = out_root / _safe_name(f"{db_path.parent.name}__{db_path.name}")
    out_dir.mkdir(parents=True, exist_ok=True)

    con = sqlite3.connect(str(db_path))
    try:
        out = {"db": str(db_path), "out_dir": str(out_dir), "files": []}

        key = "icube-ai-agent-storage-input-history"
        raw = _fetch_itemtable(con, key)
        if raw:
            parsed = _json_load_maybe(raw)
            lines = [f"key: {key}", f"db: {db_path}", ""]
            if isinstance(parsed, list):
                for idx, item in enumerate(parsed, 1):
                    if not isinstance(item, dict):
                        continue
                    input_text = item.get("inputText") or ""
                    parsed_query = item.get("parsedQuery")
                    lines.append(f"--- entry {idx} ---")
                    if input_text:
                        lines.append(input_text)
                        lines.append("")
                    if parsed_query:
                        try:
                            lines.append("parsedQuery:")
                            if isinstance(parsed_query, list):
                                lines.extend([str(x) for x in parsed_query])
                            else:
                                lines.append(str(parsed_query))
                            lines.append("")
                        except Exception:
                            pass
            else:
                lines.append(raw)

            out_file = out_dir / "input_history.txt"
            _write_text(out_file, "\n".join(lines).rstrip() + "\n")
            out["files"].append(str(out_file))

        key = "ChatStore"
        raw = _fetch_itemtable(con, key)
        if raw:
            parsed = _json_load_maybe(raw)
            out_file = out_dir / "ChatStore.json"
            if parsed is None:
                _write_text(out_file, raw)
            else:
                out_file.write_text(
                    json.dumps(parsed, ensure_ascii=False, indent=2),
                    encoding="utf-8",
                )
            out["files"].append(str(out_file))

        return out
    finally:
        con.close()


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("path", help="*.vscdb file path, or a directory to scan")
    ap.add_argument("--out", default="trae_chat_exports", help="Output directory")
    args = ap.parse_args()

    src = Path(args.path).expanduser()
    out_root = Path(args.out).expanduser()
    if not out_root.is_absolute():
        out_root = (Path.cwd() / out_root).resolve()
    out_root.mkdir(parents=True, exist_ok=True)

    db_files = _find_vscdb_files(src)
    if not db_files:
        raise SystemExit(f"No *.vscdb found under: {src}")

    print(f"Found {len(db_files)} vscdb file(s). Exporting to: {out_root}")
    for i, db in enumerate(db_files, 1):
        print(f"[{i}/{len(db_files)}] {db}")
        summary = extract_from_db(db, out_root)
        print(f"  -> {summary['out_dir']}")
        for f in summary["files"]:
            print(f"     - {f}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

