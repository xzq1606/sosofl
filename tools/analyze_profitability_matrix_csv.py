from __future__ import annotations

import argparse
import csv
from collections import defaultdict
from pathlib import Path


def _parse_float(x: object) -> float:
    try:
        return float(x)  # type: ignore[arg-type]
    except Exception:
        return 0.0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--matrix-csv", required=True)
    ap.add_argument("--window", default="[30d_ago,0d_ago]")
    ap.add_argument("--top", type=int, default=8)
    ap.add_argument("--show-always-negative", action="store_true")
    args = ap.parse_args(argv)

    p = Path(str(args.matrix_csv)).resolve()
    with p.open("r", encoding="utf-8", errors="ignore", newline="") as f:
        rd = csv.DictReader(f)
        headers = [str(h or "").strip() for h in (rd.fieldnames or [])]
        if len(headers) < 4:
            raise SystemExit(f"unexpected headers: {headers}")
        windows = headers[3:]
        want_window = str(args.window).strip()
        if want_window not in windows:
            raise SystemExit(f"window={want_window} not found; windows={windows}")

        groups: dict[tuple[str, str], list[dict[str, str]]] = defaultdict(list)
        for r in rd:
            scenario = str((r or {}).get("scenario") or "").strip()
            kind = str((r or {}).get("kind") or "").strip()
            if not scenario or not kind:
                continue
            groups[(scenario, kind)].append({k: (v or "") for k, v in (r or {}).items()})

    print(f"matrix_csv={p.as_posix()}")
    print(f"windows={windows}")

    for key in sorted(groups.keys()):
        rows = groups[key]
        n = len(rows)
        print()
        print(f"scenario={key[0]}")
        print(f"kind={key[1]}")
        print(f"n_symbols={n}")

        for w in windows:
            pos = sum(1 for r in rows if _parse_float(r.get(w, 0.0)) > 0.0)
            print(f"pos_ratio {w}: {pos}/{n} = {pos / n:.3f}")

        scored = []
        for r in rows:
            sym = str(r.get("symbol", "")).strip()
            v = _parse_float(r.get(want_window, 0.0))
            scored.append((v, sym))
        scored.sort()
        worst = scored[: int(args.top)]
        best = list(reversed(scored[-int(args.top) :]))
        neg_syms = [s for v, s in scored if v <= 0.0]
        always_negative = []
        if bool(args.show_always_negative):
            for r in rows:
                sym = str(r.get("symbol", "")).strip()
                if not sym:
                    continue
                ok = True
                for w in windows:
                    if _parse_float(r.get(w, 0.0)) >= 0.0:
                        ok = False
                        break
                if ok:
                    always_negative.append(sym)
            always_negative.sort()
        print(f"neg_symbols@{want_window}={len(neg_syms)}")
        if bool(args.show_always_negative):
            print(f"always_negative@all_windows={always_negative}")
        print(f"worst@{want_window}={worst}")
        print(f"best@{want_window}={best}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
