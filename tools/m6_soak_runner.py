import sys
import time

from tools import m6_soak_check


def _parse_int(v: str, name: str) -> int:
    try:
        return int(v)
    except Exception:
        raise SystemExit(f"Invalid {name}: {v!r}")


def main(argv: list[str] | None = None):
    argv = argv if argv is not None else sys.argv[1:]
    if len(argv) < 3:
        raise SystemExit("Usage: python -m tools.m6_soak_runner <iterations> <sleep_sec> <cfg_path>")

    iterations = _parse_int(argv[0], "iterations")
    sleep_sec = _parse_int(argv[1], "sleep_sec")
    cfg_path = argv[2]

    for i in range(iterations):
        try:
            m6_soak_check.main(cfg_path)
        except SystemExit as e:
            msg = str(e).strip()
            if msg:
                print(msg)
            raise
        if i != iterations - 1:
            time.sleep(max(0, sleep_sec))

    print("M6_SOAK_RUNNER PASS")


if __name__ == "__main__":
    main()
