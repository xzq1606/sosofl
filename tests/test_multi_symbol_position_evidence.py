import json
import tempfile
import unittest
from pathlib import Path


def _append_jsonl(path: Path, obj: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(obj, ensure_ascii=False) + "\n")


class TestMultiSymbolPositionEvidence(unittest.TestCase):
    def test_detects_multi_symbol_evidence(self):
        import tools.multi_symbol_position_evidence as ms

        with tempfile.TemporaryDirectory() as d:
            out = Path(d)
            now_ms = ms._utc_ms()
            p = out / "live_pnl_snapshot.jsonl"
            _append_jsonl(p, {"ts_ms": now_ms - 10_000, "account": {"positions_count": 1, "total_notional": 999, "total_unrealized_pnl": 0}})
            _append_jsonl(p, {"ts_ms": now_ms - 5_000, "account": {"positions_count": 2, "total_notional": 1999, "total_unrealized_pnl": 12.3}})
            rep = ms.run(str(out), window_min=60, min_positions=2)
            self.assertTrue(rep.get("has_multi_symbol_evidence"))
            self.assertEqual(rep.get("max_positions_count"), 2)
            self.assertGreaterEqual(len(rep.get("evidence") or []), 1)
            self.assertTrue(str(rep.get("report_path") or "").endswith(".json"))

    def test_no_evidence_when_below_threshold(self):
        import tools.multi_symbol_position_evidence as ms

        with tempfile.TemporaryDirectory() as d:
            out = Path(d)
            now_ms = ms._utc_ms()
            p = out / "live_pnl_snapshot.jsonl"
            _append_jsonl(p, {"ts_ms": now_ms - 10_000, "account": {"positions_count": 1}})
            _append_jsonl(p, {"ts_ms": now_ms - 5_000, "account": {"positions_count": 1}})
            rep = ms.run(str(out), window_min=60, min_positions=2)
            self.assertFalse(rep.get("has_multi_symbol_evidence"))
            self.assertEqual(rep.get("max_positions_count"), 1)

