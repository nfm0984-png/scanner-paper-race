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
- Buys at the live public Kalshi ask (fee included) or Polymarket price, and settles from public market results.
- Stakes: $5 Double-grade, $3 with 2+ cappers or a 3x-usual bet, else $2. Max 10% of balance per ticket,
  no limit on open trades (picks are skipped as "no cash" if cash runs out). No martingale.
- One 2-pick combo per side per hour from two different games, Double-grade/top-ranked first.
- Learning log grades every single and combo leg by capper, sport, price band, and Double vs non-Double.
  Weights move only after 10+ results and stay within 0.70x–1.30x; they tilt combo leg selection.

## Files
- `data/state.json`, `data/learning_log.json`, `docs/data.json`: **encrypted** with the scanner passcode
  (they contain capper names). The dashboard unlocks with the same passcode as the Kalshi Scanner.
- `data/daily_review.json`: plain, compact daily summary with no capper names.

No real orders. No account credentials.
