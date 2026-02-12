import os
import subprocess
import sys


def _run(argv: list[str]) -> int:
    p = subprocess.run(argv)
    return int(p.returncode)


def main() -> int:
    rc = _run([sys.executable, "tools/no_reports_hardcode_check.py"])
    if rc != 0:
        return rc
    rc = _run([sys.executable, "tools/no_secrets_committed_check.py"])
    if rc != 0:
        return rc
    if not os.path.exists("tools/docs_sync_check.py"):
        print("DOCS_SYNC_CHECK MISSING")
        return 2
    rc = _run([sys.executable, "tools/docs_sync_check.py"])
    if rc != 0:
        return rc
    if os.path.exists("tools/docs_qa_check.py"):
        rc = _run([sys.executable, "tools/docs_qa_check.py"])
        if rc != 0:
            return rc
    if os.path.exists("tools/docs_nav_audit.py"):
        rc = _run([sys.executable, "tools/docs_nav_audit.py"])
        if rc != 0:
            return rc
    rc = _run([sys.executable, "tools/prod_env_compliance_check.py"])
    if rc != 0:
        return rc
    rc = _run([sys.executable, "tools/lock_contract_check.py"])
    if rc != 0:
        return rc
    rc = _run([sys.executable, "tools/lock_health_check.py"])
    if rc != 0:
        return rc
    rc = _run([sys.executable, "tools/module_entry_smoke_check.py"])
    if rc != 0:
        return rc
    if os.path.exists("tools/skills_check.py"):
        rc = _run([sys.executable, "tools/skills_check.py"])
        if rc != 0:
            return rc
    if os.path.exists("tools/step_a_static_check.py"):
        rc = _run([sys.executable, "tools/step_a_static_check.py"])
        if rc != 0:
            return rc
    rc = _run([sys.executable, "-m", "py_compile", "run_executor.py", "run_executor_loop.py", "tools/supervisor.py", "tools/fast_gate.py", "tools/production_gate.py"])
    if rc != 0:
        return rc
    return _run([sys.executable, "-m", "unittest", "discover", "-s", "tests", "-p", "test_*.py"])


if __name__ == "__main__":
    raise SystemExit(main())
