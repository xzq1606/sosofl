import csv
import tempfile
from pathlib import Path


def _write_plan(path: Path, rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as f:
        wr = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        wr.writeheader()
        for r in rows:
            wr.writerow(r)


def test_compare_plans_overlap_and_hhi():
    import tools.shadow_cc_compare as scc

    with tempfile.TemporaryDirectory() as d:
        root = Path(d)
        champ = root / "execution_plan_20260101.csv"
        chall = root / "execution_plan_20260101_chall.csv"

        _write_plan(
            champ,
            [
                {"Symbol": "BTCUSDT", "Weight": 0.6},
                {"Symbol": "ETHUSDT", "Weight": 0.4},
            ],
        )
        _write_plan(
            chall,
            [
                {"symbol": "BTCUSDT", "weight": 0.5},
                {"symbol": "BNBUSDT", "weight": 0.5},
            ],
        )

        rep = scc.compare_plans(champ, chall)
        ov = rep.get("overlap") or {}
        assert ov.get("intersection") == 1
        assert ov.get("union") == 3
        assert abs(float(ov.get("jaccard")) - (1.0 / 3.0)) < 1e-9
        assert rep["champion"]["hhi"] is not None
        assert rep["challenger"]["hhi"] is not None

