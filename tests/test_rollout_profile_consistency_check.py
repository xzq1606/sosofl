import subprocess
import sys
from pathlib import Path


def test_rollout_profile_consistency_check_ok(tmp_path: Path):
    p = subprocess.run(
        [
            sys.executable,
            "-m",
            "tools.rollout_profile_consistency_check",
            "--root",
            str(Path(__file__).resolve().parents[1]),
            "--output-dir",
            str(tmp_path),
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    assert p.returncode == 0
    assert (tmp_path / "rollout_profile_consistency_report.json").exists()

