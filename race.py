#!/usr/bin/env python3
"""Scanner Paper Race: Kalshi Scanner vs Polymarket Scanner, plus an Optimal test lane.

PAPER MONEY ONLY. This never places a real order and never uses any account
credentials. It reads each scanner's published picks, "buys" them at the live
public Kalshi (or Polymarket) price, and settles from public market results.
The Optimal lane is a clearly labeled paper-only experiment (Best 3 two-leg
combos). It does not change how the Kalshi or Polymarket lanes pick or size.

Security:
  * The scanners' data.json files are encrypted. With KALSHI_SCANNER_PASSCODE
    set as an Actions secret, picks are decrypted in memory only. The race's
    own state, learning log and dashboard data are then written ENCRYPTED with
    the same passcode (same salt as the Kalshi scanner's gate), so capper names
    never land in this public repo in plain text.
  * Without the secret, the bot runs in "public mode" off each scanner's
    plain public_slate.json (no capper names, no Double grade).
  * The passcode is never printed.
"""
from __future__ import annotations

import base64, hashlib, importlib.util, json, math, os, secrets, sys, time, urllib.parse, urllib.request
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

ROOT = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(ROOT, "data")
DOCS = os.path.join(ROOT, "docs")
STATE_PATH = os.path.join(DATA, "state.json")
LOG_PATH = os.path.join(DATA, "learning_log.json")
REVIEW_PATH = os.path.join(DATA, "daily_review.json")
DASH_PATH = os.path.join(DOCS, "data.json")
GATE_PATH = os.path.join(DOCS, "gate.json")
PT = ZoneInfo("America/Los_Angeles")

START_BAL = 100.0
# ---- bankroll management (all as a fraction of the side's current equity) ----
PCT_DOUBLE = 0.05         # $5 at a $100 balance
PCT_STRONG = 0.03         # $3: 2+ cappers or a 3x-usual-size bet
PCT_BASE = 0.02           # $2: everything else
PCT_COMBO_DOUBLE = 0.03   # 2-pick combo, both legs Double-grade
PCT_COMBO = 0.02          # other 2-pick combos
KELLY_FRACTION = 0.25     # quarter-Kelly tilt when the data shows an edge
KELLY_MAX_MULT = 1.5      # a tier can grow at most 1.5x from the edge model
MAX_PCT = 0.10            # never more than 10% of the side's balance on one ticket
MIN_STAKE = 1.00
RESERVE_PCT = 0.15        # cash kept back for Double-grade picks
BRAKE_DD = 0.25           # drawdown brake: on when equity is 25% below its peak...
BRAKE_OFF_DD = 0.15       # ...and off again once back within 15% of the peak
BRAKE_MULT = 0.5          # stakes are halved while the brake is on
START_WINDOW_S = 3600     # "same start window" for funding order
MIN_PX, MAX_PX = 0.03, 0.97
COMBO_LEG_MIN, COMBO_LEG_MAX = 0.35, 0.90
COMBO_LEG_MAX_USES = 2    # one leg can sit in at most 2 combos
COMBO_TOP_FRAC = 0.30     # "top-ranked" = top 30% of the scanner's pre-game picks
SINGLES_ENABLED = False   # combo-only since Race 1 (open singles from Race 0 just settle)
MAX_NEW_COMBOS_PER_RUN = 6  # only the best few pairs each run (6 so several combo types fit)
MAX_SAME_TYPE_PER_RUN = 2   # at most 2 combos of one type per run
STALE_LINE = 0.06           # same 6c stale-line gate as the scanners
# ---- cash-out (default is ride to settlement; runs are every 30 min) ----
CO_STOP_ON = False          # off since Race 2 (Noel, Nov 29): no stop-loss sells, combos ride out
CO_TRAIL_ON = False         # off since Race 2 (Noel, Nov 29): no trailing sells; only LOCK can sell early
CO_LOCK_ON = True
CO_STOP_FRAC = 0.35         # (used only if CO_STOP_ON) a leg is live and the combo is worth <= 35% of cost
CO_TRAIL_PEAK = 1.30        # (used only if CO_TRAIL_ON) once the combo has been worth >= 1.3x cost...
CO_TRAIL_KEEP = 0.55        # ...sell if it falls to <= 55% of that high while a leg is live
CO_LOCK_VALUE = 1.50        # one leg won, combo worth >= 1.5x cost...
CO_LOCK_DROP = 0.08         # ...and the live leg has fallen >= 8c from its high...
CO_LOCK_MAXPX = 0.60        # ...to <= 60c (real risk of losing) -> lock the profit
CURRENT_RACE = 2          # bump to archive the current book and restart both sides at $100
MIN_TICK_GAP_S = 20 * 60  # backup crons skip if a tick ran recently
MAX_SETTLE_DAYS = 7       # skip markets that won't settle within a week
LEARN_MIN_N = 10          # minimum graded sample before a feature's weight moves
LEARN_SHRINK = 20.0       # extra damping: weight moves fully only with lots of data
LEARN_MIN_W, LEARN_MAX_W = 0.70, 1.30
KALSHI_API = "https://api.elections.kalshi.com/trade-api/v2"
GAMMA_API = "https://gamma-api.polymarket.com"

SIDES = {
    "kalshi": {"name": "Kalshi Scanner", "short": "Kalshi", "repo": "nfm0984-png/kalshi-scanner", "vendor": "kalshi"},
    "poly": {"name": "Polymarket Scanner", "short": "Polymarket", "repo": "nfm0984-png/whale-scanner-kexg2auz", "vendor": "whale"},
}
# Optimal is a third paper lane only. The two scanner sides above are unchanged.
LANES = {
    "kalshi": dict(SIDES["kalshi"]),
    "poly": dict(SIDES["poly"]),
    "optimal": {
        "name": "Optimal (test lane)", "short": "Optimal", "testLane": True,
        "maxNewCombos": 3, "maxSameType": 3, "stakeMin": 2.0, "stakeMax": 5.0,
    },
}
DEMOTE_CAPPERS = {"regine", "falcon999"}  # test lane only; live scanner exemptions are untouched

UA = {"User-Agent": "scanner-paper-race/1.0 (paper trading only)"}


# --------------------------------------------------------------------------- utils
def now_ts() -> int:
    return int(time.time())


def pt_str(ts) -> str:
    if not ts:
        return ""
    return datetime.fromtimestamp(int(ts), PT).strftime("%a %b %-d · %-I:%M %p PT")


def http_json(url, timeout=25, tries=3):
    last = None
    for i in range(tries):
        try:
            req = urllib.request.Request(url, headers=UA)
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return json.loads(r.read().decode("utf-8"))
        except Exception as e:  # noqa: BLE001
            last = e
            time.sleep(1.5 * (i + 1))
    raise RuntimeError("fetch failed %s: %s" % (url.split("?")[0], last))


def http_text(url, timeout=25):
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read().decode("utf-8")


def raw_url(repo, path):
    return "https://raw.githubusercontent.com/%s/main/%s?t=%d" % (repo, path, now_ts())


def fnum(x, default=None):
    try:
        if x is None or x == "":
            return default
        return float(x)
    except (TypeError, ValueError):
        return default


def band_of(px) -> str:
    p = fnum(px, 0) or 0
    if p < 0.40:
        return "<40¢"
    if p < 0.55:
        return "40–54¢"
    if p < 0.70:
        return "55–69¢"
    if p < 0.80:
        return "70–79¢"
    if p < 0.90:
        return "80–89¢"
    return "90¢+"


from fresh_start import FRESH_START_TS  # noqa: E402  (Scoreboard counting cutoff only)


# --------------------------------------------------------------------------- crypto
def passcode():
    v = os.environ.get("KALSHI_SCANNER_PASSCODE") or ""
    return v.encode("utf-8") if v else None


def _auth_hash(salt, pw):
    return hashlib.sha256(salt + b"\0" + pw).hexdigest()


def _key(gate, pw):
    salt = bytes.fromhex(gate["salt"])
    if not secrets.compare_digest(_auth_hash(salt, pw), gate.get("hash") or ""):
        raise SystemExit("passcode does not match gate (value not shown)")
    return hashlib.pbkdf2_hmac("sha256", pw, salt, int(gate.get("iters") or 100000), dklen=32)


def is_enc(obj):
    return isinstance(obj, dict) and obj.get("enc") == 1 and obj.get("ct")


def decrypt(obj, gate, pw):
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    key = _key(gate, pw)
    plain = AESGCM(key).decrypt(base64.b64decode(obj["iv"]), base64.b64decode(obj["ct"]) + base64.b64decode(obj["tag"]), None)
    return json.loads(plain.decode("utf-8"))


def encrypt(obj, gate, pw):
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    key = _key(gate, pw)
    iv = secrets.token_bytes(12)
    packed = AESGCM(key).encrypt(iv, json.dumps(obj, separators=(",", ":")).encode("utf-8"), None)
    return {"enc": 1, "v": 1, "iv": base64.b64encode(iv).decode(), "ct": base64.b64encode(packed[:-16]).decode(),
            "tag": base64.b64encode(packed[-16:]).decode()}


def load_json(path, default):
    if not os.path.exists(path):
        return default
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def write_json(path, obj, compact=False):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        if compact:
            json.dump(obj, f, separators=(",", ":"))
        else:
            json.dump(obj, f, indent=1)
        f.write("\n")
    os.replace(tmp, path)


def load_private(path, default, gate, pw):
    obj = load_json(path, None)
    if obj is None:
        return default
    if is_enc(obj):
        if not pw:
            raise SystemExit("%s is encrypted but KALSHI_SCANNER_PASSCODE is not set" % os.path.basename(path))
        return decrypt(obj, gate, pw)
    return obj


def save_private(path, obj, gate, pw):
    write_json(path, encrypt(obj, gate, pw) if pw else obj, compact=bool(pw))


# --------------------------------------------------------------------------- scanner logic
def load_vendor(side_key):
    """best_double (+ lib_cappers) from the scanner repo, so the Double grade matches the site.
    Falls back to the vendored copy in this repo if GitHub is unreachable."""
    cfg = SIDES[side_key]
    vdir = os.path.join(ROOT, "vendor", cfg["vendor"])
    mods = {}
    for name in ("best_double", "lib_cappers"):
        local = os.path.join(vdir, name + ".py")
        src = None
        try:
            src = http_text(raw_url(cfg["repo"], "scanner/%s.py" % name))
        except Exception:
            src = None
        path = local
        if src:
            path = os.path.join("/tmp", "race_%s_%s.py" % (side_key, name))
            with open(path, "w", encoding="utf-8") as f:
                f.write(src)
        if not os.path.exists(path):
            continue
        spec = importlib.util.spec_from_file_location("race_%s_%s" % (side_key, name), path)
        m = importlib.util.module_from_spec(spec)
        try:
            spec.loader.exec_module(m)
            mods[name] = m
        except Exception as e:  # noqa: BLE001
            print("vendor load failed", side_key, name, type(e).__name__)
    return mods


def _top_tag(backers):
    tags = [((b.get("size") or {}).get("tag") if isinstance(b.get("size"), dict) else None) for b in backers]
    return "high" if "high" in tags else None


def _cap_record(backers):
    """Best sport record among the backers (ROI %, sample)."""
    best = (None, 0)
    for b in backers or []:
        sp = b.get("sport") or {}
        n = int(sp.get("n") or 0)
        roi = fnum(sp.get("roi"))
        if n >= 5 and roi is not None and (best[0] is None or roi > best[0]):
            best = (roi, n)
    return best


def kalshi_candidates(payload, bd, lc, now):
    sf = (lambda lg: lc.sport_family(lg)) if lc and hasattr(lc, "sport_family") else (lambda lg: lg or "")
    cmap = {(c.get("nickname") or "").lower(): c for c in (payload.get("cappers") or []) if c.get("nickname")}
    out = []
    for g in payload.get("games") or []:
        league = g.get("league") or ""
        fam = sf(league)
        start = g.get("startTs") or 0
        group = []
        for p in g.get("picks") or []:
            if not p.get("backers"):
                continue
            view = p.get("view") or {}
            backers = [bd._kalshi_gate_backer(b, cmap.get((b.get("name") or "").lower()), league, fam) for b in p.get("backers") or []]
            avgs = [float(b["avg"]) for b in p.get("backers") or [] if isinstance(b.get("avg"), (int, float)) and b["avg"] > 0]
            combo = bool(p.get("isCombo") or p.get("legs"))
            group.append({
                "ticker": (p.get("ticker") or view.get("ticker") or "").upper(),
                "yesNo": view.get("yesNo") or p.get("yesNo") or "",
                "label": p.get("big") or view.get("outcome") or "",
                "game": g.get("game") or "", "gameId": str(g.get("id") or g.get("game") or ""),
                "league": league, "sport": fam or league or "Other", "bt": p.get("bt") or "",
                "startTs": p.get("startTs") or start, "live": bool(g.get("live")),
                "price": view.get("price"), "entry": (sum(avgs) / len(avgs)) if avgs else None,
                "backers": backers, "combo": combo,
            })
        bd._apply_opp_scores(group)
        for r in group:
            if r["combo"]:
                continue  # capper parlays are not re-traded as singles
            why = bd.why_skip(r)
            r["double"] = why is None
            r["why"] = why
            r["score"] = list(bd.score(r))
            r["cappers"] = [b.get("name") for b in r["backers"] if b.get("name")]
            r["usd"] = round(sum(fnum(b.get("cost"), 0) for b in r["backers"]))
            r["high"] = _top_tag(r["backers"]) == "high"
            r["capRoi"], r["capN"] = _cap_record(r["backers"])
            r["id"] = "%s|%s" % (r["ticker"], r["yesNo"])
            r["source"] = "kalshi"
            r.pop("backers", None)
            out.append(r)
    return out


def whale_candidates(payload, bd, now):
    ch = payload.get("capperHistory") or {}
    cmap = {(c.get("wallet") or "").lower(): c for c in (ch.get("cappers") or []) if c.get("wallet")}
    fam_map = ch.get("sportFamilyMap") or {}
    recs = ch.get("capperSportRecords") or {}
    out = []
    for g in payload.get("comingUp") or []:
        if not isinstance(g, dict):
            continue
        league = g.get("league") or ""
        fam = fam_map.get(league) or fam_map.get(str(league).upper()) or fam_map.get(str(league).lower())
        start = g.get("startTs") or 0
        for m in g.get("markets") or []:
            group = []
            for s in m.get("sides") or []:
                px = s.get("kPrice") if s.get("kPrice") is not None else s.get("px")
                backers = []
                for b in s.get("backers") or []:
                    w = (b.get("wallet") or "").lower()
                    rec = cmap.get(w) or {}
                    win = rec.get("win") or {}
                    bb = dict(b)
                    bb["name"] = b.get("name") or (w[:6] + "…" + w[-4:] if w else "capper")
                    bb["monthPnl"] = (win.get("month") or {}).get("pnl")
                    bb["yearPnl"] = (win.get("year") or {}).get("pnl")
                    bb["sport"] = bd._sport_lookup(recs.get(w) or rec.get("sports") or {}, league, fam)
                    backers.append(bb)
                act = (s.get("action") or "").upper()
                yn = "Yes" if "YES" in act else ("No" if "NO" in act else "")
                cid = m.get("cid") or (str(s.get("id") or "").split(":")[0])
                group.append({
                    "ticker": (s.get("ticker") or "").upper(), "yesNo": yn,
                    "cid": cid or "", "polySide": s.get("side") or "",
                    "label": s.get("label") or s.get("side") or "",
                    "game": g.get("game") or "", "gameId": str(g.get("id") or g.get("game") or ""),
                    "league": league, "sport": fam or league or "Other", "bt": m.get("kind") or "",
                    "startTs": start, "live": bool(start and start <= now),
                    "price": px, "entry": s.get("avgEntry"), "backers": backers,
                    "golden": bool(s.get("golden") or any(b.get("golden") for b in backers)),
                    "flipped": _is_flipped_backers(backers),
                    "source": "poly-ranked",
                })
            bd._apply_opp_scores(group)
            for r in group:
                if not r["backers"]:
                    continue
                why = bd.why_skip(r)
                r["double"] = why is None
                r["why"] = why
                r["score"] = list(bd.score(r))
                r["cappers"] = [b.get("name") for b in r["backers"] if b.get("name")]
                r["usd"] = round(sum(fnum(b.get("cost") or b.get("usd"), 0) for b in r["backers"]))
                r["high"] = _top_tag(r["backers"]) == "high"
                r["capRoi"], r["capN"] = _cap_record(r["backers"])
                r["id"] = ("%s|%s" % (r["ticker"], r["yesNo"])) if r["ticker"] and r["yesNo"] else ("poly:%s:%s" % (r["cid"], r["polySide"]))
                r.pop("backers", None)
                out.append(r)
    return out


def public_candidates(slate):
    out = []
    for p in (slate or {}).get("picks") or []:
        tk = (p.get("ticker") or "").upper()
        if not tk or not p.get("yesNo"):
            continue
        n = int(p.get("n") or 1)
        out.append({
            "ticker": tk, "yesNo": p.get("yesNo"), "label": p.get("side") or "", "game": p.get("game") or "",
            "gameId": p.get("game") or tk.rsplit("-", 1)[0], "league": "", "sport": sport_from_ticker(tk),
            "bt": p.get("bt") or "", "startTs": p.get("startTs") or 0, "live": False,
            "price": None, "entry": None, "double": None, "why": "public mode (no grade)",
            "score": [0, 0, n, 0, 0, 0], "cappers": [], "capperCount": n, "usd": None, "high": False,
            "id": "%s|%s" % (tk, p.get("yesNo")),
        })
    return out


SPORT_PREFIX = [("KXNFL", "NFL"), ("KXNCAAF", "CFB"), ("KXNBA", "NBA"), ("KXNCAAMB", "CBB"), ("KXNCAAB", "CBB"),
                ("KXNHL", "NHL"), ("KXMLB", "MLB"), ("KXEPL", "Soccer"), ("KXLALIGA", "Soccer"), ("KXSERIEA", "Soccer"),
                ("KXBUNDESLIGA", "Soccer"), ("KXLIGUE1", "Soccer"), ("KXUCL", "Soccer"), ("KXMLS", "Soccer"),
                ("KXCS2", "Esports"), ("KXLOL", "Esports"), ("KXVALORANT", "Esports"), ("KXDOTA", "Esports"),
                ("KXATP", "Tennis"), ("KXWTA", "Tennis"), ("KXUFC", "UFC"), ("KXPGA", "Golf"), ("KXCOACH", "Other")]


def sport_from_ticker(tk):
    tk = (tk or "").upper()
    for pre, name in SPORT_PREFIX:
        if tk.startswith(pre):
            return name
    return "Other"


def _norm_cap(name):
    return (name or "").strip().lower()


def pick_has_demoted(c):
    names = list(c.get("cappers") or [])
    if c.get("capper"):
        names.append(c.get("capper"))
    return any(_norm_cap(n) in DEMOTE_CAPPERS for n in names)


def is_future_pick(c, now):
    """Next-team / coach / far-out books. Used by the Optimal lane only."""
    tk = " ".join([(c.get("ticker") or ""), (c.get("bt") or ""), (c.get("league") or "")]).upper()
    if "NEXTTEAM" in tk or (c.get("bt") or "") == "Other":
        return True
    st = int(c.get("startTs") or 0)
    if st and st > int(now) + MAX_SETTLE_DAYS * 86400:
        return True
    return False


def _is_flipped_backers(backers):
    """True when a whale has clearly reversed (explicit flag or sells dominating the book)."""
    for b in backers or []:
        if b.get("flipped") or b.get("flipper") or (b.get("orca") or {}).get("flipper"):
            return True
        sell = fnum(b.get("sell24"), 0) or 0
        buy = fnum(b.get("buy24"), 0) or 0
        cost = fnum(b.get("cost") or b.get("usd"), 0) or 0
        if sell > 0 and sell >= max(buy, cost):
            return True
    return False


def is_flipped_pick(c):
    return bool(c.get("flipped")) or _is_flipped_backers(c.get("backerMeta") or [])


def optimal_sport_tilt(c):
    """Soft soccer boost / NBA penalty for the test lane only (not a hard filter)."""
    sp = (c.get("sport") or c.get("league") or "").lower()
    if sp in ("soccer", "epl", "ucl", "mls", "la liga", "laliga", "serie a", "bundesliga", "ligue 1") or "soccer" in sp:
        return 0.01
    if sp == "nba" or sp.startswith("nba"):
        return -0.01
    return 0.0


def optimal_rank_key(c):
    cr, cn = fnum(c.get("capRoi"), 0) or 0, int(c.get("capN") or 0)
    skill = (cr * cn / (cn + 20.0)) if cn else 0.0
    skill += 200.0 * optimal_sport_tilt(c)
    golden = 1 if (c.get("golden") or c.get("double")) else 0
    return (golden, skill, tuple(c.get("score") or []), c.get("usd") or 0)


def proven_golden_candidates(payload, now):
    """Golden-tab picks that already have a Kalshi ticker. Optimal lane only."""
    proven = payload.get("provenPicks") or {}
    if not isinstance(proven, dict):
        return []
    out = []
    for p in proven.get("picks") or []:
        if not isinstance(p, dict):
            continue
        k = p.get("k") if isinstance(p.get("k"), dict) else {}
        tk = (k.get("ticker") or p.get("ticker") or "").upper()
        if not tk:
            continue
        act = (k.get("action") or p.get("action") or "").upper()
        yn = "Yes" if "YES" in act else ("No" if "NO" in act else (p.get("yesNo") or ""))
        if not yn:
            continue
        name = p.get("name") or p.get("capper") or ""
        start = int(p.get("startTs") or 0)
        league = p.get("league") or ""
        verdict = (p.get("verdict") or "").upper()
        out.append({
            "ticker": tk, "yesNo": yn, "cid": p.get("cid") or "",
            "label": p.get("pick") or p.get("label") or p.get("market") or "",
            "game": p.get("game") or p.get("eventTitle") or k.get("eventTitle") or "",
            "gameId": str(p.get("eventSlug") or p.get("slug") or p.get("game") or tk.rsplit("-", 1)[0]),
            "league": league, "sport": sport_from_ticker(tk) or league or "Other",
            "bt": p.get("bt") or "", "startTs": start, "live": bool(start and start <= now),
            "price": k.get("price") if k.get("price") is not None else p.get("now"),
            "entry": p.get("avg") or p.get("avgEntry") or p.get("entry"),
            "double": verdict == "GOOD", "golden": True,
            "why": None if verdict in ("GOOD", "OK") else (p.get("verdict") or "golden"),
            "score": [1, 0, 1, 0, 0, 0], "cappers": [name] if name else [], "capperCount": 1 if name else 0,
            "usd": p.get("cost"), "high": False, "capRoi": p.get("roi"), "capN": p.get("cn") or p.get("n") or 0,
            "source": "poly-golden", "id": "%s|%s" % (tk, yn),
        })
    return out


def optimal_candidates(kalshi_cands, poly_cands, golden_cands, now):
    """Merge native Kalshi $1k+ picks with Kalshi-priced Poly Golden/Ranked picks.

    Test lane only: futures out, flipped whales dropped when detectable, regine and
    falcon999 demoted (excluded as legs). Existing scanner lanes are not filtered here.
    """
    merged = {}

    def take(c, source):
        cc = dict(c)
        cc["source"] = cc.get("source") or source
        src = cc["source"]
        if is_future_pick(cc, now):
            return
        if src.startswith("poly") and not cc.get("ticker"):
            return
        if src == "kalshi":
            usd = fnum(cc.get("usd"))
            if usd is not None and usd < 1000:
                return
        if is_flipped_pick(cc):
            return
        if pick_has_demoted(cc):
            return
        cid = cc.get("id") or ("%s|%s" % (cc.get("ticker"), cc.get("yesNo")))
        cc["id"] = cid
        prev = merged.get(cid)
        if prev is None or optimal_rank_key(cc) > optimal_rank_key(prev):
            merged[cid] = cc

    for c in kalshi_cands or []:
        take(c, "kalshi")
    for c in poly_cands or []:
        take(c, "poly-ranked")
    for c in golden_cands or []:
        take(c, "poly-golden")
    return list(merged.values())


def lane_keys(obj=None):
    if obj and isinstance(obj.get("sides"), dict):
        keys = [k for k in LANES if k in obj["sides"]]
        for k in obj["sides"]:
            if k not in keys:
                keys.append(k)
        return keys
    return list(LANES)


def ensure_lanes(state):
    """Add the Optimal book at $100 without resetting the live Kalshi/Poly race."""
    state.setdefault("sides", {})
    state.setdefault("seen", {})
    for k in LANES:
        state["sides"].setdefault(k, {"cash": START_BAL, "peak": START_BAL, "brake": False})
        state["seen"].setdefault(k, [])
    return state


def lane_cfg(side):
    return LANES.get(side) or SIDES.get(side) or {"name": side, "short": side}


def read_side(side_key, pw, now):
    cfg = SIDES[side_key]
    info = {"mode": "public", "feedUpdated": "", "error": None}
    if pw:
        try:
            gate = http_json(raw_url(cfg["repo"], "gate.json"))
            raw = http_json(raw_url(cfg["repo"], "data.json"), timeout=60)
            payload = decrypt(raw, gate, pw) if is_enc(raw) else raw
            mods = load_vendor(side_key)
            bd = mods.get("best_double")
            if not bd:
                raise RuntimeError("best_double unavailable")
            if side_key == "kalshi":
                cands = kalshi_candidates(payload, bd, mods.get("lib_cappers"), now)
            else:
                cands = whale_candidates(payload, bd, now)
                info["goldenCands"] = proven_golden_candidates(payload, now)
            for c in cands:
                c["capperCount"] = len(c.get("cappers") or [])
                if not c.get("sport") or c["sport"] == "Other":
                    c["sport"] = sport_from_ticker(c.get("ticker")) if c.get("ticker") else (c.get("sport") or "Other")
            info.update({"mode": "full", "feedUpdated": payload.get("updatedAt") or pt_str(payload.get("ts"))})
            return cands, info
        except SystemExit:
            raise
        except Exception as e:  # noqa: BLE001
            info["error"] = "full read failed (%s); used public slate" % type(e).__name__
            print(side_key, info["error"])
    slate = http_json(raw_url(cfg["repo"], "public_slate.json"))
    info["feedUpdated"] = slate.get("updatedAt") or pt_str(slate.get("ts"))
    return public_candidates(slate), info


# --------------------------------------------------------------------------- markets
def kalshi_markets(tickers):
    out = {}
    tickers = sorted({t for t in tickers if t})
    for i in range(0, len(tickers), 20):
        chunk = tickers[i:i + 20]
        try:
            d = http_json("%s/markets?limit=100&tickers=%s" % (KALSHI_API, urllib.parse.quote(",".join(chunk))))
            for m in d.get("markets") or []:
                out[m.get("ticker")] = m
        except Exception as e:  # noqa: BLE001
            print("kalshi batch failed", type(e).__name__)
        missing = [t for t in chunk if t not in out]
        for t in missing:
            try:
                out[t] = (http_json("%s/markets/%s" % (KALSHI_API, urllib.parse.quote(t))) or {}).get("market") or {}
            except Exception:
                pass
    return out


def kalshi_ask(m, yes_no):
    key = "yes_ask_dollars" if (yes_no or "").lower() == "yes" else "no_ask_dollars"
    v = fnum(m.get(key))
    if v is None:
        alt = "yes_ask" if key.startswith("yes") else "no_ask"
        c = fnum(m.get(alt))
        v = c / 100.0 if c is not None else None
    return v


def kalshi_open(m):
    return (m.get("status") or "").lower() in ("active", "open")


def kalshi_settle_value(m, yes_no):
    """Our payout per contract (0..1) if the market is final, else None."""
    st = (m.get("status") or "").lower()
    res = (m.get("result") or "").lower()
    yv = None
    if st in ("finalized", "settled"):
        yv = fnum(m.get("settlement_value_dollars"))
        if yv is None and res in ("yes", "no"):
            yv = 1.0 if res == "yes" else 0.0
    elif res in ("yes", "no"):
        yv = 1.0 if res == "yes" else 0.0
    if yv is None:
        return None
    return yv if (yes_no or "").lower() == "yes" else round(1 - yv, 4)


def kalshi_expiry_ts(m):
    for k in ("expected_expiration_time", "close_time"):
        v = m.get(k)
        if v:
            try:
                return int(datetime.fromisoformat(v.replace("Z", "+00:00")).timestamp())
            except ValueError:
                pass
    return None


def poly_markets(cids):
    out = {}
    for cid in sorted({c for c in cids if c}):
        try:
            d = http_json("%s/markets?condition_ids=%s" % (GAMMA_API, urllib.parse.quote(cid)))
            if d:
                out[cid] = d[0]
        except Exception:
            pass
    return out


def _poly_idx(m, side):
    try:
        outs = [str(x).lower() for x in json.loads(m.get("outcomes") or "[]")]
    except ValueError:
        outs = []
    s = (side or "").lower()
    if s in outs:
        return outs.index(s)
    if s in ("yes", "no") and len(outs) == 2:
        return 0 if s == "yes" else 1
    return None


def poly_price(m, side):
    i = _poly_idx(m, side)
    try:
        px = json.loads(m.get("outcomePrices") or "[]")
        return float(px[i]) if i is not None else None
    except (ValueError, IndexError, TypeError):
        return None


def poly_settle_value(m, side):
    if not m.get("closed"):
        return None
    v = poly_price(m, side)
    if v is None:
        return None
    if v >= 0.99:
        return 1.0
    if v <= 0.01:
        return 0.0
    if (m.get("umaResolutionStatus") or "").lower() == "resolved":
        return v
    return None


# --------------------------------------------------------------------------- book
def new_state():
    return {
        "version": 1, "startedAt": now_ts(), "lastTick": 0,
        "sides": {k: {"cash": START_BAL, "peak": START_BAL, "brake": False} for k in LANES},
        "trades": [], "equity": [], "seen": {k: [] for k in LANES}, "ticks": 0,
    }


def side_open(state, side):
    return [t for t in state["trades"] if t["side"] == side and t["status"] == "open"]


def equity(state, side):
    return round(state["sides"][side]["cash"] + sum(t["cost"] for t in side_open(state, side)), 2)


def rank_key(c):
    return (1 if c.get("double") else 0, tuple(c.get("score") or []), c.get("usd") or 0)


def tier_of(c):
    if c.get("double"):
        return "double"
    if c.get("high") or int(c.get("capperCount") or 0) >= 2:
        return "strong"
    return "base"


TIER_PCT = {"double": PCT_DOUBLE, "strong": PCT_STRONG, "base": PCT_BASE}
GRADE_LEVEL = {"double": 2, "strong": 1, "base": 0}


def bankroll(state, side):
    """Equity, peak, drawdown brake (with hysteresis) and the current unit sizes."""
    sd = state["sides"][side]
    eq = equity(state, side)
    sd["peak"] = round(max(float(sd.get("peak") or START_BAL), eq), 2)
    dd = 1 - eq / sd["peak"] if sd["peak"] else 0
    if not sd.get("brake") and dd >= BRAKE_DD:
        sd["brake"] = True
    elif sd.get("brake") and dd <= BRAKE_OFF_DD:
        sd["brake"] = False
    mult = BRAKE_MULT if sd.get("brake") else 1.0
    return {"equity": eq, "peak": sd["peak"], "drawdownPct": round(dd * 100, 1), "brake": bool(sd.get("brake")),
            "mult": mult, "reserve": round(RESERVE_PCT * eq, 2), "cash": sd["cash"],
            "units": {k: round(min(v * mult, MAX_PCT) * eq, 2) for k, v in
                      (("double", PCT_DOUBLE), ("strong", PCT_STRONG), ("base", PCT_BASE),
                       ("comboDouble", PCT_COMBO_DOUBLE), ("combo", PCT_COMBO))},
            "maxTicket": round(MAX_PCT * eq, 2)}


def scorecard_prior(state, side):
    """Probability edge the scanner's own graded picks have shown (win rate minus price), shrunk hard."""
    rows = list(((state.get("scorecards") or {}).get(side) or {}).values())
    rows = [r for r in rows if r.get("price") and r.get("result") in ("W", "L") and not r.get("combo")]
    if not rows:
        return 0.0, 0
    e = sum((1.0 if r["result"] == "W" else 0.0) - float(r["price"]) for r in rows) / len(rows)
    shrink = len(rows) / (len(rows) + 150.0)  # one bad/good day barely moves it
    return max(-0.03, min(0.03, e * shrink)), len(rows)


def edge_of(c, px, agg, prior):
    """Estimated probability edge (p_est - price) from every data source we have, each heavily damped.
    Returns (dp, parts) where parts explains the estimate."""
    parts = {}
    # 1. what the race itself has learned (needs LEARN_MIN_N graded results per pattern)
    row = dict(c)
    row["band"] = band_of(px)
    rois = []
    for f in feats(row):
        a = agg.get(f)
        if a and a["n"] >= LEARN_MIN_N:
            rois.append(a["meanRoi"] * a["n"] / (a["n"] + LEARN_SHRINK))
    if rois:
        parts["race"] = max(-0.04, min(0.04, px * sum(rois) / len(rois)))
    # 2. capper record in this sport (ROI %, sample-damped)
    cr, cn = c.get("capRoi"), int(c.get("capN") or 0)
    if cr is not None and cn >= 5:
        parts["capper"] = max(-0.02, min(0.03, 0.1 * (cr / 100.0) * px * cn / (cn + 20.0)))
    # 3. bet-size conviction (3x usual or more)
    if c.get("high"):
        parts["size"] = 0.01
    # 4. line movement since the cappers bought (paying up erodes value)
    ent = fnum(c.get("entry"))
    if ent:
        slip = px - ent
        parts["line"] = max(-0.04, min(0.02, -0.3 * slip if slip > 0 else -0.25 * slip))
    # 5. the scanner's own graded scorecard history
    if prior[1]:
        parts["scorecard"] = prior[0]
    dp = max(-0.06, min(0.06, sum(parts.values())))
    return round(dp, 4), {k: round(v, 4) for k, v in parts.items()}


def size_stake(base_pct, px, dp, br):
    """Tier % of equity, tilted by quarter-Kelly when the data shows an edge; halved under the brake."""
    pct = base_pct
    if dp > 0 and px < 1:
        kelly = KELLY_FRACTION * dp / (1 - px)
        pct = min(max(base_pct, kelly), base_pct * KELLY_MAX_MULT)
    elif dp < 0:
        pct = base_pct * 0.5
    pct = min(pct * br["mult"], MAX_PCT)
    return round(pct * br["equity"], 2), round(pct, 4)


def live_price(c, mk, pmk, now, max_days):
    if c.get("ticker"):
        m = mk.get(c["ticker"]) or {}
        if not m or not kalshi_open(m):
            return None, "market closed/unavailable"
        exp = kalshi_expiry_ts(m)
        if exp and exp > now + max_days * 86400:
            return None, "settles more than a week out"
        return kalshi_ask(m, c["yesNo"]), "Kalshi"
    m = pmk.get(c.get("cid")) or {}
    if not m or m.get("closed"):
        return None, "market closed/unavailable"
    return poly_price(m, c.get("polySide")), "Polymarket"


def fund_side(state, side, cands, mk, pmk, agg, weights, prior, now, notes, log_rows):
    """Build every qualifying single and 2-pick combo, then fund them soonest game first,
    higher grade first within the same start window, while cash and the reserve allow."""
    sd = state["sides"][side]
    br = bankroll(state, side)
    cfg = lane_cfg(side)
    max_new = int(cfg.get("maxNewCombos") or MAX_NEW_COMBOS_PER_RUN)
    max_same = int(cfg.get("maxSameType") or MAX_SAME_TYPE_PER_RUN)
    stake_min, stake_max = fnum(cfg.get("stakeMin")), fnum(cfg.get("stakeMax"))
    rank_fn = optimal_rank_key if cfg.get("testLane") else rank_key
    held_ids = {t["pickId"] for t in state["trades"] if t["side"] == side and t["kind"] == "single"}
    open_groups = {(t.get("gameId"), t.get("bt")) for t in side_open(state, side) if t["kind"] == "single"}
    skipped = {}

    def skip(why):
        skipped[why] = skipped.get(why, 0) + 1

    pre = [c for c in cands if not c.get("live") and (c.get("startTs") or 0) > now]
    for c in cands:
        if c not in pre and c["id"] not in held_ids:
            skip("already started")
    ranked = sorted(pre, key=rank_fn, reverse=True)
    top_n = max(1, int(math.ceil(len(ranked) * COMBO_TOP_FRAC)))
    priced = []
    for i, c in enumerate(ranked):
        px, venue = live_price(c, mk, pmk, now, MAX_SETTLE_DAYS)
        if px is None or px < MIN_PX or px > MAX_PX:
            continue
        cc = dict(c)
        cc.update({"livePx": px, "venue": venue, "rankPos": i, "tier": tier_of(c)})
        cc["dp"], cc["edgeParts"] = edge_of(cc, px, agg, prior)
        if cfg.get("testLane"):
            tilt = optimal_sport_tilt(cc)
            if tilt:
                cc["dp"] = round(max(-0.06, min(0.06, cc["dp"] + tilt)), 4)
                cc["edgeParts"] = dict(cc["edgeParts"], sportTilt=tilt)
        priced.append(cc)
    priced_ids = {c["id"] for c in priced}
    for c in pre:
        if c["id"] not in priced_ids and c["id"] not in held_ids:
            skip("no usable price / closed / settles > 1 week")

    items = []
    # singles: one ticket per game + market type (strongest side)
    best = {}
    for c in priced:
        if c["id"] in held_ids:
            continue
        g = (c["gameId"], c["bt"])
        if g in open_groups:
            skip("already holding this game")
            continue
        if g not in best or (rank_key(c), c["dp"]) > (rank_key(best[g]), best[g]["dp"]):
            best[g] = c
    for c in (best.values() if SINGLES_ENABLED else []):
        items.append({"kind": "single", "start": c.get("startTs") or 0, "grade": GRADE_LEVEL[c["tier"]],
                      "dp": c["dp"], "pct": TIER_PCT[c["tier"]], "px": c["livePx"], "double": bool(c.get("double")), "c": c})
    # combos: every 2-game pair that fits at least one combo TYPE, all legs passing the same quality floors
    legs = []
    for c in priced:
        if not (COMBO_LEG_MIN <= c["livePx"] <= COMBO_LEG_MAX) or (c.get("startTs") or 0) > now + 2 * 86400:
            continue
        if c.get("why") in ("stale", "opp_stronger", "fun_size"):
            continue
        own_edge = c["dp"] - c["edgeParts"].get("scorecard", 0)  # pick-specific edge, not the side-wide prior
        if own_edge < 0 or leg_weight(c, weights) < 1.0:
            continue  # needs real edge: no negative estimate, no losing learned pattern
        c["top"] = c["rankPos"] < top_n and (c.get("high") or int(c.get("capperCount") or 0) >= 2)
        legs.append(c)
    uses = {}
    prior_pairs = set()
    for t in state["trades"]:
        if t["side"] == side and t["kind"] == "combo":
            ids = [l["pickId"] for l in t["legs"]]
            prior_pairs.add(tuple(sorted(ids)))
            for i in ids:
                uses[i] = uses.get(i, 0) + 1
    type_w = combo_type_weights(log_rows, side)
    pairs = []
    for i in range(len(legs)):
        for j in range(i + 1, len(legs)):
            a, b = legs[i], legs[j]
            if a["gameId"] == b["gameId"] or (a.get("game") and a.get("game") == b.get("game")):
                continue
            if tuple(sorted([a["id"], b["id"]])) in prior_pairs:
                continue
            cats = combo_categories(a, b)
            if cats:
                pairs.append((a, b, cats))
    cat_items = []
    for a, b, cats in pairs:
        both = bool(a.get("double") and b.get("double"))
        cpx = a["livePx"] * b["livePx"]
        p_est = (a["livePx"] + a["dp"]) * (b["livePx"] + b["dp"])
        dp = round(p_est - cpx, 4)
        own = lambda c: c["dp"] - c["edgeParts"].get("scorecard", 0)
        if (a["livePx"] + own(a)) * (b["livePx"] + own(b)) - cpx < 0:
            continue  # pick-specific combined edge must be >= 0 (the side-wide scorecard prior only affects size)
        cat = cats[0]
        w = type_w.get(cat, {}).get("weight", 1.0)
        cat_items.append({"kind": "combo", "start": min(a.get("startTs") or 0, b.get("startTs") or 0),
                          "grade": 2 if both else (1 if (a.get("double") or b.get("double")) else 0),
                          "dp": dp, "pct": (PCT_COMBO_DOUBLE if both else PCT_COMBO) * w, "px": cpx,
                          "double": both, "legs": (a, b), "cat": cat, "cats": cats, "typeWeight": w,
                          "rank": (w * (1 + (2 if both else (1 if (a.get("double") or b.get("double")) else 0))), dp)})
    # pick the BEST combos with variety: best pair of each type first (types ordered by learned weight),
    # then the best of the rest; each leg in <= 2 combos, at most MAX_SAME_TYPE_PER_RUN of one type
    cat_items.sort(key=lambda it: it["rank"], reverse=True)
    chosen, use_tmp, type_n = [], dict(uses), {}

    def take(it):
        a, b = it["legs"]
        if it in chosen or use_tmp.get(a["id"], 0) >= COMBO_LEG_MAX_USES or use_tmp.get(b["id"], 0) >= COMBO_LEG_MAX_USES:
            return False
        if type_n.get(it["cat"], 0) >= max_same:
            return False
        chosen.append(it)
        type_n[it["cat"]] = type_n.get(it["cat"], 0) + 1
        for lg in (a, b):
            use_tmp[lg["id"]] = use_tmp.get(lg["id"], 0) + 1
        return True

    for cat in sorted(COMBO_CATS, key=lambda c: -type_w.get(c, {}).get("weight", 1.0)):
        for it in cat_items:
            if cat in it["cats"] and it not in chosen:
                prev = it["cat"]
                it["cat"] = cat  # file it under the type it was picked for
                if take(it):
                    break
                it["cat"] = prev
        if len(chosen) >= max_new:
            break
    for it in cat_items:
        if len(chosen) >= max_new:
            break
        take(it)
    items = [it for it in items if it["kind"] == "single"] + chosen
    # funding order: soonest start window, then grade, then estimated edge
    items.sort(key=lambda it: (it["start"] // START_WINDOW_S, -it["grade"], -it["dp"]))
    entered, combos = [], []
    for it in items:
        if it["kind"] == "single":
            c = it["c"]
            if (c["gameId"], c["bt"]) in open_groups:
                continue
        else:
            a, b = it["legs"]
            if uses.get(a["id"], 0) >= COMBO_LEG_MAX_USES or uses.get(b["id"], 0) >= COMBO_LEG_MAX_USES:
                continue
        br = bankroll(state, side)
        stake, pct = size_stake(it["pct"], it["px"], it["dp"], br)
        if stake_min is not None:
            stake = max(stake, stake_min)
        if stake_max is not None:
            stake = min(stake, stake_max)
        stake = round(stake, 2)
        if stake < MIN_STAKE:
            skip("stake under $1")
            continue
        need_reserve = 0.0 if it["double"] else br["reserve"]
        if sd["cash"] - stake < -1e-9:
            skip("no cash")
            continue
        if sd["cash"] - stake < need_reserve - 1e-9:
            skip("reserve kept for Double-grade")
            continue
        sd["cash"] = round(sd["cash"] - stake, 2)
        sizing = {"unitPct": pct, "equity": br["equity"], "brake": br["brake"], "dp": it["dp"]}
        if it["kind"] == "single":
            t = make_single(state, side, it["c"], stake, now, sizing)
            open_groups.add((c["gameId"], c["bt"]))
            entered.append(t)
        else:
            t = make_combo(state, side, it["legs"], stake, now, sizing, weights)
            t["comboCat"], t["comboCats"], t["typeWeight"] = it["cat"], it["cats"], it["typeWeight"]
            for lg in it["legs"]:
                uses[lg["id"]] = uses.get(lg["id"], 0) + 1
            combos.append(t)
        log_rows.append({"ts": now, "race": state.get("race", 0), "side": side, "kind": "bet", "betKind": t["kind"], "tradeId": t["id"],
                         "label": t["label"], "sport": t.get("sport"), "band": t.get("band"), "double": t.get("double"),
                         "cappers": t.get("cappers") or [], "entry": t["entry"], "stake": stake, "sizing": sizing,
                         "edgeParts": t.get("edgeParts"), "comboCat": t.get("comboCat")})
    br = bankroll(state, side)
    notes[side].update({"enteredNow": len(entered), "combosNow": len(combos), "comboLegsEligible": len(legs), "typesNow": sorted({t.get("comboCat") for t in combos}),
                        "comboPairs": len(pairs), "skipped": skipped,
                        "combo": ("%d new combo(s)" % len(combos)) if combos else (
                            "no qualifying 2-game pair this tick" if not pairs else "pairs found but not funded (cash/reserve/leg limit)")})
    return entered, combos


COMBO_CATS = ["double-double", "same-capper", "consensus", "sport-specialist", "line-moving", "fav-dog", "top-ranked"]
COMBO_CAT_LABEL = {"double-double": "Double + Double", "same-capper": "Same capper's best two", "consensus": "Capper consensus",
                   "sport-specialist": "Sport specialists", "line-moving": "Line moving our way", "fav-dog": "Favorite + value dog",
                   "top-ranked": "Top-ranked pair"}


def _specialist(c):
    return c.get("capRoi") is not None and float(c["capRoi"]) >= 15 and int(c.get("capN") or 0) >= 20


def _line_ours(c):
    ent = fnum(c.get("entry"))
    return bool(ent) and 0.01 <= c["livePx"] - ent <= STALE_LINE


def combo_categories(a, b):
    """Every type this pair fits, strongest first. Empty = not a combo we build."""
    cats = []
    if a.get("double") and b.get("double"):
        cats.append("double-double")
    shared = set(a.get("cappers") or []) & set(b.get("cappers") or [])
    if shared and (a.get("top") or a.get("double")) and (b.get("top") or b.get("double")):
        cats.append("same-capper")
    if int(a.get("capperCount") or 0) >= 2 and int(b.get("capperCount") or 0) >= 2:
        cats.append("consensus")
    if _specialist(a) and _specialist(b):
        cats.append("sport-specialist")
    if _line_ours(a) and _line_ours(b) and (a.get("top") or a.get("double") or b.get("top") or b.get("double")):
        cats.append("line-moving")
    hi, lo = (a, b) if a["livePx"] >= b["livePx"] else (b, a)
    if 0.65 <= hi["livePx"] <= 0.90 and 0.35 <= lo["livePx"] <= 0.50 and lo["dp"] > 0 and (hi.get("double") or hi.get("top")):
        cats.append("fav-dog")
    if (a.get("top") or a.get("double")) and (b.get("top") or b.get("double")) and not cats:
        cats.append("top-ranked")
    return cats


def combo_type_weights(log_rows, side):
    """W-L / ROI per combo type from settled combos (incl. cash-outs); weight moves after LEARN_MIN_N."""
    agg = {}
    for r in log_rows:
        if r.get("side") != side or r.get("kind") != "combo" or not r.get("comboCat"):
            continue
        if r.get("result") == "cashout" and str(r.get("reason") or "").startswith(("stop", "trail")):
            continue  # sold under Race 1's stop/trail rules, which are off now: not a fair grade of the combo type
        a = agg.setdefault(r["comboCat"], {"n": 0, "w": 0, "l": 0, "staked": 0.0, "pnl": 0.0, "cashouts": 0})
        a["n"] += 1
        a["w"] += 1 if (r.get("pnl") or 0) > 0 else 0
        a["l"] += 0 if (r.get("pnl") or 0) > 0 else 1
        a["cashouts"] += 1 if r.get("result") == "cashout" else 0
        a["staked"] += r.get("stake") or 0
        a["pnl"] += r.get("pnl") or 0
    for cat, a in agg.items():
        roi = a["pnl"] / a["staked"] if a["staked"] else 0
        a["roi"] = round(roi * 100, 1)
        a["staked"], a["pnl"] = round(a["staked"], 2), round(a["pnl"], 2)
        if a["n"] >= LEARN_MIN_N:
            damp = a["n"] / (a["n"] + LEARN_SHRINK)
            a["weight"] = round(max(LEARN_MIN_W, min(LEARN_MAX_W, 1 + 0.5 * roi * damp)), 3)
        else:
            a["weight"] = 1.0
        a["label"] = COMBO_CAT_LABEL.get(cat, cat)
    return agg


def combo_type(a, b):
    """Combo 'type' = market kinds + sports, e.g. 'moneyline+spread|NBA+NFL'."""
    kinds = "+".join(sorted([(a.get("bt") or "other").lower(), (b.get("bt") or "other").lower()]))
    sports = "+".join(sorted([a.get("sport") or "?", b.get("sport") or "?"]))
    return kinds + "|" + sports


def make_single(state, side, c, stake, now, sizing):
    px = c["livePx"]
    if c["venue"] == "Kalshi":
        # Flat stake all-in: fractional contracts sized so price + Kalshi taker fee = stake.
        contracts = round(stake / (px + 0.07 * px * (1 - px)), 4)
        fee = round(stake - contracts * px, 2)
    else:
        contracts, fee = round(stake / px, 4), 0.0
    t = {
        "id": "%s-%d-%d" % (side, now, len(state["trades"])), "side": side, "kind": "single", "status": "open",
        "pickId": c["id"], "ticker": c.get("ticker"), "yesNo": c.get("yesNo"), "cid": c.get("cid"),
        "polySide": c.get("polySide"), "venue": c["venue"], "label": c.get("label"), "game": c.get("game"),
        "gameId": c.get("gameId"), "bt": c.get("bt"), "sport": c.get("sport"), "startTs": c.get("startTs"),
        "cappers": c.get("cappers") or [], "capperCount": c.get("capperCount") or len(c.get("cappers") or []),
        "usd": c.get("usd"), "double": c.get("double"), "why": c.get("why"), "tier": c.get("tier"),
        "scannerPx": fnum(c.get("price")), "capperEntry": fnum(c.get("entry")), "entry": round(px, 4), "band": band_of(px),
        "contracts": contracts, "fee": fee, "stake": round(stake, 2), "cost": round(stake, 2), "openedAt": now,
        "result": None, "pnl": None, "settledAt": None, "edge": c.get("dp"), "edgeParts": c.get("edgeParts"), "sizing": sizing,
    }
    state["trades"].append(t)
    return t


def make_combo(state, side, pair, stake, now, sizing, weights):
    legs = []
    for c in pair:
        legs.append({"pickId": c["id"], "ticker": c.get("ticker"), "yesNo": c.get("yesNo"), "cid": c.get("cid"),
                     "polySide": c.get("polySide"), "label": c.get("label"), "game": c.get("game"), "gameId": c.get("gameId"),
                     "sport": c.get("sport"), "bt": c.get("bt"), "startTs": c.get("startTs"), "cappers": c.get("cappers") or [],
                     "capperCount": c.get("capperCount"), "double": c.get("double"), "entry": round(c["livePx"], 4),
                     "band": band_of(c["livePx"]), "learnedWeight": round(leg_weight(c, weights), 3), "edge": c.get("dp"),
                     "result": None, "value": None})
    cpx = round(pair[0]["livePx"] * pair[1]["livePx"], 4)
    t = {"id": "%s-combo-%d-%d" % (side, now, len(state["trades"])), "side": side, "kind": "combo", "status": "open", "legs": legs,
         "label": " + ".join(l["label"] for l in legs), "game": " / ".join(l["game"] for l in legs),
         "sport": "/".join(sorted({l.get("sport") or "?" for l in legs})),
         "cappers": sorted({x for l in legs for x in l["cappers"]}), "double": bool(pair[0].get("double") and pair[1].get("double")),
         "entry": cpx, "band": band_of(cpx), "contracts": round(stake / cpx, 4), "fee": 0.0, "stake": stake, "cost": stake,
         "openedAt": now, "startTs": min(l["startTs"] or 0 for l in legs), "result": None, "pnl": None, "settledAt": None,
         "venue": "paper combo (leg × leg)", "sizing": sizing, "comboType": combo_type(pair[0], pair[1]),
         "race": state.get("race", 0), "hold": "ride to settlement"}
    state["trades"].append(t)
    return t


def feats(row):
    out = ["sport:" + (row.get("sport") or "Other"), "band:" + (row.get("band") or band_of(row.get("entry"))),
           "double:" + ("yes" if row.get("double") else ("unknown" if row.get("double") is None else "no"))]
    for c in (row.get("cappers") or [])[:3]:
        out.append("capper:" + c)
    return out


def learn_weights(log_rows, side):
    agg = {}
    for r in log_rows:
        if r.get("side") != side or r.get("kind") not in ("single", "combo-leg"):
            continue
        u = r.get("unitRoi")
        if u is None:
            continue
        for f in feats(r):
            a = agg.setdefault(f, {"n": 0, "w": 0, "l": 0, "roi": 0.0})
            a["n"] += 1
            a["w"] += 1 if r.get("won") else 0
            a["l"] += 0 if r.get("won") else 1
            a["roi"] += u
    weights = {}
    for f, a in agg.items():
        mean = a["roi"] / a["n"]
        a["meanRoi"] = round(mean, 3)
        if a["n"] >= LEARN_MIN_N:
            damp = a["n"] / (a["n"] + LEARN_SHRINK)
            w = 1 + 0.5 * mean * damp
            a["weight"] = round(max(LEARN_MIN_W, min(LEARN_MAX_W, w)), 3)
            weights[f] = a["weight"]
        else:
            a["weight"] = 1.0
        a["roi"] = round(a["roi"], 3)
    return weights, agg


def leg_weight(c, weights):
    w = 1.0
    row = dict(c)
    row["band"] = band_of(c.get("livePx"))
    cap_ws = []
    for f in feats(row):
        if f.startswith("capper:"):
            if f in weights:
                cap_ws.append(weights[f])
        elif f in weights:
            w *= weights[f]
    if cap_ws:
        w *= max(cap_ws)
    return w


def settle(state, log_rows, mk, pmk, now):
    settled = []
    for t in state["trades"]:
        co_pending = t["kind"] == "combo" and t.get("result") == "cashout" and not t.get("heldWouldBe")
        if t["status"] != "open" and not co_pending:
            continue
        if t["kind"] == "single":
            if t.get("ticker"):
                v = kalshi_settle_value(mk.get(t["ticker"]) or {}, t["yesNo"])
            else:
                v = poly_settle_value(pmk.get(t.get("cid")) or {}, t.get("polySide"))
            if v is None:
                continue
            payout = round(t["contracts"] * v, 2)
            t["pnl"] = round(payout - t["cost"], 2)
            t["result"] = "win" if v >= 0.99 else ("loss" if v <= 0.01 else "push")
            t["status"] = "settled"
            t["settledAt"] = now
            state["sides"][t["side"]]["cash"] = round(state["sides"][t["side"]]["cash"] + payout, 2)
            log_rows.append({"ts": now, "side": t["side"], "kind": "single", "tradeId": t["id"], "label": t.get("label"),
                             "sport": t.get("sport"), "band": t.get("band"), "double": t.get("double"),
                             "cappers": t.get("cappers") or [], "entry": t["entry"], "stake": t["cost"],
                             "won": t["result"] == "win", "result": t["result"], "pnl": t["pnl"],
                             "unitRoi": round(v / t["entry"] - 1, 4)})
            settled.append(t)
        else:
            vals = []
            for leg in t["legs"]:
                if leg.get("value") is None:
                    if leg.get("ticker"):
                        v = kalshi_settle_value(mk.get(leg["ticker"]) or {}, leg["yesNo"])
                    else:
                        v = poly_settle_value(pmk.get(leg.get("cid")) or {}, leg.get("polySide"))
                    if v is not None:
                        leg["value"] = v
                        leg["result"] = "win" if v >= 0.99 else ("loss" if v <= 0.01 else "push")
                        log_rows.append({"ts": now, "side": t["side"], "kind": "combo-leg", "tradeId": t["id"],
                                         "label": leg.get("label"), "sport": leg.get("sport"), "band": leg.get("band"),
                                         "double": leg.get("double"), "cappers": leg.get("cappers") or [], "entry": leg["entry"],
                                         "won": leg["result"] == "win", "result": leg["result"],
                                         "unitRoi": round(v / leg["entry"] - 1, 4)})
                vals.append(leg.get("value"))
            lost = any(v is not None and v <= 0.01 for v in vals)
            if co_pending:
                # already cashed out: just record what holding would have done (grades the cash-out rule)
                if lost or all(v is not None for v in vals):
                    prod = 0.0 if lost else vals[0] * vals[1]
                    t["heldWouldBe"] = "win" if prod >= 0.99 else ("loss" if prod <= 0.01 else "push")
                    t["heldPnl"] = round(t["contracts"] * prod - t["cost"], 2)
                    log_rows.append({"ts": now, "side": t["side"], "kind": "cashout-hindsight", "tradeId": t["id"],
                                     "comboCat": t.get("comboCat"), "reason": t.get("cashoutReason"), "cashoutPnl": t["pnl"],
                                     "heldWouldBe": t["heldWouldBe"], "heldPnl": t["heldPnl"]})
                continue
            if lost or all(v is not None for v in vals):
                prod = 0.0 if lost else vals[0] * vals[1]
                payout = round(t["contracts"] * prod, 2)
                t["pnl"] = round(payout - t["cost"], 2)
                t["result"] = "win" if prod >= 0.99 else ("loss" if prod <= 0.01 else "push")
                t["status"] = "settled"
                t["settledAt"] = now
                state["sides"][t["side"]]["cash"] = round(state["sides"][t["side"]]["cash"] + payout, 2)
                log_rows.append({"ts": now, "side": t["side"], "kind": "combo", "tradeId": t["id"], "label": t["label"],
                                 "sport": "/".join(sorted({l.get("sport") or "?" for l in t["legs"]})), "band": t["band"],
                                 "double": t["double"], "cappers": t["cappers"], "entry": t["entry"], "stake": t["cost"],
                                 "won": t["result"] == "win", "result": t["result"], "pnl": t["pnl"],
                                 "comboCat": t.get("comboCat")})
                settled.append(t)
    return settled


def cash_outs(state, log_rows, mk, pmk, now):
    """Default is ride to settlement. Since Race 2 only LOCK is on (CO_STOP_ON / CO_TRAIL_ON are False).
    Sell an open combo early (at the live bid, Kalshi fee included) only when an enabled rule fires:
      * STOP: a leg is live and the combo is worth <= 35% of cost (turning against us, save what's left), or
      * TRAIL: it was worth >= 1.3x cost and has fallen to <= 55% of that high while a leg is live, or
      * LOCK: one leg already won, the combo is worth >= 1.5x cost, and the live leg dropped >= 8c from its high
        to <= 60c (real risk of giving it all back).
    Runs every 30 minutes, so this reacts at most twice an hour."""
    out = []
    for t in state["trades"]:
        if t["status"] != "open" or t["kind"] != "combo":
            continue
        marks, live_any, won_legs = [], False, 0
        for leg in t["legs"]:
            v, src = leg_mark(leg, mk, pmk)
            if src == "settled":
                won_legs += 1 if v >= 0.99 else 0
            elif (leg.get("startTs") or 0) <= now:
                live_any = True
            if v is not None and src != "settled":
                leg["peakPx"] = round(max(float(leg.get("peakPx") or leg["entry"]), v), 4)
                leg["lastPx"] = v
            marks.append((v, src))
        if any(m[0] is None for m in marks) or any(m[1] == "settled" and m[0] <= 0.01 for m in marks):
            continue  # no live price, or already lost (settle() handles it)
        px = marks[0][0] * marks[1][0]
        value = t["contracts"] * px
        t["peakValue"] = round(max(float(t.get("peakValue") or t["cost"]), value), 2)
        reason = None
        if CO_STOP_ON and live_any and value <= CO_STOP_FRAC * t["cost"]:
            reason = "stop: live and worth %.0f%% of cost" % (value / t["cost"] * 100)
        elif CO_TRAIL_ON and live_any and t["peakValue"] >= CO_TRAIL_PEAK * t["cost"] and value <= CO_TRAIL_KEEP * t["peakValue"]:
            reason = "trail: fell from $%.2f high to $%.2f" % (t["peakValue"], value)
        elif CO_LOCK_ON and won_legs == 1 and live_any and value >= CO_LOCK_VALUE * t["cost"]:
            rest = [l for l, m in zip(t["legs"], marks) if m[1] != "settled"][0]
            if rest.get("lastPx") is not None and rest["peakPx"] - rest["lastPx"] >= CO_LOCK_DROP and rest["lastPx"] <= CO_LOCK_MAXPX:
                reason = "lock: one leg won, last leg fell %d¢ to %d¢" % (round((rest["peakPx"] - rest["lastPx"]) * 100), round(rest["lastPx"] * 100))
        if not reason:
            continue
        fee = round(0.07 * t["contracts"] * px * (1 - px), 2)
        proceeds = round(max(0.0, value - fee), 2)
        t.update({"status": "settled", "result": "cashout", "settledAt": now, "pnl": round(proceeds - t["cost"], 2),
                  "cashoutReason": reason, "cashoutPx": round(px, 4), "cashoutFee": fee, "proceeds": proceeds})
        state["sides"][t["side"]]["cash"] = round(state["sides"][t["side"]]["cash"] + proceeds, 2)
        log_rows.append({"ts": now, "race": state.get("race", 0), "side": t["side"], "kind": "combo", "tradeId": t["id"],
                         "label": t["label"], "sport": t.get("sport"), "band": t["band"], "double": t["double"],
                         "cappers": t["cappers"], "entry": t["entry"], "stake": t["cost"], "won": t["pnl"] > 0,
                         "result": "cashout", "pnl": t["pnl"], "reason": reason, "comboCat": t.get("comboCat")})
        out.append(t)
    return out


def lock_profit_signal(t, marks=None):
    """Display/metric helper: same lock-profit rule as cash_outs, but it does not sell."""
    if t.get("kind") != "combo" or len(t.get("legs") or []) < 2:
        return {"signal": "Hold", "reason": "The lock-profit rule is for two-leg combos."}
    if marks is None:
        return {"signal": "Hold", "reason": "No live marks provided."}
    if any(m[0] is None for m in marks) or any(m[1] == "settled" and m[0] <= 0.01 for m in marks):
        return {"signal": "Hold", "reason": "No live price, or a leg has already lost."}
    won = sum(1 for v, src in marks if src == "settled" and v >= 0.99)
    live_legs = [(l, m) for l, m in zip(t["legs"], marks) if m[1] != "settled"]
    px = marks[0][0] * marks[1][0]
    value = t["contracts"] * px
    multiple = value / t["cost"] if t.get("cost") else None
    if won != 1 or len(live_legs) != 1:
        return {"signal": "Hold", "reason": "Needs exactly one won leg and one still live.", "multiple": multiple}
    if multiple is None or multiple < CO_LOCK_VALUE:
        return {"signal": "Hold", "reason": "Combo is worth less than 1.5x cost.", "multiple": multiple}
    rest = live_legs[0][0]
    last = rest.get("lastPx") if rest.get("lastPx") is not None else live_legs[0][1][0]
    peak = rest.get("peakPx")
    if last is None or peak is None:
        return {"signal": "Hold", "reason": "Missing a high or live price on the last leg.", "multiple": multiple}
    if peak - last >= CO_LOCK_DROP and last <= CO_LOCK_MAXPX:
        return {"signal": "Sell now", "reason": "lock: one leg won, last leg fell %d¢ to %d¢" % (
            round((peak - last) * 100), round(last * 100)), "multiple": multiple,
            "lastPx": last, "peakPx": peak}
    return {"signal": "Hold", "reason": "Combo is at 1.5x+ but the last-leg drop rule is not met.", "multiple": multiple}


def helper_metric(state, log_rows=None):
    """How the lock-profit helper has done vs holding to settlement (paper only)."""
    trades = list(state.get("trades") or [])
    for arch in state.get("archive") or []:
        trades.extend(arch.get("trades") or [])
    sold = [t for t in trades if t.get("result") == "cashout" and str(t.get("cashoutReason") or t.get("reason") or "").startswith("lock")]
    held = {"win": 0, "loss": 0, "push": 0, "pending": 0, "pnl": 0.0}
    for t in sold:
        w = t.get("heldWouldBe")
        if w in ("win", "loss", "push"):
            held[w] += 1
        else:
            held["pending"] += 1
        if t.get("heldPnl") is not None:
            held["pnl"] += float(t["heldPnl"])
    sold_pnl = sum(float(t.get("pnl") or 0) for t in sold)
    return {
        "rule": "lock-profit: one leg won, combo >= 1.5x cost, last leg down 8c to <= 60c",
        "sold": len(sold),
        "soldPnl": round(sold_pnl, 2),
        "heldWouldBe": {k: held[k] for k in ("win", "loss", "push", "pending")},
        "heldPnl": round(held["pnl"], 2),
        "netVsHold": round(sold_pnl - held["pnl"], 2),
    }


# --------------------------------------------------------------------------- reporting
def update_scorecards(state):
    """Keep every graded pick from each scanner's public scorecard.json, so the sample grows day by day."""
    store = state.setdefault("scorecards", {})
    for side, cfg in ((k, lane_cfg(k)) for k in lane_keys(state)):
        try:
            d = http_json(raw_url(cfg["repo"], "scorecard.json"))
        except Exception:
            continue
        book = store.setdefault(side, {})
        for p in d.get("picks") or []:
            if p.get("result") not in ("W", "L"):
                continue
            key = "%s|%s|%s|%s" % (d.get("date"), p.get("ticker") or "", p.get("label") or "", p.get("side") or p.get("yesNo") or "")
            book[key] = {"date": d.get("date"), "price": fnum(p.get("kprice")) or fnum(p.get("price")), "result": p["result"],
                         "combo": bool(p.get("combo"))}
        if len(book) > 4000:
            for k in sorted(book, key=lambda k: book[k].get("date") or "")[:len(book) - 4000]:
                book.pop(k, None)


def record(rows):
    w = sum(1 for t in rows if t["result"] == "win" or (t["result"] == "cashout" and (t["pnl"] or 0) > 0))
    l = sum(1 for t in rows if t["result"] == "loss" or (t["result"] == "cashout" and (t["pnl"] or 0) <= 0))
    p = sum(1 for t in rows if t["result"] == "push")
    staked = sum(t["cost"] for t in rows)
    pnl = round(sum(t["pnl"] or 0 for t in rows), 2)
    return {"n": len(rows), "w": w, "l": l, "p": p, "co": sum(1 for t in rows if t["result"] == "cashout"),
            "staked": round(staked, 2), "pnl": pnl,
            "roi": round(pnl / staked * 100, 1) if staked else None}


def split_by(rows, keyf):
    out = {}
    for t in rows:
        out.setdefault(keyf(t), []).append(t)
    return {k: record(v) for k, v in sorted(out.items(), key=lambda kv: -len(kv[1]))}


def dbl(t):
    return "Double-grade" if t.get("double") else ("Not graded (public mode)" if t.get("double") is None else "Non-Double")



def race_form(state, side, now):
    """Today / last-7 / streak for the paper-race lane. Display only."""
    done = [x for x in state["trades"] if x["side"] == side and x["status"] == "settled" and x.get("settledAt")]
    today = datetime.fromtimestamp(int(now), PT).date()
    tday = [x for x in done if datetime.fromtimestamp(x["settledAt"], PT).date() == today]
    days = []
    week = []
    for i in range(6, -1, -1):
        d = today - timedelta(days=i)
        rows = [x for x in done if datetime.fromtimestamp(x["settledAt"], PT).date() == d]
        r = record(rows)
        r["date"] = d.isoformat()
        days.append(r)
        week.extend(rows)
    streak_r, streak_n = None, 0
    for x in sorted(done, key=lambda z: z["settledAt"], reverse=True):
        res = x.get("result")
        if res == "win" or (res == "cashout" and (x.get("pnl") or 0) > 0):
            mark = "W"
        elif res == "loss" or (res == "cashout" and (x.get("pnl") or 0) <= 0):
            mark = "L"
        else:
            continue
        if streak_r is None:
            streak_r, streak_n = mark, 1
        elif mark == streak_r:
            streak_n += 1
        else:
            break
    return {"today": record(tday), "last7": days, "last7rec": record(week),
            "streak": {"result": streak_r, "n": streak_n} if streak_r else {"result": None, "n": 0}}


def side_summary(state, side, log_rows, agg, weights, info, notes):
    trades = [t for t in state["trades"] if t["side"] == side]
    done = [t for t in trades if t["status"] == "settled"]
    singles = [t for t in done if t["kind"] == "single"]
    combos = [t for t in done if t["kind"] == "combo"]
    learned = []
    for f, a in agg.items():
        learned.append({"feature": f, "n": a["n"], "w": a["w"], "l": a["l"], "meanRoi": a["meanRoi"],
                        "weight": a["weight"], "active": a["n"] >= LEARN_MIN_N})
    learned.sort(key=lambda x: (not x["active"], -abs(x["weight"] - 1), -x["n"]))
    eq = equity(state, side)
    return {
        "name": lane_cfg(side)["name"], "short": lane_cfg(side)["short"], "testLane": bool(lane_cfg(side).get("testLane")),
        "cash": state["sides"][side]["cash"], "equity": eq,
        "change": round(eq - START_BAL, 2), "open": len([t for t in trades if t["status"] == "open"]),
        "openCost": round(sum(t["cost"] for t in trades if t["status"] == "open"), 2),
        "all": record(done), "singles": record(singles), "combos": record(combos),
        # Scoreboard fresh start: only trades opened at/after Fri Dec 4, 8:15 AM PT (bankroll not reset)
        "fresh": record([t for t in done if (t.get("openedAt") or 0) >= FRESH_START_TS]),
        "freshOpen": len([t for t in trades if t["status"] == "open" and (t.get("openedAt") or 0) >= FRESH_START_TS]),
        "byDouble": split_by(singles, dbl), "byDoubleCombos": split_by(combos, dbl),
        "bySport": split_by(singles, lambda t: t.get("sport") or "Other"),
        "byBand": split_by(singles, lambda t: t.get("band") or "?"),
        "learned": learned[:40], "activeWeights": len(weights), "mode": info.get("mode"),
        "feedUpdated": info.get("feedUpdated"), "feedError": info.get("error"), "notes": notes.get(side, {}),
        "bankroll": bankroll(state, side), "scorecardPrior": scorecard_prior(state, side),
        "comboTypes": combo_type_weights(log_rows, side),
        "cashouts": record([t for t in done if t.get("result") == "cashout"]),
        "portfolio": {"cash": state["sides"][side]["cash"], "positionsValue": positions_value(state, side),
                      "total": round(state["sides"][side]["cash"] + positions_value(state, side), 2),
                      "cost": round(sum(t["cost"] for t in side_open(state, side)), 2),
                      "payoutIfAllWin": round(sum(t.get("payout") or 0 for t in side_open(state, side)), 2)},
    }


def daily_review(state, summaries, now, published=None, all_records=None):
    today = datetime.fromtimestamp(now, PT).date()
    cut24 = now - 86400
    out = {"generatedAt": pt_str(now), "ts": now, "race": state.get("race", 0), "raceStarted": pt_str(state.get("startedAt")),
           "rules": "combo-only (2 legs), best pairs, ride to settlement",
           "note": "Paper money only. No capper names in this file.", "sides": {},
           "archives": [{"name": a["name"], "sides": {k: {"settled": record([t for t in a["trades"] if t["side"] == k and t["status"] == "settled"]),
                                                          "open": sum(1 for t in a["trades"] if t["side"] == k and t["status"] == "open")} for k in lane_keys(state)}}
                        for a in state.get("archive") or []]}
    for side, s in summaries.items():
        done = [t for t in state["trades"] if t["side"] == side and t["status"] == "settled"]
        tday = [t for t in done if datetime.fromtimestamp(t["settledAt"], PT).date() == today]
        last24 = [t for t in done if t["settledAt"] >= cut24]
        out["sides"][side] = {
            "name": s["name"], "mode": s["mode"], "equity": s["equity"], "cash": s["cash"], "change": s["change"],
            "record": s["all"], "singles": s["singles"], "combos": s["combos"], "open": s["open"],
            "today": record(tday), "last24h": record(last24), "last7rec": s.get("last7rec"),
            "last7": s.get("last7"), "streak": s.get("streak"), "byDouble": s["byDouble"],
            "bySport": dict(list(s["bySport"].items())[:6]), "byBand": s["byBand"],
            "learnedNonCapper": [x for x in s["learned"] if x["active"] and not x["feature"].startswith("capper:")][:8],
            "activeCapperWeights": sum(1 for x in s["learned"] if x["active"] and x["feature"].startswith("capper:")),
            "settledLast24h": [{"label": t["label"], "kind": t["kind"], "sport": t.get("sport"), "entry": t["entry"],
                                 "result": t["result"], "pnl": t["pnl"], "double": t.get("double")} for t in last24][-15:],
        }
    k, p = out["sides"]["kalshi"]["equity"], out["sides"]["poly"]["equity"]
    out["leader"] = "Tied" if abs(k - p) < 0.005 else ("Kalshi Scanner" if k > p else "Polymarket Scanner")
    out["gap"] = round(abs(k - p), 2)
    out["cashoutHelper"] = helper_metric(state)
    if published:
        try:
            import published_board as _pb
            out["published"] = _pb.public_review(published)
        except Exception:
            out["published"] = {"leader": published.get("leader"), "gap": published.get("gap")}
    if all_records:
        try:
            import scanner_records as _sr
            out["allRecords"] = _sr.public_review(all_records)
        except Exception:
            out["allRecords"] = {"updatedAt": all_records.get("updatedAt")}
    return out


def kalshi_bid(m, yes_no):
    """What a position could be sold for right now (the side's bid), like Kalshi's market value."""
    yes = (yes_no or "").lower() == "yes"
    v = fnum(m.get("yes_bid_dollars" if yes else "no_bid_dollars"))
    if not v:
        last = fnum(m.get("last_price_dollars"))
        if last is not None:
            v = last if yes else 1 - last
    return v


def leg_mark(leg, mk, pmk):
    if leg.get("value") is not None:
        return float(leg["value"]), "settled"
    if leg.get("ticker"):
        m = mk.get(leg["ticker"]) or {}
        v = kalshi_settle_value(m, leg.get("yesNo"))
        if v is not None:
            return v, "settled"
        b = kalshi_bid(m, leg.get("yesNo")) if m else None
        return b, "Kalshi"
    m = pmk.get(leg.get("cid")) or {}
    return (poly_price(m, leg.get("polySide")) if m else None), "Polymarket"


def mark_positions(state, mk, pmk):
    """Kalshi-portfolio view of every open bet: market value at the live price, payout, gain/loss."""
    for t in state["trades"]:
        if t["status"] != "open":
            continue
        if t["kind"] == "single":
            px, src = leg_mark(t, mk, pmk)
        else:
            marks = [leg_mark(l, mk, pmk) for l in t["legs"]]
            px = None if any(m[0] is None for m in marks) else marks[0][0] * marks[1][0]
            src = "Kalshi" if all(m[1] in ("Kalshi", "settled") for m in marks) else "Polymarket"
        t["payout"] = round(t["contracts"] * 1.0, 2)
        t["avgPx"] = round(t["cost"] / t["contracts"], 4) if t["contracts"] else None
        if px is None:
            px = t["entry"]
            src = "entry (no live price)"
        t["mark"] = round(px, 4)
        t["markSrc"] = src
        t["value"] = round(t["contracts"] * px, 2)
        t["gl"] = round(t["value"] - t["cost"], 2)
        t["glPct"] = round(t["gl"] / t["cost"] * 100, 1) if t["cost"] else None


def positions_value(state, side):
    return round(sum(t.get("value", t["cost"]) for t in side_open(state, side)), 2)


def trade_view(t):
    v = {k: t.get(k) for k in ("id", "side", "kind", "status", "label", "game", "sport", "venue", "ticker", "yesNo",
                                "cappers", "capperCount", "usd", "double", "why", "entry", "scannerPx", "band",
                                "contracts", "fee", "stake", "cost", "result", "pnl", "startTs", "openedAt", "settledAt",
                                "payout", "avgPx", "mark", "markSrc", "value", "gl", "glPct", "comboType", "race", "comboCat", "comboCats", "typeWeight",
                                "cashoutReason", "cashoutPx", "proceeds", "heldWouldBe", "heldPnl", "peakValue")}
    if t["kind"] == "combo":
        v["legs"] = [{k: l.get(k) for k in ("label", "game", "ticker", "yesNo", "entry", "double", "cappers", "result",
                                             "learnedWeight", "startTs", "venue", "bt", "sport")} for l in t["legs"]]
    return v


# --------------------------------------------------------------------------- main
def archive_and_reset(state, log_rows, now):
    """Archive the current book as 'Race N (pre-reset)' and restart both sides at $100 with no open bets.
    Archived bets are kept (and still settle for the record) but never touch the new balances."""
    old = int(state.get("race") or 0)
    arch = {"race": old, "name": "Race %d (pre-reset)" % old, "startedAt": state.get("startedAt"), "endedAt": now,
            "sides": {k: dict(state["sides"][k]) for k in lane_keys(state)}, "trades": state["trades"], "equity": state.get("equity") or []}
    state.setdefault("archive", []).append(arch)
    for r in log_rows:
        r.setdefault("race", old)
        if r["race"] == old:
            r["preReset"] = True
    fresh = new_state()
    for k in ("archive", "scorecards"):
        fresh[k] = state.get(k) or fresh.get(k)
    fresh["race"] = CURRENT_RACE
    fresh["startedAt"] = now
    fresh["seen"] = state.get("seen") or fresh["seen"]
    state.clear()
    state.update(fresh)
    print("Archived race %d (%d bets) and restarted all lanes at $%.0f." % (old, len(arch["trades"]), START_BAL))


def settle_archives(state, mk, pmk, now):
    """Keep settling archived bets so the old race's record completes. Their money stays in the archive."""
    rows = []
    for arch in state.get("archive") or []:
        tmp = {"trades": arch["trades"], "sides": arch["sides"]}
        settle(tmp, rows, mk, pmk, now)
        for r in rows:
            r["race"] = arch["race"]
            r["preReset"] = True
    return rows


def archive_view(arch):
    out = {"name": arch["name"], "startedAt": pt_str(arch.get("startedAt")), "endedAt": pt_str(arch.get("endedAt")), "sides": {}}
    for side in lane_keys(arch):
        tr = [t for t in arch["trades"] if t["side"] == side]
        done = [t for t in tr if t["status"] == "settled"]
        op = [t for t in tr if t["status"] == "open"]
        types = {}
        for t in done:
            if t["kind"] == "combo":
                types.setdefault(COMBO_CAT_LABEL.get(t.get("comboCat"), t.get("comboCat") or "combo"), []).append(t)
        sd = (arch.get("sides") or {}).get(side) or {}
        out["sides"][side] = {"name": lane_cfg(side)["name"], "bets": len(tr), "settled": record(done), "open": len(op),
                              "openCost": round(sum(t["cost"] for t in op), 2), "cashAtReset": sd.get("cash"),
                              "equityAtReset": round((sd.get("cash") or 0) + sum(t["cost"] for t in op), 2),
                              "openValue": round(sum(t.get("value", t["cost"]) for t in op), 2),
                              "cashouts": record([t for t in done if t.get("result") == "cashout"]),
                              "comboTypes": {k: record(v) for k, v in types.items()}}
    out["trades"] = [trade_view(t) for t in sorted(arch["trades"], key=lambda t: (t["status"] != "open", -(t.get("settledAt") or t["openedAt"])))]
    return out


def main():
    force = "--force" in sys.argv or os.environ.get("FORCE_TICK") == "true"
    now = now_ts()
    pw = passcode()
    gate = load_json(GATE_PATH, None)
    if pw and not gate:
        raise SystemExit("docs/gate.json missing")
    state = ensure_lanes(load_private(STATE_PATH, None, gate, pw) or new_state())
    log_rows = load_private(LOG_PATH, [], gate, pw)
    if int(state.get("race") or 0) < CURRENT_RACE:
        archive_and_reset(state, log_rows, now)
        ensure_lanes(state)
        force = True
    if not force and now - (state.get("lastTick") or 0) < MIN_TICK_GAP_S:
        print("Last tick %ds ago; backup cron skipping." % (now - state["lastTick"]))
        return 0
    notes = {k: {} for k in LANES}
    infos, cands = {}, {}
    for side in SIDES:
        try:
            cands[side], infos[side] = read_side(side, pw, now)
        except SystemExit:
            raise
        except Exception as e:  # noqa: BLE001
            cands[side], infos[side] = [], {"mode": "error", "feedUpdated": "", "error": "feed unreachable (%s)" % type(e).__name__}
        notes[side]["picksInFeed"] = len(cands[side])
        notes[side]["preGame"] = sum(1 for c in cands[side] if not c.get("live") and (c.get("startTs") or 0) > now)
        notes[side]["doubleInFeed"] = sum(1 for c in cands[side] if c.get("double"))
    cands["optimal"] = optimal_candidates(cands.get("kalshi") or [], cands.get("poly") or [],
                                          infos.get("poly", {}).get("goldenCands") or [], now)
    feeds = " + ".join(x for x in (infos.get("kalshi", {}).get("feedUpdated"), infos.get("poly", {}).get("feedUpdated")) if x)
    infos["optimal"] = {"mode": "test-lane", "feedUpdated": feeds, "error": None}
    notes["optimal"]["picksInFeed"] = len(cands["optimal"])
    notes["optimal"]["preGame"] = sum(1 for c in cands["optimal"] if not c.get("live") and (c.get("startTs") or 0) > now)
    notes["optimal"]["doubleInFeed"] = sum(1 for c in cands["optimal"] if c.get("double") or c.get("golden"))
    # market data for candidates + open trades
    tickers, cids = set(), set()
    for side in LANES:
        for c in cands.get(side) or []:
            if c.get("ticker"):
                tickers.add(c["ticker"])
            elif c.get("cid"):
                cids.add(c["cid"])
    for t in state["trades"] + [t for a in state.get("archive") or [] for t in a["trades"]]:
        if t["status"] != "open":
            continue
        for leg in (t["legs"] if t["kind"] == "combo" else [t]):
            if leg.get("ticker"):
                tickers.add(leg["ticker"])
            elif leg.get("cid"):
                cids.add(leg["cid"])
    mk = kalshi_markets(tickers)
    pmk = poly_markets(cids)

    settled = settle(state, log_rows, mk, pmk, now)
    for r in log_rows:
        r.setdefault("race", state.get("race", 0))
    log_rows.extend(settle_archives(state, mk, pmk, now))
    for t in state["trades"]:
        if t["kind"] == "combo" and not t.get("comboCat"):
            t["comboCat"] = "double-double" if t.get("double") else "top-ranked"  # combos placed before types existed
    cashed = cash_outs(state, log_rows, mk, pmk, now)
    # every bet is in the learning log (backfills bets placed before bet-logging existed)
    logged = {r.get("tradeId") for r in log_rows if r.get("kind") == "bet"}
    for t in state["trades"]:
        if t["id"] not in logged:
            log_rows.append({"ts": t["openedAt"], "side": t["side"], "kind": "bet", "betKind": t["kind"], "tradeId": t["id"],
                             "label": t["label"], "sport": t.get("sport"), "band": t.get("band"), "double": t.get("double"),
                             "cappers": t.get("cappers") or [], "entry": t["entry"], "stake": t["cost"],
                             "sizing": t.get("sizing") or {"rule": "flat $2/$3/$5 (before bankroll rules)"}})
    update_scorecards(state)
    entered, combos, learn, priors = [], [], {}, {}
    for side in LANES:
        weights, agg = learn_weights(log_rows, side)
        learn[side] = (weights, agg)
        priors[side] = scorecard_prior(state, side)
        e, c = fund_side(state, side, cands.get(side) or [], mk, pmk, agg, weights, priors[side], now, notes, log_rows)
        entered += e
        combos += c
    state["lastTick"] = now
    state["ticks"] = int(state.get("ticks") or 0) + 1
    mark_positions(state, mk, pmk)
    for arch in state.get("archive") or []:
        mark_positions({"trades": arch["trades"]}, mk, pmk)
    eq_pt = {"ts": now}
    for side in LANES:
        eq_pt[side] = equity(state, side)
        eq_pt[side + "Total"] = round(state["sides"][side]["cash"] + positions_value(state, side), 2)
    state["equity"].append(eq_pt)
    state["equity"] = state["equity"][-3000:]

    summaries = {side: side_summary(state, side, log_rows, learn[side][1], learn[side][0], infos[side], notes) for side in LANES}
    for side, s in summaries.items():
        s.update(race_form(state, side, now))
    def _fetch(repo, path, timeout=25):
        return http_json(raw_url(repo, path), timeout=max(int(timeout or 25), 25))
    published = {}
    try:
        import published_board as _pb
        published = _pb.build(now=now, fetch=_fetch)
    except Exception as e:
        print("published board skipped:", type(e).__name__, flush=True)
        published = {}
    all_records = {}
    try:
        import scanner_records as _sr
        all_records = _sr.build(
            now=now, fetch=_fetch, passcode=pw, published=published,
            sides=summaries, started_at=pt_str(state.get("startedAt")),
            race_no=state.get("race", 0),
        )
    except Exception as e:
        print("all records skipped:", type(e).__name__, flush=True)
        all_records = {}
    trades = sorted(state["trades"], key=lambda t: (t["status"] != "open", -(t.get("settledAt") or t["openedAt"])))
    dash = {
        "updatedAt": pt_str(now), "ts": now, "startedAt": pt_str(state["startedAt"]), "startBalance": START_BAL,
        "paperOnly": True, "sides": summaries,
        "trades": [trade_view(t) for t in trades[:400]], "equity": state["equity"][-1500:],
        "rules": {"pctDouble": PCT_DOUBLE, "pctStrong": PCT_STRONG, "pctBase": PCT_BASE, "pctComboDouble": PCT_COMBO_DOUBLE,
                  "pctCombo": PCT_COMBO, "kellyFraction": KELLY_FRACTION, "kellyMaxMult": KELLY_MAX_MULT, "maxPct": MAX_PCT,
                  "reservePct": RESERVE_PCT, "brakeDD": BRAKE_DD, "brakeOffDD": BRAKE_OFF_DD, "brakeMult": BRAKE_MULT,
                  "learnMinN": LEARN_MIN_N, "comboLegBand": [COMBO_LEG_MIN, COMBO_LEG_MAX], "comboLegMaxUses": COMBO_LEG_MAX_USES,
                  "comboTopFrac": COMBO_TOP_FRAC, "maxSettleDays": MAX_SETTLE_DAYS, "singles": SINGLES_ENABLED,
                  "maxNewCombos": MAX_NEW_COMBOS_PER_RUN, "maxSameType": MAX_SAME_TYPE_PER_RUN,
                  "co": {"stopOn": CO_STOP_ON, "trailOn": CO_TRAIL_ON, "lockOn": CO_LOCK_ON,
                         "stopFrac": CO_STOP_FRAC, "trailPeak": CO_TRAIL_PEAK, "trailKeep": CO_TRAIL_KEEP,
                         "lockValue": CO_LOCK_VALUE, "lockDrop": CO_LOCK_DROP, "lockMaxPx": CO_LOCK_MAXPX},
                  "comboCats": COMBO_CAT_LABEL,
                  "optimal": {"maxNewCombos": LANES["optimal"]["maxNewCombos"], "stakeMin": LANES["optimal"]["stakeMin"],
                              "stakeMax": LANES["optimal"]["stakeMax"], "demote": sorted(DEMOTE_CAPPERS)}},
        "thisTick": {"entered": len(entered), "combos": len(combos), "settled": len(settled), "cashouts": len(cashed)},
        "cashoutHelper": helper_metric(state, log_rows),
        "published": published, "allRecords": all_records,
        "race": state.get("race", 0), "archives": [archive_view(a) for a in reversed(state.get("archive") or [])],
        "combosNow": [trade_view(t) for t in combos],
    }
    review = daily_review(state, summaries, now, published=published, all_records=all_records)
    os.makedirs(DATA, exist_ok=True)
    save_private(STATE_PATH, state, gate, pw)
    save_private(LOG_PATH, log_rows, gate, pw)
    write_json(DASH_PATH, encrypt(dash, gate, pw) if pw else dash, compact=True)
    write_json(REVIEW_PATH, review)
    # Log counts only (never capper names or the passcode).
    for side in LANES:
        s = summaries[side]
        print("%s mode=%s feed=%s picks=%d pregame=%d double=%d entered=%s skipped=%s combo=%s equity=%.2f" % (
            side, s["mode"], s["feedUpdated"], notes[side].get("picksInFeed", 0), notes[side].get("preGame", 0),
            notes[side].get("doubleInFeed", 0), notes[side].get("enteredNow"), json.dumps(notes[side].get("skipped")),
            notes[side].get("combo"), s["equity"]))
        print("  %s bankroll cash=%.2f open=%.2f units=%s brake=%s combos_now=%s legs=%s pairs=%s" % (
            side, s["cash"], s["openCost"], json.dumps(s["bankroll"]["units"]), s["bankroll"]["brake"],
            notes[side].get("combosNow"), notes[side].get("comboLegsEligible"), notes[side].get("comboPairs")))
    print("settled=%d entered=%d combos=%d cashouts=%d" % (len(settled), len(entered), len(combos), len(cashed)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
