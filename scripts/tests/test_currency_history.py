import importlib.util
import io
import json
import tempfile
import unittest
import zipfile
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location(
    "fetch_history", ROOT / "docs/assets/life/finance/currency-calculator/fetch_history.py"
)
history = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(history)


def archive(rows):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as data:
        data.writestr("eurofxref-hist.csv", "Date,USD,CNY\n" + "\n".join(rows))
    buffer.seek(0)
    return buffer


class CurrencyHistoryTests(unittest.TestCase):
    def test_complete_archive_builds_all_three_series(self):
        days = ["2015-01-02", "2015-01-05", "2015-01-06", "2015-01-07"]
        rows = [f"{day},1.25,7.5" for day in reversed(days)]
        with patch.object(history.urllib.request, "urlopen", return_value=archive(rows)):
            result = history.fetch_history(date(2015, 1, 7))
        for pair, rate in [("EUR_CNY", 7.5), ("EUR_USD", 1.25), ("USD_CNY", 6.0)]:
            self.assertEqual(result[pair], [{"date": day, "rate": rate} for day in days])

    def test_failed_or_partial_download_preserves_published_file(self):
        today = date.today().isoformat()
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / "history.json"
            target.write_bytes(b"previous contents")
            for response in [TimeoutError(), archive([]), archive([f"{today},1,7"]),
                             archive([f"{today},N/A,7"]), archive([f"{today},1,nan"])]:
                with self.subTest(response=response), patch.object(history, "HISTORY_FILE", target):
                    with patch.object(history.urllib.request, "urlopen", side_effect=[response]):
                        with self.assertRaises((TimeoutError, ValueError)):
                            history.refresh_history()
                    self.assertEqual(target.read_bytes(), b"previous contents")

    def test_daily_update_rejects_single_day_even_when_marked_current(self):
        today = date.today().isoformat()
        series = [{"date": today, "rate": 1.0}]
        previous = json.dumps({"lastUpdate": today, "EUR_CNY": series, "EUR_USD": series})
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / "history.json"
            target.write_text(previous, encoding="utf-8")
            with patch.object(history, "HISTORY_FILE", target):
                with patch.object(history.urllib.request, "urlopen", side_effect=TimeoutError):
                    with self.assertRaises(TimeoutError):
                        history.refresh_history(if_needed=True)
            self.assertEqual(target.read_text(encoding="utf-8"), previous)

    def test_stale_or_interrupted_series_is_rejected(self):
        start = history.START_DATE
        series = [{"date": (start + timedelta(days=n)).isoformat(), "rate": 7}
                  for n in range(1, 15)]
        today = start + timedelta(days=30)
        with self.assertRaises(ValueError):
            history.validate_series(series, "EUR_CNY", today)
        with self.assertRaises(ValueError):
            history.validate_series(series + [{"date": today.isoformat(), "rate": 7}], "EUR_CNY", today)
