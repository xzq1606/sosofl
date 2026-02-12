from __future__ import annotations

import argparse
import json
import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path


@dataclass(frozen=True)
class _Event:
    ts_ms: int
    label: str
    products: tuple[str, ...]


def _to_ms(dt: datetime) -> int:
    return int(dt.timestamp() * 1000)


def _utc_dt(ts_ms: int) -> datetime:
    return datetime.fromtimestamp(int(ts_ms) / 1000.0, tz=timezone.utc)


def _friday_0800_utc(d: datetime) -> datetime:
    dt = d.astimezone(timezone.utc).replace(hour=8, minute=0, second=0, microsecond=0)
    wd = int(dt.weekday())
    add = (4 - wd) % 7
    return dt + timedelta(days=add)


def _last_friday_of_month_0800_utc(year: int, month: int) -> datetime:
    dt = datetime(year, month, 1, tzinfo=timezone.utc) + timedelta(days=40)
    dt = dt.replace(day=1) - timedelta(days=1)
    dt = dt.replace(hour=8, minute=0, second=0, microsecond=0)
    while int(dt.weekday()) != 4:
        dt -= timedelta(days=1)
    return dt


def build_calendar(*, start_utc: datetime, weeks: int, months: int, products: tuple[str, ...]) -> dict:
    start = start_utc.astimezone(timezone.utc)
    events: list[_Event] = []

    w0 = _friday_0800_utc(start)
    for i in range(max(0, int(weeks))):
        dt = w0 + timedelta(days=7 * i)
        ts_ms = _to_ms(dt)
        events.append(_Event(ts_ms=ts_ms, label=f"weekly_{dt.strftime('%Y-%m-%d_%H:%MZ')}", products=products))

    m_start = start
    y = int(m_start.year)
    m = int(m_start.month)
    for i in range(max(0, int(months))):
        mm = m + i
        yy = y + (mm - 1) // 12
        mo = ((mm - 1) % 12) + 1
        dt = _last_friday_of_month_0800_utc(int(yy), int(mo))
        ts_ms = _to_ms(dt)
        events.append(_Event(ts_ms=ts_ms, label=f"monthly_{dt.strftime('%Y-%m-%d_%H:%MZ')}", products=products))

    uniq: dict[int, _Event] = {}
    for e in events:
        if int(e.ts_ms) not in uniq:
            uniq[int(e.ts_ms)] = e
        else:
            prev = uniq[int(e.ts_ms)]
            merged = tuple(sorted(set(prev.products).union(set(e.products))))
            uniq[int(e.ts_ms)] = _Event(ts_ms=int(e.ts_ms), label=prev.label, products=merged)

    xs = sorted(uniq.values(), key=lambda e: int(e.ts_ms))
    return {
        "version": 2,
        "timezone": "UTC",
        "generated_ts_ms": int(time.time() * 1000),
        "start_utc": start.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "events": [{"ts_ms": int(e.ts_ms), "label": str(e.label), "products": list(e.products)} for e in xs],
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="configs/options_expiry_calendar.json")
    ap.add_argument("--weeks", type=int, default=16)
    ap.add_argument("--months", type=int, default=12)
    ap.add_argument("--products", default="BTC,ETH")
    ap.add_argument("--start-utc", default="")
    args = ap.parse_args()

    if str(args.start_utc or "").strip():
        start = datetime.strptime(str(args.start_utc).strip(), "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    else:
        start = datetime.utcnow().replace(tzinfo=timezone.utc)
    products = tuple(sorted({str(x).strip().upper() for x in str(args.products or "").split(",") if str(x).strip()})) or ("BTC", "ETH")

    cal = build_calendar(start_utc=start, weeks=int(args.weeks), months=int(args.months), products=products)
    out_path = Path(str(args.out)).resolve()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(cal, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(out_path.as_posix())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

