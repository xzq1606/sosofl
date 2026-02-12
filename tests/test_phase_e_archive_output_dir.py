import json
from pathlib import Path

from tools.phase_e_archive_output_dir import archive_output_dir


def test_phase_e_archive_output_dir_dry_run(tmp_path: Path) -> None:
    out = tmp_path / "phase_e_current"
    out.mkdir(parents=True, exist_ok=True)
    (out / "decision_bundle.json").write_text(json.dumps({"stage": "TESTNET"}), encoding="utf-8")
    (out / "acceptance_runs" / "20260101_000000_aaaa").mkdir(parents=True, exist_ok=True)

    report = archive_output_dir(
        output_dir=str(out),
        archive_root=str(tmp_path / "archives"),
        label="testnet",
        rotate=True,
        rotate_min_size_mb=1e9,
        rotate_compress=True,
        mode="archive",
        apply=False,
    )
    assert report["schema"] == "phase_e_archive_output_dir_v1"
    assert report["stage"] == "TESTNET"
    assert report["run_id"] == "20260101_000000_aaaa"
    assert report["apply"] is False
