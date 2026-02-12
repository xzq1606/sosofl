import tempfile
from pathlib import Path


def test_read_symbols_from_whitelist_csv_reads_symbol_column():
    import run_daily_pipeline as r

    with tempfile.TemporaryDirectory() as d:
        p = Path(d) / "wl.csv"
        p.write_text("Symbol,Days\nADA/USDT,90\nBTC/USDT,90\n", encoding="utf-8")
        xs = r._read_symbols_from_whitelist_csv(str(p))
        assert xs == ["ADA/USDT", "BTC/USDT"]

