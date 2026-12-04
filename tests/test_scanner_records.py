#!/usr/bin/env python3
"""Display-only all-records board. No network, no secrets printed."""
import os, sys, unittest
from datetime import datetime
from zoneinfo import ZoneInfo

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
import scanner_records as sr

PT = ZoneInfo("America/Los_Angeles")


class LiveBotRecordTest(unittest.TestCase):
    def test_excludes_test_fills_from_bot_record(self):
        live = {
            "start_balance": 50,
            "start_at_pt": "Dec 3, 3:11 PM PT",
            "trades": [
                {"status": "settled", "pnl": 1.77, "won": True},
                {"status": "settled", "pnl": -0.23, "test": True, "label": "TEST 22¢"},
                {"status": "unfilled", "test": True, "label": "TEST $0.50"},
                {"status": "unfilled", "total": 3.19},
            ],
        }
        rec = sr.live_bot_record(live)
        self.assertEqual((rec["w"], rec["l"]), (1, 0))
        self.assertEqual(rec["pnl"], 1.77)
        self.assertEqual(rec["winRate"], 100.0)
        self.assertEqual(rec["equity"], 51.77)
        self.assertTrue(rec["hasTest"])
        self.assertIn("TEST", rec["testNote"])
        self.assertIn("22¢", rec["testNote"])

    def test_label_alone_marks_test(self):
        live = {"start_balance": 50, "trades": [
            {"status": "settled", "pnl": -0.23, "label": "TEST 22¢"},
        ]}
        rec = sr.live_bot_record(live)
        self.assertEqual((rec["w"], rec["l"], rec["pnl"]), (0, 0, 0.0))


class PaperAndLearningTest(unittest.TestCase):
    def test_v2_and_retired_v1(self):
        v2 = {"wins": 34, "losses": 10, "pnl": 80.43, "equity": 180.43,
              "win_rate": 77.3, "created_at": "2026-11-29T11:35:26Z",
              "short_name": "Version 2.2", "open_positions": []}
        rec = sr.paper_book_record(v2)
        self.assertEqual((rec["w"], rec["l"]), (34, 10))
        self.assertEqual(rec["pnl"], 80.43)
        self.assertEqual(rec["winRate"], 77.3)
        self.assertIn("Nov 29", rec["period"])

        v1 = dict(v2, wins=28, losses=21, pnl=10.01, equity=110.01, win_rate=57.1,
                  retired=True, retired_note="retired Dec 3", open_positions=[{}])
        r1 = sr.paper_book_record(v1)
        self.assertEqual(r1["pending"], 1)
        self.assertTrue(r1["retired"])

    def test_learning_starting_when_missing_and_reads_published_file(self):
        board = sr.build(now=datetime(2026, 12, 3, 22, 30, tzinfo=PT), sources={
            "published": {}, "sides": {}, "btc_state": {}, "btc_live": {},
        })
        row = [r for r in board["rows"] if r["id"] == "learning-pick-trading"][0]
        self.assertEqual(row["status"], "starting")
        self.assertIsNone(row["pnl"])

        board2 = sr.build(now=datetime(2026, 12, 3, 22, 30, tzinfo=PT), sources={
            "published": {}, "sides": {}, "btc_state": {}, "btc_live": {},
            "learning": {"pickTrading": {"w": 4, "l": 2, "pnl": 3.5, "startedAt": "2026-12-04"}},
        })
        row2 = [r for r in board2["rows"] if r["id"] == "learning-pick-trading"][0]
        self.assertEqual(row2["status"], "live")
        self.assertEqual((row2["w"], row2["l"], row2["pnl"]), (4, 2, 3.5))


class BuildBoardTest(unittest.TestCase):
    def test_build_uses_published_and_sides_and_strips_ledgers_from_review(self):
        published = {
            "precision": {"all": {"w": 21, "l": 19, "pending": 6, "pnl": 0.89, "n": 46},
                          "started": "2026-11-30"},
            "poly": {"all": {"w": 1454, "l": 1108, "pending": 25, "pnl": 54.7},
                     "official": {"mult": 100, "updatedAt": "Thu Dec 3 · 7:59 AM PT",
                                  "all": {"w": 94, "l": 39, "pending": 1, "pnl": 435.02,
                                          "from": "2026-11-26", "to": "2026-12-02"}}},
            "kalshi": {"all": {"w": 172, "l": 163, "pending": 13, "pnl": -25.76},
                       "official": {"mult": 1, "all": {"w": 41, "l": 31, "pnl": -12.04,
                                                       "from": "2026-11-26", "to": "2026-12-02"}}},
        }
        sides = {
            "kalshi": {"all": {"w": 2, "l": 2, "pnl": 2.17}, "equity": 102.17, "open": 0},
            "poly": {"all": {"w": 35, "l": 75, "pnl": 7.13}, "equity": 107.59, "open": 2},
            "optimal": {"all": {"w": 1, "l": 15, "pnl": -27.31}, "equity": 72.69, "open": 0},
        }
        btc_state = {"race": {
            "v2": {"wins": 34, "losses": 10, "pnl": 80.43, "equity": 180.43, "win_rate": 77.3,
                   "created_at": "2026-11-29T11:35:26Z", "short_name": "Version 2.2"},
            "v1": {"wins": 28, "losses": 21, "pnl": 10.01, "equity": 110.01, "win_rate": 57.1,
                   "created_at": "2026-11-29T11:35:26Z", "short_name": "Version 1.2",
                   "retired": True, "retired_note": "Retired Dec 3, 2026.", "open_positions": [{}]},
        }}
        live = {"start_balance": 50, "start_at_pt": "Dec 3, 3:11 PM PT",
                "updated_at_pt": "Dec 3, 10:03 PM PT",
                "trades": [{"status": "settled", "pnl": 1.77}]}
        board = sr.build(
            now=datetime(2026, 12, 3, 22, 30, tzinfo=PT),
            sources={"published": published, "sides": sides, "btc_state": btc_state, "btc_live": live},
            started_at="Sun Nov 29 · 10:53 AM PT", race_no=2,
        )
        by = {r["id"]: r for r in board["rows"]}
        self.assertEqual(by["kalshi-live"]["name"], "Kalshi Scanner · raw ledger")
        self.assertEqual((by["kalshi-live"]["w"], by["kalshi-live"]["l"], by["kalshi-live"]["pnl"]), (21, 19, 0.89))
        self.assertIn("Dec 4, 8:15 AM PT", by["kalshi-live"]["period"])
        self.assertEqual((by["poly"]["w"], by["poly"]["l"], by["poly"]["pnl"]), (1454, 1108, 54.7))
        self.assertIsNone(by["poly"]["secondary"])  # official scorecard is pre-reset; shown separately
        self.assertEqual(by["kalshi-prescreen"]["status"], "starting")
        self.assertIn("not reset", by["btc-v2"]["period"])
        self.assertIn("not reset", by["btc-live"]["period"])
        self.assertIn("Bitcoin bot not reset", board["freshStart"]["text"])
        self.assertEqual(by["kalshi-retired"]["status"], "retired")
        self.assertEqual((by["race-poly"]["w"], by["race-poly"]["l"], by["race-poly"]["pnl"]), (35, 75, 7.13))
        self.assertEqual(by["race-poly"]["pending"], 2)
        self.assertEqual((by["btc-v2"]["w"], by["btc-v2"]["l"], by["btc-v2"]["pnl"]), (34, 10, 80.43))
        self.assertEqual(by["btc-v1"]["status"], "retired")
        self.assertEqual((by["btc-live"]["w"], by["btc-live"]["l"], by["btc-live"]["pnl"]), (1, 0, 1.77))
        self.assertEqual(by["btc-live"]["status"], "live-money")
        self.assertEqual(by["learning-pick-trading"]["status"], "starting")
        # review never includes a trades ledger
        review = sr.public_review(board)
        self.assertNotIn("trades", review)
        self.assertTrue(all("trades" not in r for r in review["rows"]))
        self.assertEqual(len(review["rows"]), len(board["rows"]))

    def test_fresh_rows_use_cutoff_records_and_learning_feeds(self):
        sides = {"poly": {"all": {"w": 35, "l": 75, "pnl": 7.13}, "fresh": {"w": 1, "l": 0, "pnl": 2.5, "n": 1},
                          "freshOpen": 2, "open": 5}}
        learning = {"generatedPt": "Dec 4, 2026, 9:00 AM PT", "trial": {"startPt": "Dec 4, 2026, 8:15 AM PT", "endPt": "Dec 6, 2026, 8:15 AM PT", "status": "Running"},
                    "feeds": {"kalshi_scanner": {"screened": 4, "passed": 1, "skipped": 3, "w": 0, "l": 0, "open": 1, "pnl": 0, "version": 1,
                                                 "topSkip": {"reason": "verdict LEAN not in STRONG+GOOD", "n": 3}},
                              "polymarket_scanner": {"screened": 20, "passed": 2, "skipped": 18, "w": 1, "l": 1, "open": 0, "pnl": -0.4, "version": 1}},
                    "combined": {"w": 1, "l": 1, "open": 1, "pnl": -0.4}}
        board = sr.build(now=datetime(2026, 12, 4, 9, 0, tzinfo=PT),
                         sources={"published": {}, "sides": sides, "btc_state": {}, "learning": learning})
        by = {r["id"]: r for r in board["rows"]}
        self.assertEqual((by["race-poly"]["w"], by["race-poly"]["l"], by["race-poly"]["pending"]), (1, 0, 2))
        self.assertEqual(by["kalshi-prescreen"]["name"], "Kalshi Scanner")
        self.assertEqual(by["kalshi-prescreen"]["pending"], 1)
        self.assertIn("4 screened · 1 passed · 3 skipped", by["kalshi-prescreen"]["secondary"]["text"])
        self.assertEqual((by["poly-prescreen"]["w"], by["poly-prescreen"]["l"], by["poly-prescreen"]["pnl"]), (1, 1, -0.4))
        self.assertEqual((by["learning-pick-trading"]["w"], by["learning-pick-trading"]["l"]), (1, 1))
        self.assertEqual([r["id"] for r in board["rows"]][:2], ["kalshi-prescreen", "poly-prescreen"])

    def test_encrypted_live_without_key_is_unavailable_not_guessed(self):
        board = sr.build(now=datetime(2026, 12, 3, 22, 30, tzinfo=PT), sources={
            "published": {}, "sides": {}, "btc_state": {},
            "btc_live": {"enc": 1, "v": 1, "iv": "AA==", "ct": "AA==", "tag": "AA=="},
            "btc_live_gate": {"salt": "00", "hash": "aa", "iters": 100000},
        }, passcode=None)
        live = [r for r in board["rows"] if r["id"] == "btc-live"][0]
        self.assertEqual(live["status"], "unavailable")
        self.assertIsNone(live["pnl"])


if __name__ == "__main__":
    unittest.main()
