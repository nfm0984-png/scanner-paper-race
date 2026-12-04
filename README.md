# Scanner Paper Race

**Paper money only.** A $100 vs $100 vs $100 race that copies picks from two scanners, plus one experimental lane:

- **Kalshi side:** historical paper lane from the retired Kalshi Scanner (no live site; existing positions still grade).
- **Polymarket side:** every new pre-game pick on the Polymarket Scanner.
- **Optimal (test lane):** Golden/Ranked Polymarket picks that have a live Kalshi price, plus native Kalshi $1,000+ picks. Futures and flipped-whale books (when detectable) are dropped; soccer is soft-boosted and NBA soft-penalized; regine and falcon999 are demoted in this lane only. Funds its Best 3 two-leg, two-game 35–90¢ combos at $2–$5. Does not change the two scanner lanes.

Dashboard: https://nfm0984-png.github.io/scanner-paper-race/

**Scoreboard lanes (flat $1):** Kalshi Scanner, Polymarket Scanner and the Precision Scanner (https://nfm0984-png.github.io/precision-scanner/, ledger `data/precision_record.json` in nfm0984-png/precision-scanner), plus a "which scanner is most precise" ROI-per-pick board. The Precision lane is scoreboard-only (no $100 paper bankroll yet).

**All records** (top of the page, refreshed each tick): the live Kalshi Scanner (precision-scanner), the Polymarket Scanner scorecard and ledger, the retired Kalshi Scanner ledger, the $100 paper-race lanes, BTC bot paper V1 and V2 plus the real-money Live record (summary only; TEST fills excluded), and a Learning Bot Pick Trading row (shows "starting" until that site publishes a record).

## How it runs
- GitHub Actions every 30 minutes (`.github/workflows/race.yml`), with backup crons.
- Reads each scanner's encrypted `data.json` in memory with the `KALSHI_SCANNER_PASSCODE` Actions secret,
  and uses that scanner's own `scanner/best_double.py` to grade Double-grade picks the same way the site does.
  Without the secret it falls back to each scanner's plain `public_slate.json` (no capper names or grades).
- **Combo-only since Race 1** (Race 0's singles are archived and still settle separately). Each run builds only the
  best 2-leg combos from two different games: Double-grade + Double-grade first, then one Double-grade leg, then
  top-ranked legs (2+ cappers or a 3x-usual bet), then the biggest combined edge; at most 6 new per run, at most 2 of
  the same combo type, legs 35-90c, each leg in at most 2 combos, no repeated pairs.
- Combo types: Double + Double, same capper's best two, capper consensus, sport specialists, line moving our way,
  favorite + value underdog, top-ranked pairs. Best pair of each type first, then the best of the rest (max 6 new per
  run, max 2 per type). W-L/ROI tracked per type; after 10+ settled combos of a type its stake and priority shift
  0.70x-1.30x toward winners.
- Funded soonest start first, priced leg x leg at live Kalshi asks. **Combos ride to settlement** (since Race 2).
  The only early sale is lock profit: one leg won, combo worth >= 1.5x cost, and the in-progress last leg fell 8c+
  from its high to <= 60c; it sells at the live bid (fee included). Stop-loss and trailing sells are off.
  Checked every 30 minutes; each lock logs its reason, P&L, and what holding would have done.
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
