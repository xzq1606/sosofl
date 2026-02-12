import json
import tempfile
import unittest
from pathlib import Path


class TestTelegramNotifierPipelineSnippet(unittest.TestCase):
    def test_pipeline_snippet_includes_key_fields(self):
        import tools.telegram_notifier as tn

        with tempfile.TemporaryDirectory() as d:
            out = Path(d)
            (out / "pipeline_report.json").write_text(
                json.dumps(
                    {
                        "stage": "LIVE",
                        "ok": False,
                        "freeze_change": True,
                        "reasons": ["alpha_canary_gate_no_go", "freeze_change=true"],
                        "steps": [{"step": "strategy_refresh"}, {"step": "alpha_canary_gate"}],
                        "alpha_canary_gate": {"report": {"plan": {"top1_weight": 0.6, "hhi": 0.4}}},
                        "exec_quality_redline_gate": {"report": {"ok": False, "stats": {"timeout_order_rate": {"p90": 0.0123}, "order_error_rate": {"p90": 0.0022}}}},
                        "cost_deviation_redline_gate": {"report": {"ok": True, "stats": {"total_cost_bps": {"p90": 12.3}}}},
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            a = {"kind": "phase_e_pipeline", "status": "NO_GO", "severity": "CRITICAL", "reasons": ["x"]}
            s = tn._format_pipeline_snippet(out, a)
            self.assertIn("PIPELINE", s)
            self.assertIn("freeze_change=true", s)
            self.assertIn("stage=LIVE", s)
            self.assertIn("top1=0.600", s)
            self.assertIn("hhi=0.400", s)
            self.assertIn("execq_ok=false", s)
            self.assertIn("cost_ok=true", s)
