#!/usr/bin/env python3
"""Scanner Paper Race: Kalshi Scanner picks vs Polymarket Scanner picks.

PAPER MONEY ONLY. This never places a real order and never uses any account
credentials. It reads each scanner's published picks, "buys" them at the live
public Kalshi (or Polymarket) price, and settles from public market results.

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
STAKE_DOUBLE = 5.0
STAKE_STRONG = 3.0
STAKE_BASE = 2.0
MAX_PCT = 0.10            # never more than 10% of the side's balance on one ticket
MAX_OPEN_PCT = 0.60       # keep at least 40% of equity in cash so one slate can't take it all
MIN_PX, MAX_PX = 0.03, 0.97
COMBO_LEG_MIN, COMBO_LEG_MAX = 0.35, 0.90
COMBO_EVERY_S = 55 * 60   # one 2-pick combo per side per hour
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
            r["id"] = "%s|%s" % (r["ticker"], r["yesNo"])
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
        "sides": {k: {"cash": START_BAL, "lastCombo": 0} for k in SIDES},
        "trades": [], "equity": [], "seen": {k: [] for k in SIDES}, "ticks": 0,
    }


def side_open(state, side):
    return [t for t in state["trades"] if t["side"] == side and t["status"] == "open"]


def equity(state, side):
    return round(state["sides"][side]["cash"] + sum(t["cost"] for t in side_open(state, side)), 2)


def stake_for(c, eq):
    if c.get("double"):
        s = STAKE_DOUBLE
    elif c.get("high") or int(c.get("capperCount") or 0) >= 2:
        s = STAKE_STRONG
    else:
        s = STAKE_BASE
    return round(min(s, MAX_PCT * eq), 2)


def rank_key(c):
    return (1 if c.get("double") else 0, tuple(c.get("score") or []), c.get("usd") or 0)


def enter_singles(state, side, cands, mk, pmk, now, notes):
    held_ids = {t["pickId"] for t in state["trades"] if t["side"] == side and t["kind"] == "single"}
    seen = set(state["seen"].get(side) or [])
    open_groups = {(t.get("gameId"), t.get("bt")) for t in side_open(state, side) if t["kind"] == "single"}
    entered = []
    skipped = {}

    def skip(why):
        skipped[why] = skipped.get(why, 0) + 1

    # one ticket per game + market type: keep the strongest side only
    best = {}
    for c in cands:
        if c["id"] in held_ids:
            continue
        if c.get("live") or (c.get("startTs") and c["startTs"] <= now):
            skip("already started")
            continue
        g = (c["gameId"], c["bt"])
        if g not in best or rank_key(c) > rank_key(best[g]):
            best[g] = c
    for c in sorted(best.values(), key=rank_key, reverse=True):
        if (c["gameId"], c["bt"]) in open_groups:
            skip("already holding this game")
            continue
        if c["ticker"]:
            m = mk.get(c["ticker"]) or {}
            if not m or not kalshi_open(m):
                skip("market closed/unavailable")
                continue
            exp = kalshi_expiry_ts(m)
            if exp and exp > now + MAX_SETTLE_DAYS * 86400:
                skip("settles more than a week out")
                continue
            px = kalshi_ask(m, c["yesNo"])
            venue = "Kalshi"
        else:
            m = pmk.get(c.get("cid")) or {}
            px = poly_price(m, c.get("polySide")) if m and not m.get("closed") else None
            venue = "Polymarket"
        if px is None or px < MIN_PX or px > MAX_PX:
            skip("no usable price")
            continue
        eq = equity(state, side)
        stake = stake_for(c, eq)
        open_cost = sum(t["cost"] for t in side_open(state, side))
        if stake < 1:
            skip("balance too low")
            continue
        if open_cost + stake > MAX_OPEN_PCT * eq:
            skip("60% open-exposure cap")
            continue
        if venue == "Kalshi":
            # Flat stake all-in: fractional contracts sized so price + Kalshi taker fee = stake.
            contracts = round(stake / (px + 0.07 * px * (1 - px)), 4)
            fee = round(stake - contracts * px, 2)
            cost = round(stake, 2)
        else:
            contracts = round(stake / px, 4)
            fee = 0.0
            cost = round(stake, 2)
        if cost > state["sides"][side]["cash"]:
            skip("not enough cash")
            continue
        state["sides"][side]["cash"] = round(state["sides"][side]["cash"] - cost, 2)
        t = {
            "id": "%s-%d-%d" % (side, now, len(state["trades"])), "side": side, "kind": "single", "status": "open",
            "pickId": c["id"], "ticker": c.get("ticker"), "yesNo": c.get("yesNo"), "cid": c.get("cid"),
            "polySide": c.get("polySide"), "venue": venue, "label": c.get("label"), "game": c.get("game"),
            "gameId": c.get("gameId"), "bt": c.get("bt"), "sport": c.get("sport"), "startTs": c.get("startTs"),
            "cappers": c.get("cappers") or [], "capperCount": c.get("capperCount") or len(c.get("cappers") or []),
            "usd": c.get("usd"), "double": c.get("double"), "why": c.get("why"),
            "scannerPx": fnum(c.get("price")), "entry": round(px, 4), "band": band_of(px),
            "contracts": contracts, "fee": fee, "stake": cost,
            "cost": cost, "openedAt": now, "result": None, "pnl": None, "settledAt": None,
        }
        state["trades"].append(t)
        open_groups.add((c["gameId"], c["bt"]))
        seen.add(c["id"])
        entered.append(t)
    state["seen"][side] = sorted(seen)[-3000:]
    notes[side]["enteredNow"] = len(entered)
    notes[side]["skipped"] = skipped
    return entered


# --------------------------------------------------------------------------- learning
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


def build_combo(state, side, cands, mk, pmk, weights, now, notes):
    sd = state["sides"][side]
    if now - (sd.get("lastCombo") or 0) < COMBO_EVERY_S:
        notes[side]["combo"] = "next combo after %s" % pt_str((sd.get("lastCombo") or 0) + COMBO_EVERY_S)
        return None
    pool = []
    ranked = sorted([c for c in cands if not c.get("live") and (c.get("startTs") or 0) > now], key=rank_key, reverse=True)
    n = max(1, len(ranked))
    for i, c in enumerate(ranked):
        if c.get("ticker"):
            m = mk.get(c["ticker"]) or {}
            if not m or not kalshi_open(m):
                continue
            exp = kalshi_expiry_ts(m)
            if exp and exp > now + 2 * 86400:
                continue
            px = kalshi_ask(m, c["yesNo"])
        else:
            m = pmk.get(c.get("cid")) or {}
            px = poly_price(m, c.get("polySide")) if m and not m.get("closed") else None
        if px is None or px < COMBO_LEG_MIN or px > COMBO_LEG_MAX:
            continue
        cc = dict(c)
        cc["livePx"] = px
        base = 1.0 + (2.0 if c.get("double") else 0.0) + (1.0 - i / n)  # Double-grade first, then scanner rank
        cc["lw"] = round(leg_weight(cc, weights), 3)
        cc["pickScore"] = round(base * cc["lw"], 4)
        pool.append(cc)
    pool.sort(key=lambda x: x["pickScore"], reverse=True)
    prior = {tuple(sorted(l["pickId"] for l in t["legs"])) for t in state["trades"] if t["side"] == side and t["kind"] == "combo"}
    combo = None
    for a in pool:
        for b in pool:
            if b is a or b["gameId"] == a["gameId"] or (b.get("game") and b.get("game") == a.get("game")):
                continue
            if tuple(sorted([a["id"], b["id"]])) in prior:
                continue
            combo = (a, b)
            break
        if combo:
            break
    if not combo:
        notes[side]["combo"] = "no 2-game combo available (needs two pre-game picks on different games priced 35–90¢)"
        return None
    a, b = combo
    eq = equity(state, side)
    stake = STAKE_DOUBLE if (a.get("double") and b.get("double")) else STAKE_STRONG
    stake = round(min(stake, MAX_PCT * eq), 2)
    if stake < 1 or stake > sd["cash"]:
        notes[side]["combo"] = "skipped: balance too low"
        return None
    cpx = round(a["livePx"] * b["livePx"], 4)
    sd["cash"] = round(sd["cash"] - stake, 2)
    sd["lastCombo"] = now
    legs = []
    for c in (a, b):
        legs.append({"pickId": c["id"], "ticker": c.get("ticker"), "yesNo": c.get("yesNo"), "cid": c.get("cid"),
                     "polySide": c.get("polySide"), "label": c.get("label"), "game": c.get("game"), "gameId": c.get("gameId"),
                     "sport": c.get("sport"), "startTs": c.get("startTs"), "cappers": c.get("cappers") or [],
                     "capperCount": c.get("capperCount"), "double": c.get("double"), "entry": round(c["livePx"], 4),
                     "band": band_of(c["livePx"]), "learnedWeight": c["lw"], "result": None, "value": None})
    t = {"id": "%s-combo-%d" % (side, now), "side": side, "kind": "combo", "status": "open", "legs": legs,
         "label": " + ".join(l["label"] for l in legs), "game": " / ".join(l["game"] for l in legs),
         "cappers": sorted({x for l in legs for x in l["cappers"]}), "double": bool(a.get("double") and b.get("double")),
         "entry": cpx, "band": band_of(cpx), "contracts": round(stake / cpx, 4), "fee": 0.0, "stake": stake, "cost": stake,
         "openedAt": now, "startTs": min(l["startTs"] or 0 for l in legs), "result": None, "pnl": None, "settledAt": None,
         "venue": "paper combo (leg × leg)"}
    state["trades"].append(t)
    notes[side]["combo"] = "entered"
    return t


def settle(state, log_rows, mk, pmk, now):
    settled = []
    for t in state["trades"]:
        if t["status"] != "open":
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
                                 "won": t["result"] == "win", "result": t["result"], "pnl": t["pnl"]})
                settled.append(t)
    return settled


# --------------------------------------------------------------------------- reporting
def record(rows):
    w = sum(1 for t in rows if t["result"] == "win")
    l = sum(1 for t in rows if t["result"] == "loss")
    p = sum(1 for t in rows if t["result"] == "push")
    staked = sum(t["cost"] for t in rows)
    pnl = round(sum(t["pnl"] or 0 for t in rows), 2)
    return {"n": len(rows), "w": w, "l": l, "p": p, "staked": round(staked, 2), "pnl": pnl,
            "roi": round(pnl / staked * 100, 1) if staked else None}


def split_by(rows, keyf):
    out = {}
    for t in rows:
        out.setdefault(keyf(t), []).append(t)
    return {k: record(v) for k, v in sorted(out.items(), key=lambda kv: -len(kv[1]))}


def dbl(t):
    return "Double-grade" if t.get("double") else ("Not graded (public mode)" if t.get("double") is None else "Non-Double")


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
        "name": SIDES[side]["name"], "short": SIDES[side]["short"], "cash": state["sides"][side]["cash"], "equity": eq,
        "change": round(eq - START_BAL, 2), "open": len([t for t in trades if t["status"] == "open"]),
        "openCost": round(sum(t["cost"] for t in trades if t["status"] == "open"), 2),
        "all": record(done), "singles": record(singles), "combos": record(combos),
        "byDouble": split_by(singles, dbl), "byDoubleCombos": split_by(combos, dbl),
        "bySport": split_by(singles, lambda t: t.get("sport") or "Other"),
        "byBand": split_by(singles, lambda t: t.get("band") or "?"),
        "learned": learned[:40], "activeWeights": len(weights), "mode": info.get("mode"),
        "feedUpdated": info.get("feedUpdated"), "feedError": info.get("error"), "notes": notes.get(side, {}),
        "lastCombo": pt_str(state["sides"][side].get("lastCombo")),
    }


def daily_review(state, summaries, now):
    today = datetime.fromtimestamp(now, PT).date()
    cut24 = now - 86400
    out = {"generatedAt": pt_str(now), "ts": now, "note": "Paper money only. No capper names in this file.", "sides": {}}
    for side, s in summaries.items():
        done = [t for t in state["trades"] if t["side"] == side and t["status"] == "settled"]
        tday = [t for t in done if datetime.fromtimestamp(t["settledAt"], PT).date() == today]
        last24 = [t for t in done if t["settledAt"] >= cut24]
        out["sides"][side] = {
            "name": s["name"], "mode": s["mode"], "equity": s["equity"], "cash": s["cash"], "change": s["change"],
            "record": s["all"], "singles": s["singles"], "combos": s["combos"], "open": s["open"],
            "today": record(tday), "last24h": record(last24), "byDouble": s["byDouble"],
            "bySport": dict(list(s["bySport"].items())[:6]), "byBand": s["byBand"],
            "learnedNonCapper": [x for x in s["learned"] if x["active"] and not x["feature"].startswith("capper:")][:8],
            "activeCapperWeights": sum(1 for x in s["learned"] if x["active"] and x["feature"].startswith("capper:")),
            "settledLast24h": [{"label": t["label"], "kind": t["kind"], "sport": t.get("sport"), "entry": t["entry"],
                                 "result": t["result"], "pnl": t["pnl"], "double": t.get("double")} for t in last24][-15:],
        }
    k, p = out["sides"]["kalshi"]["equity"], out["sides"]["poly"]["equity"]
    out["leader"] = "Tied" if abs(k - p) < 0.005 else ("Kalshi Scanner" if k > p else "Polymarket Scanner")
    out["gap"] = round(abs(k - p), 2)
    return out


def trade_view(t):
    v = {k: t.get(k) for k in ("id", "side", "kind", "status", "label", "game", "sport", "venue", "ticker", "yesNo",
                                "cappers", "capperCount", "usd", "double", "why", "entry", "scannerPx", "band",
                                "contracts", "fee", "stake", "cost", "result", "pnl", "startTs", "openedAt", "settledAt")}
    if t["kind"] == "combo":
        v["legs"] = [{k: l.get(k) for k in ("label", "game", "ticker", "yesNo", "entry", "double", "cappers", "result",
                                             "learnedWeight", "startTs")} for l in t["legs"]]
    return v


# --------------------------------------------------------------------------- main
def main():
    force = "--force" in sys.argv or os.environ.get("FORCE_TICK") == "true"
    now = now_ts()
    pw = passcode()
    gate = load_json(GATE_PATH, None)
    if pw and not gate:
        raise SystemExit("docs/gate.json missing")
    state = load_private(STATE_PATH, None, gate, pw) or new_state()
    log_rows = load_private(LOG_PATH, [], gate, pw)
    if not force and now - (state.get("lastTick") or 0) < MIN_TICK_GAP_S:
        print("Last tick %ds ago; backup cron skipping." % (now - state["lastTick"]))
        return 0
    notes = {k: {} for k in SIDES}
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
    # market data for candidates + open trades
    tickers, cids = set(), set()
    for side in SIDES:
        for c in cands[side]:
            if c.get("ticker"):
                tickers.add(c["ticker"])
            elif c.get("cid"):
                cids.add(c["cid"])
    for t in state["trades"]:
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
    entered, combos, learn = [], [], {}
    for side in SIDES:
        entered += enter_singles(state, side, cands[side], mk, pmk, now, notes)
        weights, agg = learn_weights(log_rows, side)
        learn[side] = (weights, agg)
        c = build_combo(state, side, cands[side], mk, pmk, weights, now, notes)
        if c:
            combos.append(c)
    state["lastTick"] = now
    state["ticks"] = int(state.get("ticks") or 0) + 1
    state["equity"].append({"ts": now, "kalshi": equity(state, "kalshi"), "poly": equity(state, "poly")})
    state["equity"] = state["equity"][-3000:]

    summaries = {side: side_summary(state, side, log_rows, learn[side][1], learn[side][0], infos[side], notes) for side in SIDES}
    trades = sorted(state["trades"], key=lambda t: (t["status"] != "open", -(t.get("settledAt") or t["openedAt"])))
    dash = {
        "updatedAt": pt_str(now), "ts": now, "startedAt": pt_str(state["startedAt"]), "startBalance": START_BAL,
        "paperOnly": True, "sides": summaries,
        "trades": [trade_view(t) for t in trades[:400]], "equity": state["equity"][-1500:],
        "rules": {"stakeDouble": STAKE_DOUBLE, "stakeStrong": STAKE_STRONG, "stakeBase": STAKE_BASE, "maxPct": MAX_PCT,
                  "maxOpenPct": MAX_OPEN_PCT, "learnMinN": LEARN_MIN_N, "comboLegBand": [COMBO_LEG_MIN, COMBO_LEG_MAX]},
        "thisTick": {"entered": len(entered), "combos": len(combos), "settled": len(settled)},
    }
    review = daily_review(state, summaries, now)
    os.makedirs(DATA, exist_ok=True)
    save_private(STATE_PATH, state, gate, pw)
    save_private(LOG_PATH, log_rows, gate, pw)
    write_json(DASH_PATH, encrypt(dash, gate, pw) if pw else dash, compact=True)
    write_json(REVIEW_PATH, review)
    # Log counts only (never capper names or the passcode).
    for side in SIDES:
        s = summaries[side]
        print("%s mode=%s feed=%s picks=%d pregame=%d double=%d entered=%s skipped=%s combo=%s equity=%.2f" % (
            side, s["mode"], s["feedUpdated"], notes[side].get("picksInFeed", 0), notes[side].get("preGame", 0),
            notes[side].get("doubleInFeed", 0), notes[side].get("enteredNow"), json.dumps(notes[side].get("skipped")),
            notes[side].get("combo"), s["equity"]))
    print("settled=%d entered=%d combos=%d" % (len(settled), len(entered), len(combos)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
