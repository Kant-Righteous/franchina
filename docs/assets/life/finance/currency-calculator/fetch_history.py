#!/usr/bin/env python3
"""下载并校验欧洲中央银行自 2015 年起的历史汇率。"""

import argparse
import csv
import io
import json
import math
import os
import tempfile
import urllib.request
import zipfile
from datetime import date, timedelta
from pathlib import Path

ECB_ARCHIVE = "https://www.ecb.europa.eu/stats/eurofxref/eurofxref-hist.zip"
HISTORY_FILE = Path(__file__).with_name("history.json")
START_DATE = date(2015, 1, 1)
MAX_GAP = timedelta(days=7)


def validate_series(series, pair, today):
    previous = START_DATE
    for item in series:
        day = date.fromisoformat(item["date"])
        rate = item["rate"]
        if not math.isfinite(rate) or rate <= 0:
            raise ValueError(f"{pair}: invalid rate on {day}")
        if day <= previous or day > today or day - previous > MAX_GAP:
            raise ValueError(f"{pair}: invalid history interval {previous} to {day}")
        previous = day
    if not series or today - previous > MAX_GAP:
        raise ValueError(f"{pair}: missing recent history through {today}")
    if len(series) < (today - START_DATE).days * 0.6:
        raise ValueError(f"{pair}: too few daily observations ({len(series)})")


def fetch_history(today):
    with urllib.request.urlopen(ECB_ARCHIVE, timeout=60) as response:
        archive = io.BytesIO(response.read())
    with zipfile.ZipFile(archive) as zipped, zipped.open("eurofxref-hist.csv") as data:
        rows = sorted(
            (row for row in csv.DictReader(io.TextIOWrapper(data, encoding="utf-8-sig"))
             if row["Date"] >= START_DATE.isoformat()),
            key=lambda row: row["Date"],
        )

    history = {"EUR_CNY": [], "EUR_USD": [], "USD_CNY": []}
    for row in rows:
        day = row["Date"]
        cny = float(row["CNY"])
        usd = float(row["USD"])
        history["EUR_CNY"].append({"date": day, "rate": cny})
        history["EUR_USD"].append({"date": day, "rate": usd})
        history["USD_CNY"].append({"date": day, "rate": cny / usd})

    for pair, series in history.items():
        validate_series(series, pair, today)
    history["lastUpdate"] = today.isoformat()
    return history


def refresh_history(if_needed=False):
    today = date.today()
    if if_needed:
        try:
            existing = json.loads(HISTORY_FILE.read_text(encoding="utf-8"))
            for pair in ("EUR_CNY", "EUR_USD"):
                validate_series(existing[pair], pair, today)
            latest = min(date.fromisoformat(existing[pair][-1]["date"])
                         for pair in ("EUR_CNY", "EUR_USD"))
            if existing.get("lastUpdate") == today.isoformat() or (today - latest).days <= 1:
                return
        except (FileNotFoundError, ValueError, KeyError, TypeError) as error:
            print(f"Rebuilding history: {error}")

    history = fetch_history(today)
    output = tempfile.NamedTemporaryFile(
        mode="w", encoding="utf-8", dir=HISTORY_FILE.parent, delete=False
    )
    temporary = Path(output.name)
    try:
        with output:
            json.dump(history, output, allow_nan=False)
        temporary.chmod(0o644)
        os.replace(temporary, HISTORY_FILE)
    finally:
        temporary.unlink(missing_ok=True)
    print(f"Saved {len(history['EUR_CNY'])} trading days to {HISTORY_FILE}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--if-needed", action="store_true")
    refresh_history(parser.parse_args().if_needed)
