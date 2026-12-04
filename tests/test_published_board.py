#!/usr/bin/env python3
"""Display-only published-picks board. No network, no secrets, no capper-name assertions."""
import os, sys, unittest
from datetime import datetime
from zoneinfo import ZoneInfo

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
import published_board as pb
import race

PT = ZoneInfo("America/Los_Angeles")
_REAL_AFTER = pb._after_fresh


def setUpModule():
    # Legacy fixtures predate the Dec 4 fresh start; count them so the grading math stays tested.
    pb._after_fresh = lambda ts: True


def tearDownModule():
    pb._after_fresh = _REAL_AFTER


class FreshStartCutoffTest(unittest.TestCase):
    def test_only_picks_first_shown_after_cutoff_count(self):
        from fresh_start import FRESH_START_TS
        pb._after_fresh = _REAL_AFTER
        try:
            rec = {"picks": {
                "a": {"ticker": "KXNBAGAME-A", "side": "YES", "price": 0.5, "status": "win", "startTs": FRESH_START_TS + 9000, "firstTs": FRESH_START_TS - 60},
                "b": {"ticker": "KXNBAGAME-B", "side": "YES", "price": 0.5, "status": "loss", "startTs": FRESH_START_TS + 9000, "firstTs": FRESH_START_TS + 60},
                "c": {"ticker": "KXNBAGAME-C", "side": "YES", "price": 0.5, "status": "win", "startTs": FRESH_START_TS + 9000},
            }}
            board = pb.build(now=datetime(2026, 12, 4, 12, 0, tzinfo=PT), sources={"precision_record": rec})
            a = board["precision"]["all"]
            self.assertEqual((a["w"], a["l"]), (0, 1))
            self.assertEqual(board["freshStartTs"], FRESH_START_TS)
        finally:
            pb._after_fresh = lambda ts: True


class TestUnits(unittest.TestCase):
    def test_flat1_win_and_loss(self):
        self.assertEqual(pb.flat1_pnl("W", 0.50), 1.0)
        self.assertEqual(pb.flat1_pnl("L", 0.50), -1.0)
        self.assertAlmostEqual(pb.flat1_pnl("win", 0.80), 0.25, places=4)
        self.assertIsNone(pb.flat1_pnl("pending", 0.50))

    def test_kalshi_includes_high_price_poly_drops_priced_out(self):
        self.assertIsNotNone(pb.flat1_pnl("W", 0.9727, drop_priced_out=False))
        self.assertIsNone(pb.flat1_pnl("W", 0.9727, drop_priced_out=True))
        self.assertIsNone(pb.flat1_pnl("L", 0.02, drop_priced_out=True))
        self.assertEqual(pb.flat1_pnl("L", 0.02, drop_priced_out=False), -1.0)

    def test_official_windows_today_week_all(self):
        card = {
            "date": "2026-11-29", "w": 9, "l": 2, "pending": 2, "pnl": -0.07, "n": 13,
            "history": [
                {"date": "2026-11-28", "w": 6, "l": 5, "pending": 0, "pnl": -3.51, "n": 11},
                {"date": "2026-11-29", "w": 9, "l": 2, "pending": 2, "pnl": -0.07, "n": 13},
            ],
        }
        today = datetime(2026, 11, 30, tzinfo=PT).date()
        w = pb.official_windows(card, today)
        self.assertIsNone(w["today"])
        self.assertEqual(w["yesterday"]["w"], 9)
        self.assertEqual(w["yesterday"]["l"], 2)
        self.assertEqual(w["yesterday"]["pnl"], -0.07)
        self.assertEqual(w["week"]["days"], 2)
        self.assertEqual(w["week"]["w"], 15)
        self.assertEqual(w["all"]["n"], 24)

    def test_sport_and_soccer(self):
        self.assertEqual(pb.sport_of("EPL", "KXEPLGAME-1", ""), "Soccer")
        self.assertEqual(pb.sport_of(None, "KXNBAGAME-1", ""), "NBA")
        self.assertTrue(pb.is_soccer("MLS", None, None))
        self.assertFalse(pb.is_soccer("NBA", "KXNBA-1", "Lakers"))

    def test_verdict_needs_sample(self):
        thin = pb.rec_of([{"result": "W", "pnl": 0.5}, {"result": "L", "pnl": -1}], min_n=8)
        self.assertEqual(thin["verdict"], "thin")
        rows = [{"result": "W", "pnl": 0.5}] * 8
        self.assertEqual(pb.rec_of(rows, min_n=8)["verdict"], "working")
        rows = [{"result": "L", "pnl": -1}] * 8
        self.assertEqual(pb.rec_of(rows, min_n=8)["verdict"], "not-working")

    def test_build_from_sources_and_hides_cappers_in_public_review(self):
        src = {
            "kalshi_record": {"picks": {
                "a": {"capper": "alpha", "ticker": "KXEPLGAME-1", "side": "Yes", "price": 0.60,
                      "startTs": int(datetime(2026, 11, 29, 12, tzinfo=PT).timestamp()), "combo": False, "status": "win", "league": "EPL"},
                "b": {"capper": "beta", "ticker": "KXNBA-1", "side": "Yes", "price": 0.55,
                      "startTs": int(datetime(2026, 11, 29, 12, tzinfo=PT).timestamp()), "combo": False, "status": "loss", "league": "NBA"},
            }},
            "kalshi_card": {"date": "2026-11-29", "w": 1, "l": 1, "pending": 0, "pnl": -0.33, "n": 2,
                            "history": [{"date": "2026-11-29", "w": 1, "l": 1, "pending": 0, "pnl": -0.33, "n": 2}]},
            "poly_history": {"picks": {}},
            "poly_card": {"date": "2026-11-29", "w": 0, "l": 0, "history": []},
        }
        board = pb.build(now=datetime(2026, 11, 30, 0, 30, tzinfo=PT), sources=src)
        self.assertEqual(board["kalshi"]["yesterday"]["w"], 1)
        self.assertEqual(board["kalshi"]["yesterday"]["l"], 1)
        soccer = [r for r in board["kalshi"]["byTab"] if r["label"] == "Soccer"]
        self.assertTrue(soccer and soccer[0]["w"] == 1)
        review = pb.public_review(board)
        blob = str(review)
        self.assertNotIn("alpha", blob)
        self.assertNotIn("beta", blob)

    def test_scorecard_prior_unchanged_and_lock_rule_intact(self):
        # Funding helpers and lock constants must stay exactly as they were.
        self.assertEqual(race.CO_LOCK_VALUE, 1.50)
        self.assertEqual(race.CO_LOCK_DROP, 0.08)
        self.assertEqual(race.CO_LOCK_MAXPX, 0.60)
        self.assertTrue(race.CO_LOCK_ON)
        st = race.new_state()
        st["scorecards"] = {"kalshi": {}}
        self.assertEqual(race.scorecard_prior(st, "kalshi"), (0.0, 0))


if __name__ == "__main__":
    unittest.main()


class PrecisionLaneTest(__import__("unittest").TestCase):
    def test_precision_rows_grade_flat_1(self):
        import published_board as pb
        rec = {"picks": {
            "a": {"ticker": "KXNHLGAME-26NOV30CARNYR-NYR", "side": "YES", "price": 0.35, "status": "win", "startTs": 1796083200, "lane": "p-dog", "sport": "NHL"},
            "b": {"ticker": "KXSUPERLIGGAME-26NOV30BESGAL-BES", "side": "YES", "price": 0.40, "status": "loss", "startTs": 1796061600, "lane": "p-soccer", "sport": "Soccer", "league": "TUR"},
            "c": {"ticker": "KXNFLGAME-26NOV30CARTB-CAR", "side": "YES", "price": 0.37, "status": "open", "startTs": 1796087700, "lane": "p-dog"},
        }}
        b = pb.build(now=1796090000, sources={"kalshi_record": {}, "kalshi_card": {}, "poly_history": {}, "poly_card": {}, "precision_record": rec})
        a = b["precision"]["all"]
        self.assertEqual((a["w"], a["l"], a["pending"]), (1, 1, 1))
        self.assertAlmostEqual(a["pnl"], round(1 / 0.35 - 1 - 1, 2), places=2)
        labels = [r["label"] for r in b["precision"]["byTab"]]
        self.assertIn("Whale underdogs <40¢", labels)
        self.assertIn("Soccer", labels)
        self.assertEqual(len(b["roiBoard"]), 3)
