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

    def test_stake_rules(self):
        self.assertEqual(race.stake_for({"double": True}, 100), 5.0)
        self.assertEqual(race.stake_for({"double": False, "capperCount": 2}, 100), 3.0)
        self.assertEqual(race.stake_for({"double": False, "capperCount": 1}, 100), 2.0)
        self.assertEqual(race.stake_for({"double": True}, 30), 3.0)  # 10% cap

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

    def test_encrypt_roundtrip(self):
        import hashlib, secrets
        salt = secrets.token_bytes(16)
        pw = b"test-only"
        gate = {"salt": salt.hex(), "hash": race._auth_hash(salt, pw), "iters": 1000}
        obj = {"a": 1}
        self.assertEqual(race.decrypt(race.encrypt(obj, gate, pw), gate, pw), obj)


if __name__ == "__main__":
    unittest.main()
