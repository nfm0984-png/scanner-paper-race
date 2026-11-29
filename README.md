# Scanner Paper Race

**Paper money only.** A head-to-head $100 vs $100 race that copies picks from two scanners:

- **Kalshi side:** every new pre-game pick on the [Kalshi Scanner](https://nfm0984-png.github.io/kalshi-scanner/).
- **Polymarket side:** every new pre-game pick on the Polymarket Scanner.

Dashboard: https://nfm0984-png.github.io/scanner-paper-race/

## How it runs
- GitHub Actions every 30 minutes (`.github/workflows/race.yml`), with backup crons.
- Reads each scanner's encrypted `data.json` in memory with the `KALSHI_SCANNER_PASSCODE` Actions secret,
  and uses that scanner's own `scanner/best_double.py` to grade Double-grade picks the same way the site does.
  Without the secret it falls back to each scanner's plain `public_slate.json` (no capper names or grades).
- **Combo-only since Race 1** (Race 0's singles are archived and still settle separately). Each run builds only the
  best 2-leg combos from two different games: Double-grade + Double-grade first, then one Double-grade leg, then
  top-ranked legs (2+ cappers or a 3x-usual bet), then the biggest combined edge; at most 5 new per run, at most 2 of
  the same type (market kinds + sports), legs 35-90c, each leg in at most 2 combos, no repeated pairs.
- Funded soonest start first, priced leg x leg at live Kalshi asks, and **held to settlement** (no early exit).
- Bankroll: 3% of balance on Double-Double combos, 2% otherwise, quarter-Kelly tilt up to 1.5x when the data shows an
  edge, max 10% per ticket, 15% cash reserve for Double-Double combos, stakes halved after a 25% drawdown from peak
  until back within 15%. No martingale.
- Every bet is in the learning log; settled combo legs are graded by capper, sport, price band and Double vs non-Double.
  Weights move only after 10+ results and stay within 0.70x-1.30x. Pre-reset rows are kept and marked `preReset`.

## Files
- `data/state.json`, `data/learning_log.json`, `docs/data.json`: **encrypted** with the scanner passcode
  (they contain capper names). The dashboard unlocks with the same passcode as the Kalshi Scanner.
- `data/daily_review.json`: plain, compact daily summary with no capper names.

No real orders. No account credentials.
