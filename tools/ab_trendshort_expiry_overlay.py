from __future__ import annotations

import argparse
import json
import os
import time
from pathlib import Path


def _read_json(path: Path) -> dict:
    try:
        obj = json.loads(path.read_text(encoding="utf-8"))
        return obj if isinstance(obj, dict) else {}
    except Exception:
        return {}


def _write_json(path: Path, obj: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--output-dir", default="")
    ap.add_argument("--base-cfg", default="configs/research_trendshort_minimal.json")
    ap.add_argument("--overlay-cfg", default="configs/research_trendshort_expiry_overlay.json")
    ap.add_argument("--run-id", default="")
    args = ap.parse_args()

    output_dir = str(args.output_dir or "").strip() or str(os.environ.get("OUTPUT_DIR", "reports") or "reports").strip() or "reports"
    out_root = Path(output_dir).resolve()
    rid = str(args.run_id or "").strip() or time.strftime("%Y%m%d_%H%M%S", time.gmtime())

    from tools.research_trendshort_minimal import run_one as run_baseline
    from tools.research_trendshort_expiry_overlay import run_one as run_overlay
    from tools.ab_trendshort_experiment import compare_reports

    base_rep = run_baseline(out_root, _read_json(Path(str(args.base_cfg)).resolve()), f"{rid}_baseline")
    ov_rep = run_overlay(out_root, _read_json(Path(str(args.overlay_cfg)).resolve()), f"{rid}_overlay")

    cmp_rep = compare_reports(base_rep, ov_rep, "BASELINE", "OVERLAY")
    out_dir = out_root / "research_runs" / rid / "ab_expiry_overlay"
    _write_json(out_dir / "ab_compare_report.json", cmp_rep)
    (out_dir / "ab_compare_report.md").write_text(
        "\n".join(
            [
                "# TrendShort 基线 vs 到期窗口 Overlay",
                "",
                "## 摘要（OVERLAY - BASELINE）",
                json.dumps(cmp_rep.get("delta_B_minus_A", {}), ensure_ascii=False, indent=2),
                "",
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    print(json.dumps({"ok": True, "dir": out_dir.as_posix()}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

