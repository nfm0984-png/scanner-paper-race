"""Scoreboard fresh start (Noel, Dec 4, 2026).

Every non-BTC row on the Scoreboard counts only picks / trades first shown (or opened) at or
after this moment, starting from 0–0. Positions opened before it that settle later do NOT count.
The Bitcoin bot rows are NOT reset: they keep running from their own start.
This only changes how the board counts. Scanner ledgers, the paper race's bankrolls and
positions, and every other project's data are untouched. The pre-reset board is kept as an
encrypted backup in backup/2026-12-04/ (not on the site).
"""
from datetime import datetime
from zoneinfo import ZoneInfo

PT = ZoneInfo("America/Los_Angeles")
FRESH_START_TS = int(datetime(2026, 12, 4, 8, 15, tzinfo=PT).timestamp())
FRESH_START_PT = "Fri Dec 4, 8:15 AM PT"
FRESH_PERIOD = "since Fri Dec 4, 8:15 AM PT"
BANNER = "Fresh start since Fri Dec 4, 8:15 AM PT (Bitcoin bot not reset)"
BANNER_NOTE = ("Every row except the Bitcoin bot started at 0–0 at 8:15 AM PT and counts only picks first shown, or "
               "trades opened, at or after then. Positions opened before 8:15 that settle later do not count. "
               "Paper race bankrolls were not reset, only the records shown here.")
BTC_NOTE = "running since start (not reset)"


def after(ts):
    try:
        return ts is not None and int(ts) >= FRESH_START_TS
    except (TypeError, ValueError):
        return False
