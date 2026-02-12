import argparse
import json
import re
from pathlib import Path


def _read_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except Exception:
        try:
            return path.read_text(encoding="utf-8-sig")
        except Exception:
            return ""


def _safe_name(s: str) -> str:
    s = re.sub(r"[^\w.\-]+", "_", s, flags=re.UNICODE)
    return s.strip("._") or "history"


def _iter_input_history_files(root: Path) -> list[Path]:
    if root.is_file():
        return [root]
    return sorted({p.resolve() for p in root.rglob("input_history.txt")})


def _extract_entries(text: str) -> list[str]:
    parts = re.split(r"(?m)^--- entry \d+ ---\s*$", text)
    out: list[str] = []
    for p in parts:
        p = p.strip()
        if not p or p.startswith("key:"):
            continue
        out.append(p)
    return out


def _redact(text: str) -> str:
    patterns = [
        (re.compile(r"(?i)\b(api[_-]?key|secret|access[_-]?token|refresh[_-]?token)\b\s*[:=]\s*['\"]?([A-Za-z0-9_\-]{10,})['\"]?"), r"\1: [REDACTED]"),
        (re.compile(r"(?i)\b(binance|okx|bybit).{0,40}\b(secret|sk)\b\s*[:=]\s*['\"]?([A-Za-z0-9_\-]{10,})['\"]?"), r"\1 \2: [REDACTED]"),
        (re.compile(r"\bsk-[A-Za-z0-9]{20,}\b"), "sk-[REDACTED]"),
        (re.compile(r"\bAKIA[0-9A-Z]{16}\b"), "AKIA[REDACTED]"),
    ]
    for pat, repl in patterns:
        text = pat.sub(repl, text)
    return text


def _collect_highlights(entries: list[str], limit: int = 200) -> dict:
    kw = [
        r"quant-sosofl",
        r"quant-lite",
        r"quant-system",
        r"m\d+",
        r"acceptance",
        r"testnet",
        r"prod",
        r"binance",
        r"risk",
        r"gate",
        r"milestone",
    ]
    combined = "\n".join(entries)
    hits: dict[str, int] = {}
    for k in kw:
        try:
            c = len(re.findall(k, combined, flags=re.IGNORECASE))
        except Exception:
            c = 0
        if c:
            hits[k] = c

    paths = re.findall(r"(?i)\b[A-Z]:\\[^\s\"']{3,}", combined)
    path_counts: dict[str, int] = {}
    for p in paths:
        p2 = p.rstrip(".,;:)]}>")
        path_counts[p2] = path_counts.get(p2, 0) + 1
    top_paths = sorted(path_counts.items(), key=lambda x: x[1], reverse=True)[:limit]
    return {"keyword_hits": hits, "top_paths": top_paths}


def ingest(src: Path, out_md: Path, redact: bool) -> dict:
    files = _iter_input_history_files(src)
    if not files:
        raise SystemExit(f"No input_history.txt found under: {src}")

    all_entries: list[dict] = []
    for f in files:
        text = _read_text(f)
        entries = _extract_entries(text)
        if redact:
            entries = [_redact(e) for e in entries]
        all_entries.append(
            {
                "source": str(f),
                "entries": entries,
            }
        )

    flat_entries: list[str] = []
    for x in all_entries:
        flat_entries.extend([e for e in x["entries"] if isinstance(e, str)])

    highlights = _collect_highlights(flat_entries)

    lines: list[str] = []
    lines.append("# Trae 历史记录（导入版）")
    lines.append("")
    lines.append("## 摘要")
    lines.append(f"- 来源文件数：{len(files)}")
    lines.append(f"- 记录条目数：{len(flat_entries)}")
    if highlights["keyword_hits"]:
        lines.append("- 关键词命中：")
        for k, c in sorted(highlights["keyword_hits"].items(), key=lambda x: x[1], reverse=True):
            lines.append(f"  - {k}: {c}")
    if highlights["top_paths"]:
        lines.append("- 高频路径（Top 20）：")
        for p, c in highlights["top_paths"][:20]:
            lines.append(f"  - {p} ({c})")
    lines.append("")

    for bundle in all_entries:
        src_file = bundle["source"]
        entries = bundle["entries"]
        lines.append("## 来源")
        lines.append(f"- {src_file}")
        lines.append("")
        for i, e in enumerate(entries, 1):
            lines.append(f"### 记录 {i}")
            lines.append("")
            lines.append("```text")
            lines.append(e.rstrip())
            lines.append("```")
            lines.append("")

    out_md.parent.mkdir(parents=True, exist_ok=True)
    out_md.write_text("\n".join(lines).rstrip() + "\n", encoding="utf-8")

    out_json = out_md.with_suffix(".index.json")
    out_json.write_text(
        json.dumps(
            {
                "source_root": str(src.resolve()),
                "files": [str(p) for p in files],
                "entries": all_entries,
                "highlights": highlights,
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )

    return {
        "out_md": str(out_md),
        "out_index": str(out_json),
        "files": len(files),
        "entries": len(flat_entries),
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("path", help="chat_readable 目录或 input_history.txt 文件路径")
    ap.add_argument("--out", default="docs/trae_history_ingested.md", help="输出 Markdown 路径")
    ap.add_argument("--no-redact", action="store_true", help="不做脱敏（不推荐）")
    args = ap.parse_args()

    src = Path(args.path).expanduser()
    out_md = Path(args.out).expanduser()
    if not out_md.is_absolute():
        out_md = (Path.cwd() / out_md).resolve()
    result = ingest(src, out_md, redact=not args.no_redact)
    print(f"WROTE {result['out_md']}")
    print(f"WROTE {result['out_index']}")
    print(f"FILES {result['files']} ENTRIES {result['entries']}")


if __name__ == "__main__":
    main()
