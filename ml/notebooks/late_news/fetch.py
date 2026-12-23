"""Late injury news study, step 1: the report current shortly before each tip-off (cached PDFs).

For every regular-season game day of 2021-22..2024-25 (hourly reports; 2025-26 is the test season
and stays untouched), read each game's tip-off time off the morning report, then cache the latest
report published at least LEAD minutes before each distinct tip-off. Writes
data/late_news/cutoffs.parquet (game_date, matchup, tip_et, late_file, late_published).

Days are fetched in an interleaved order, so a partial run is a fair sample of all four seasons.

Usage: uv run python notebooks/late_news/fetch.py
"""

import io
import re
from concurrent.futures import ProcessPoolExecutor
from datetime import datetime, timedelta

import pandas as pd
import pdfplumber

from tipoff.config import DATA_DIR, STAGED_DIR
from tipoff.ingest.injury_report import RAW_INJURY_DIR, SNAPSHOTS_FILE, ReportStore

LEAD = timedelta(minutes=15)
OUT = DATA_DIR / "late_news" / "cutoffs.parquet"
TIME_RE = re.compile(r"(\d{2}):(\d{2})\s*\(ET\)")
MATCHUP_RE = re.compile(r"[A-Z]{2,3}@[A-Z]{2,3}")
DAY_RE = re.compile(r"\d{2}/\d{2}/\d{4}")


def tips(args: tuple[pd.Timestamp, str]) -> list[dict]:
    """Tip-off times of ``day``'s games as printed on report ``name``."""
    day, name = args
    with pdfplumber.open(io.BytesIO((RAW_INJURY_DIR / name).read_bytes())) as doc:
        text = "\n".join(p.extract_text(x_tolerance=1.5) or "" for p in doc.pages)
    out, current, tip = [], None, None
    for line in text.splitlines():
        if line.startswith("Injury Report"):
            continue
        if d := DAY_RE.search(line):
            current, tip = pd.to_datetime(d.group(), format="%m/%d/%Y"), None
        if t := TIME_RE.search(line):  # printed once for all games at that time
            h, mi = int(t.group(1)), int(t.group(2))
            h = h if h >= 10 else h + 12  # no AM/PM printed; no game tips before 10 AM ET
            tip = current + pd.Timedelta(hours=h, minutes=mi) if current is not None else None
        if (m := MATCHUP_RE.search(line)) and current == day and tip is not None:
            out.append({"game_date": day, "matchup": m.group(), "tip_et": tip})
    return out


def main() -> None:
    snaps = pd.read_parquet(STAGED_DIR / SNAPSHOTS_FILE)
    snaps = snaps[(snaps["snapshot"] == "am") & snaps["report_file"].notna()
                  & snaps["game_date"].between("2021-10-18", "2025-06-30")]  # fmt: skip
    with ProcessPoolExecutor(6) as ex:
        rows = ex.map(tips, zip(snaps["game_date"], snaps["report_file"], strict=True),
                      chunksize=16)  # fmt: skip
        games = pd.DataFrame([r for day in rows for r in day]).drop_duplicates(
            ["game_date", "matchup"]
        )
    print(f"{len(games)} games on {games['game_date'].nunique()} of {len(snaps)} days", flush=True)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    store = ReportStore()
    days = sorted(games["game_date"].unique())
    order = [d for k in range(8) for d in days[k::8]]
    done = []
    for i, day in enumerate(order):
        g = games[games["game_date"] == day].copy()
        reports = {}
        for t in g["tip_et"].unique():
            cutoff: datetime = (pd.Timestamp(t) - LEAD).to_pydatetime()
            reports[t] = store.as_of(cutoff)
        g["late_file"] = [reports[t].filename if reports[t] else None for t in g["tip_et"]]
        g["late_published"] = [reports[t].published if reports[t] else pd.NaT for t in g["tip_et"]]
        done.append(g)
        if (i + 1) % 20 == 0 or i + 1 == len(order):
            store.save_index()
            pd.concat(done, ignore_index=True).to_parquet(OUT, index=False)
            print(f"{i + 1}/{len(order)} days", flush=True)


if __name__ == "__main__":
    main()
