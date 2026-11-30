import os, sys, unittest
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import race


class T(unittest.TestCase):
    def test_settle_values(self):
        m = {"status": "finalized", "result": "no", "settlement_value_dollars": "0.0000"}
        self.assertEqual(race.kalshi_settle_value(m, "Yes"), 0.0)
        self.assertEqual(race.kalshi_settle_value(m, "No"), 1.0)
        self.assertIsNone(race.kalshi_settle_value({"status": "active", "result": ""}, "Yes"))
        self.assertEqual(race.kalshi_settle_value({"status": "finalized", "result": "", "settlement_value_dollars": "0.5"}, "No"), 0.5)

    def _br(self, eq, brake=False):
        return {"equity": eq, "mult": race.BRAKE_MULT if brake else 1.0}

    def test_stake_rules(self):
        self.assertEqual(race.size_stake(race.PCT_DOUBLE, 0.6, 0, self._br(100))[0], 5.0)
        self.assertEqual(race.size_stake(race.PCT_STRONG, 0.6, 0, self._br(100))[0], 3.0)
        self.assertEqual(race.size_stake(race.PCT_BASE, 0.6, 0, self._br(100))[0], 2.0)
        self.assertEqual(race.size_stake(race.PCT_BASE, 0.6, 0, self._br(200))[0], 4.0)  # scales with balance
        self.assertEqual(race.size_stake(race.PCT_DOUBLE, 0.6, 0, self._br(100, True))[0], 2.5)  # brake
        big = race.size_stake(race.PCT_DOUBLE, 0.5, 0.06, self._br(100))[0]
        self.assertLessEqual(big, 7.5)  # Kelly tilt capped at 1.5x tier
        self.assertLessEqual(race.size_stake(0.5, 0.5, 0.06, self._br(100))[0], 10.0)  # 10% cap

    def test_brake_hysteresis(self):
        st = race.new_state()
        st["sides"]["kalshi"]["cash"] = 74.0
        self.assertTrue(race.bankroll(st, "kalshi")["brake"])
        st["sides"]["kalshi"]["cash"] = 80.0
        self.assertTrue(race.bankroll(st, "kalshi")["brake"])
        st["sides"]["kalshi"]["cash"] = 86.0
        self.assertFalse(race.bankroll(st, "kalshi")["brake"])

    def test_learning_needs_sample(self):
        rows = [{"side": "kalshi", "kind": "single", "sport": "NFL", "band": "55–69¢", "double": True,
                 "cappers": ["a"], "won": True, "unitRoi": 0.6} for _ in range(race.LEARN_MIN_N - 1)]
        w, _ = race.learn_weights(rows, "kalshi")
        self.assertEqual(w, {})
        rows.append(dict(rows[0]))
        w, _ = race.learn_weights(rows, "kalshi")
        self.assertIn("sport:NFL", w)
        self.assertTrue(1.0 < w["sport:NFL"] <= race.LEARN_MAX_W)

    def test_combo_settles_on_first_loss(self):
        st = race.new_state()
        st["trades"].append({"id": "c", "side": "poly", "kind": "combo", "status": "open", "cost": 3, "contracts": 10,
                             "entry": 0.3, "band": "<40¢", "double": False, "cappers": [], "label": "x",
                             "legs": [{"ticker": "A", "yesNo": "Yes", "entry": 0.5}, {"ticker": "B", "yesNo": "Yes", "entry": 0.6}]})
        log = []
        mk = {"A": {"status": "finalized", "result": "no", "settlement_value_dollars": "0"}, "B": {"status": "active"}}
        race.settle(st, log, mk, {}, 1)
        self.assertEqual(st["trades"][0]["result"], "loss")
        self.assertEqual(st["trades"][0]["pnl"], -3)

    def _combo(self, cost=3.0, contracts=12.0):
        return {"id": "c1", "side": "poly", "kind": "combo", "status": "open", "cost": cost, "contracts": contracts,
                "entry": 0.25, "band": "<40¢", "double": True, "cappers": [], "label": "a + b",
                "legs": [{"ticker": "A", "yesNo": "Yes", "entry": 0.5, "startTs": 0}, {"ticker": "B", "yesNo": "Yes", "entry": 0.5, "startTs": 0}]}

    def test_no_stop_or_trail_sells(self):
        # Race 2: combos ride out even when a live leg collapses (incl. a 0c bid) or falls from a high
        for bid in ("0.15", "0", "0.00"):
            st = race.new_state(); st["trades"].append(self._combo()); log = []
            mk = {"A": {"status": "active", "yes_bid_dollars": bid}, "B": {"status": "active", "yes_bid_dollars": "0.50"}}
            self.assertEqual(race.cash_outs(st, log, mk, {}, 10), [])
        st = race.new_state(); c = self._combo(); c["peakValue"] = 9.0; st["trades"].append(c); log = []
        mk = {"A": {"status": "active", "yes_bid_dollars": "0.40"}, "B": {"status": "active", "yes_bid_dollars": "0.50"}}
        self.assertEqual(race.cash_outs(st, log, mk, {}, 10), [])
        self.assertFalse(race.CO_STOP_ON or race.CO_TRAIL_ON)
        self.assertTrue(race.CO_LOCK_ON)

    def test_cashout_holds_normally(self):
        st = race.new_state(); st["trades"].append(self._combo()); log = []
        mk = {"A": {"status": "active", "yes_bid_dollars": "0.45"}, "B": {"status": "active", "yes_bid_dollars": "0.50"}}
        self.assertEqual(race.cash_outs(st, log, mk, {}, 10), [])

    def test_cashout_lock(self):
        st = race.new_state(); c = self._combo(); c["legs"][1]["peakPx"] = 0.70; st["trades"].append(c); log = []
        mk = {"A": {"status": "finalized", "result": "yes", "settlement_value_dollars": "1"}, "B": {"status": "active", "yes_bid_dollars": "0.55"}}
        out = race.cash_outs(st, log, mk, {}, 10)
        self.assertEqual(len(out), 1)
        self.assertTrue(out[0]["cashoutReason"].startswith("lock"))
        self.assertGreater(out[0]["pnl"], 0)

    def test_combo_categories(self):
        a = {"double": False, "top": True, "cappers": ["x"], "capperCount": 2, "livePx": 0.80, "dp": 0.01, "capRoi": 20, "capN": 30}
        b = {"double": False, "top": True, "cappers": ["x", "y"], "capperCount": 2, "livePx": 0.45, "dp": 0.02, "capRoi": 15, "capN": 25}
        cats = race.combo_categories(a, b)
        for c in ("same-capper", "consensus", "sport-specialist", "fav-dog"):
            self.assertIn(c, cats)

    def test_encrypt_roundtrip(self):
        import hashlib, secrets
        salt = secrets.token_bytes(16)
        pw = b"test-only"
        gate = {"salt": salt.hex(), "hash": race._auth_hash(salt, pw), "iters": 1000}
        obj = {"a": 1}
        self.assertEqual(race.decrypt(race.encrypt(obj, gate, pw), gate, pw), obj)


    def test_lock_profit_signal_matches_cashout(self):
        st = race.new_state(); c = self._combo(); c["legs"][1]["peakPx"] = 0.70; st["trades"].append(c); log = []
        mk = {"A": {"status": "finalized", "result": "yes", "settlement_value_dollars": "1"}, "B": {"status": "active", "yes_bid_dollars": "0.55"}}
        # Mirror cash_outs mark pass
        marks = []
        for leg in c["legs"]:
            v, src = race.leg_mark(leg, mk, {})
            if v is not None and src != "settled":
                leg["peakPx"] = round(max(float(leg.get("peakPx") or leg["entry"]), v), 4)
                leg["lastPx"] = v
            marks.append((v, src))
        sig = race.lock_profit_signal(c, marks)
        self.assertEqual(sig["signal"], "Sell now")
        out = race.cash_outs(st, log, mk, {}, 10)
        self.assertEqual(len(out), 1)
        self.assertTrue(out[0]["cashoutReason"].startswith("lock"))
        m = race.helper_metric(st)
        self.assertEqual(m["sold"], 1)

    def test_helper_metric_empty(self):
        m = race.helper_metric(race.new_state())
        self.assertEqual(m["sold"], 0)
        self.assertEqual(m["soldPnl"], 0)


class TestOptimalLane(unittest.TestCase):
    def _cand(self, **kw):
        now = kw.pop("now", 1_700_000_000)
        row = {
            "ticker": "KXNBAGAME-X", "yesNo": "Yes", "label": "Lakers", "game": "LAL vs BOS",
            "gameId": "LAL-BOS", "league": "NBA", "sport": "NBA", "bt": "Moneyline",
            "startTs": now + 3600, "live": False, "price": 0.55, "entry": 0.50,
            "double": True, "why": None, "score": [1, 0, 2, 0, 0, 0],
            "cappers": ["ace"], "capperCount": 1, "usd": 2000, "high": False,
            "capRoi": 10, "capN": 40, "source": "kalshi", "id": "KXNBAGAME-X|Yes",
        }
        row.update(kw)
        if "id" not in kw and row.get("ticker") and row.get("yesNo"):
            row["id"] = "%s|%s" % (row["ticker"], row["yesNo"])
        return row

    def test_ensure_lanes_adds_optimal_without_resetting(self):
        st = race.new_state()
        st["sides"]["kalshi"]["cash"] = 87.5
        st["sides"].pop("optimal", None)
        race.ensure_lanes(st)
        self.assertEqual(st["sides"]["kalshi"]["cash"], 87.5)
        self.assertEqual(st["sides"]["optimal"]["cash"], 100.0)
        self.assertIn("optimal", st["seen"])

    def test_drops_futures_flips_demoted_and_sub1000(self):
        now = 1_700_000_000
        good_k = self._cand(now=now, ticker="KXEPLGAME-A", sport="Soccer", game="ARS vs CHE", gameId="ARS-CHE", usd=2500, id="KXEPLGAME-A|Yes")
        fut = self._cand(now=now, ticker="KXNEXTTEAMNFL-26X", bt="Other", startTs=now + 40 * 86400, id="FUT|Yes")
        cheap = self._cand(now=now, ticker="KXNBAGAME-Y", usd=400, game="NYK vs MIA", gameId="NYK-MIA", id="CHEAP|Yes")
        dem = self._cand(now=now, ticker="KXNFLGAME-Z", sport="NFL", cappers=["falcon999"], game="KC vs BUF", gameId="KC-BUF", id="DEM|Yes")
        flip = self._cand(now=now, ticker="KXNHLGAME-W", sport="NHL", flipped=True, game="BOS vs TOR", gameId="BOS-TOR", source="poly-ranked", id="FLIP|Yes")
        poly_only = self._cand(now=now, ticker="", source="poly-ranked", cid="0xabc", id="poly:0xabc:Yes")
        gold = self._cand(now=now, ticker="KXUCLGAME-M", sport="Soccer", game="MCI vs RMA", gameId="MCI-RMA",
                          source="poly-golden", golden=True, usd=800, id="KXUCLGAME-M|Yes")
        out = race.optimal_candidates([good_k, fut, cheap], [flip, poly_only, dem], [gold], now)
        ids = {c["id"] for c in out}
        self.assertIn(good_k["id"], ids)
        self.assertIn(gold["id"], ids)
        self.assertNotIn(fut["id"], ids)
        self.assertNotIn(cheap["id"], ids)
        self.assertNotIn(dem["id"], ids)
        self.assertNotIn(flip["id"], ids)
        self.assertNotIn(poly_only["id"], ids)

    def test_soccer_boost_ranks_above_nba(self):
        now = 1_700_000_000
        nba = self._cand(now=now, sport="NBA", capRoi=12, capN=40, double=True)
        soccer = self._cand(now=now, ticker="KXEPLGAME-A", sport="Soccer", capRoi=12, capN=40, double=True, game="ARS vs CHE", gameId="ARS")
        self.assertGreater(race.optimal_rank_key(soccer), race.optimal_rank_key(nba))
        self.assertGreater(race.optimal_sport_tilt(soccer), 0)
        self.assertLess(race.optimal_sport_tilt(nba), 0)

    def test_optimal_stake_clamp_and_best3(self):
        self.assertEqual(race.LANES["optimal"]["maxNewCombos"], 3)
        self.assertEqual(race.LANES["optimal"]["stakeMin"], 2.0)
        self.assertEqual(race.LANES["optimal"]["stakeMax"], 5.0)
        # Existing sides are unchanged and are not the test lane.
        self.assertFalse(race.SIDES.get("kalshi", {}).get("testLane"))
        self.assertNotIn("optimal", race.SIDES)
        self.assertFalse(race.LANES["kalshi"].get("stakeMin"))

    def test_live_exemptions_untouched_on_scanner_lanes(self):
        # Demotion helper is only applied inside optimal_candidates, not SIDES membership.
        c = self._cand(cappers=["falcon999"])
        self.assertTrue(race.pick_has_demoted(c))
        self.assertEqual(list(race.SIDES), ["kalshi", "poly"])


if __name__ == "__main__":
    unittest.main()
