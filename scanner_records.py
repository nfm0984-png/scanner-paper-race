#!/usr/bin/env python3
"""Cross-scanner current-record board.

Each paper-race tick pulls a short W–L / win rate / P&L / period summary from:
  * Kalshi Scanner (live site: nfm0984-png/precision-scanner)
  * Polymarket Scanner scorecard + published ledger
  * Retired Kalshi Scanner ledger (historical, no live site)
  * This repo's $100 paper-race lanes
  * BTC bot paper V1 / V2 (data/state.json) and real-money Live (encrypted docs/live.json)
  * Learning Bot Pick Trading, if that repo has published a record; otherwise "starting"

Only summaries are stored on the dashboard (already encrypted with the race passcode).
The live ledger is decrypted in memory and never written into this repo.
"""
from __future__ import annotations

import base64
import hashlib
import json
import secrets
from datetime import datetime
from zoneinfo import ZoneInfo

PT = ZoneInfo("America/Los_Angeles")
from fresh_start import FRESH_START_TS, FRESH_START_PT, FRESH_PERIOD, BANNER, BANNER_NOTE, BTC_NOTE, after as _after_fresh

REPOS = {
    "precision": "nfm0984-png/precision-scanner",
    "kalshi": "nfm0984-png/kalshi-scanner",
    "poly": "nfm0984-png/whale-scanner-kexg2auz",
    "btc": "nfm0984-png/btc-paper-bot",
    "learning": "nfm0984-png/learning-bot",
}

BTC_STATE = "data/state.json"
BTC_LIVE = "docs/live.json"
BTC_LIVE_GATE = "docs/live_gate.json"
PRECISION_RECORD = "data/precision_record.json"

# Learning Bot is being built in a sibling repo. Try a few published-record paths.
LEARNING_PATHS = (
    "docs/record.json",
    "docs/pick_trading.json",
    "docs/public_record.json",
    "data/pick_trading.json",
    "data/record.json",
)

URLS = {
    "kalshi-live": "https://nfm0984-png.github.io/precision-scanner/",
    "poly": "https://nfm0984-png.github.io/whale-scanner-kexg2auz/",
    "btc": "https://nfm0984-png.github.io/btc-paper-bot/?v=win1",
    "race": "https://nfm0984-png.github.io/scanner-paper-race/",
    "learning": "https://nfm0984-png.github.io/learning-bot/",
}


def _f(x, default=None):
    try:
        if x is None or x == "":
            return default
        return float(x)
    except (TypeError, ValueError):
        return default


def _i(x, default=0):
    try:
        return int(x or 0)
    except (TypeError, ValueError):
        return default


def win_rate(w, l):
    g = _i(w) + _i(l)
    if not g:
        return None
    return round(_i(w) / g * 100, 1)


def period_from_iso(s, prefix="since"):
    if not s:
        return None
    text = str(s)
    try:
        if "T" in text or text.endswith("Z"):
            dt = datetime.fromisoformat(text.replace("Z", "+00:00")).astimezone(PT)
            return "%s %s" % (prefix, dt.strftime("%b %-d, %Y"))
        if len(text) >= 10 and text[4] == "-":
            dt = datetime.fromisoformat(text[:10]).date()
            return "%s %s" % (prefix, dt.strftime("%b %-d, %Y"))
    except ValueError:
        pass
    return text if text.lower().startswith(prefix) else "%s %s" % (prefix, text)


def _short_date(s):
    if not s:
        return ""
    try:
        d = str(s)[:10]
        dt = datetime.fromisoformat(d).date()
        return dt.strftime("%b %-d")
    except ValueError:
        return str(s)


def pack_record(w=0, l=0, pending=0, pnl=None, unit=None, period=None, **extra):
    w, l, pending = _i(w), _i(l), _i(pending)
    out = {
        "w": w,
        "l": l,
        "pending": pending,
        "n": w + l + pending,
        "winRate": win_rate(w, l),
        "pnl": None if pnl is None else round(_f(pnl, 0), 2),
        "unit": unit,
        "period": period,
    }
    for k, v in extra.items():
        if v is not None:
            out[k] = v
    return out


def row(id_, group, name, record, *, url=None, status="live", note=None, subtitle=None, accent=None, updated_at=None):
    r = dict(record or {})
    return {
        "id": id_,
        "group": group,
        "name": name,
        "subtitle": subtitle,
        "url": url,
        "status": status,
        "note": note,
        "accent": accent,
        "updatedAt": updated_at,
        "w": r.get("w"),
        "l": r.get("l"),
        "pending": r.get("pending") or 0,
        "p": r.get("p") or 0,
        "n": r.get("n"),
        "winRate": r.get("winRate"),
        "pnl": r.get("pnl"),
        "unit": r.get("unit"),
        "period": r.get("period"),
        "equity": r.get("equity"),
        "secondary": r.get("secondary"),
    }


def _decrypt(obj, gate, pw):
    if not obj or not isinstance(obj, dict) or obj.get("enc") != 1:
        return obj
    if not pw or not gate:
        raise ValueError("encrypted and no key")
    if isinstance(pw, str):
        pw = pw.encode("utf-8")
    salt = bytes.fromhex(gate["salt"])
    if not secrets.compare_digest(hashlib.sha256(salt + b"\0" + pw).hexdigest(), gate.get("hash") or ""):
        raise ValueError("passcode does not match gate")
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    key = hashlib.pbkdf2_hmac("sha256", pw, salt, int(gate.get("iters") or 100000), dklen=32)
    plain = AESGCM(key).decrypt(
        base64.b64decode(obj["iv"]),
        base64.b64decode(obj["ct"]) + base64.b64decode(obj["tag"]),
        None,
    )
    return json.loads(plain.decode("utf-8"))


def _load(fetch, repo, path, timeout=25):
    if not fetch:
        return None
    try:
        return fetch(repo, path, timeout=timeout)
    except TypeError:
        try:
            return fetch(repo, path)
        except Exception:
            return None
    except Exception:
        return None


def _is_test_trade(t):
    if not isinstance(t, dict):
        return False
    if t.get("test") is True:
        return True
    lab = str(t.get("label") or t.get("kind") or "").strip().upper()
    return lab.startswith("TEST")


def live_bot_record(live_obj):
    """Settled non-TEST fills only. Returns a pack_record plus a TEST note if any test trades exist."""
    st = live_obj or {}
    trades = list(st.get("trades") or [])
    bot = [t for t in trades if not _is_test_trade(t)]
    tests = [t for t in trades if _is_test_trade(t)]
    settled = [t for t in bot if (t.get("status") or "") == "settled"]
    w = sum(1 for t in settled if (_f(t.get("pnl"), 0) or 0) > 0)
    l = sum(1 for t in settled if (_f(t.get("pnl"), 0) or 0) <= 0)
    pnl = round(sum(_f(t.get("pnl"), 0) or 0 for t in settled), 2)
    start = st.get("start_at_pt") or period_from_iso(st.get("start_at"))
    baseline = _f(st.get("start_balance"), 50) or 50
    period = start if (start or "").lower().startswith("since") else ("since " + start if start else "since Dec 3, 3:11 PM PT")
    if start and "PT" in str(start) and not str(start).lower().startswith("since"):
        period = "since " + str(start)
    rec = pack_record(
        w=w, l=l, pending=sum(1 for t in bot if (t.get("status") or "") in ("filled", "partial", "sent", "open")),
        pnl=pnl, unit="$%s baseline" % ("{:.0f}".format(baseline) if baseline == int(baseline) else "{:.2f}".format(baseline)),
        period=period, equity=round(baseline + pnl, 2),
    )
    rec["hasTest"] = bool(tests)
    # Standing note so the 22¢ test fill is never mixed into the bot record, even if it later appears in the ledger.
    rec["testNote"] = "A 22¢ test fill (−$0.23) is listed as TEST, not in this record."
    return rec


def paper_book_record(book, default_start="since Nov 29, 2026"):
    book = book or {}
    open_n = len(book.get("open_positions") or [])
    if not open_n and book.get("position"):
        open_n = 1
    start = book.get("created_at")
    rec = pack_record(
        w=book.get("wins"), l=book.get("losses"), pending=open_n,
        pnl=book.get("pnl") if book.get("pnl") is not None else book.get("net_pnl"),
        unit="$100 paper",
        period=period_from_iso(start) or default_start,
        equity=_f(book.get("equity")),
    )
    rec["shortName"] = book.get("short_name") or book.get("name")
    rec["retired"] = bool(book.get("retired"))
    rec["retiredNote"] = book.get("retired_note")
    rec["updatedAt"] = book.get("updated_at_pt")
    rec["winRate"] = _f(book.get("win_rate"), rec["winRate"])
    return rec


def _from_published_side(side, unit, period=None):
    allr = (side or {}).get("all") or {}
    off = ((side or {}).get("official") or {}).get("all") or {}
    rec = pack_record(
        w=allr.get("w"), l=allr.get("l"), pending=allr.get("pending"),
        pnl=allr.get("pnl"), unit=unit,
        period=period,
    )
    if off and (off.get("w") is not None or off.get("pnl") is not None):
        ofr = "%s–%s" % (_i(off.get("w")), _i(off.get("l")))
        wr = win_rate(off.get("w"), off.get("l"))
        wr_s = (" · %s%%" % wr) if wr is not None else ""
        rng = ""
        if off.get("from") and off.get("to"):
            a, b = _short_date(off["from"]), _short_date(off["to"])
            rng = " · %s–%s" % (a, b) if a and b else " · %s to %s" % (off["from"], off["to"])
        elif off.get("days"):
            rng = " · %s official days" % off["days"]
        rec["secondary"] = {
            "label": "Official scorecard",
            "w": off.get("w"), "l": off.get("l"), "pending": off.get("pending"),
            "pnl": off.get("pnl"),
            "unit": "flat $100" if (side or {}).get("official", {}).get("mult") == 100 else "flat $1",
            "text": "Official scorecard %s%s%s · %s" % (
                ofr, wr_s, rng,
                (("+$" if (off.get("pnl") or 0) >= 0 else "-$") + "{:.2f}".format(abs(off.get("pnl") or 0))) if off.get("pnl") is not None else "—",
            ),
        }
    rec["updatedAt"] = ((side or {}).get("official") or {}).get("updatedAt")
    return rec


def _learning_from_obj(obj):
    if not obj or not isinstance(obj, dict) or obj.get("enc") == 1:
        return None
    cand = None
    for key in ("pickTrading", "pick_trading", "paper", "record", "all", "summary"):
        v = obj.get(key)
        if isinstance(v, dict) and any(k in v for k in ("w", "wins", "pnl", "record")):
            cand = v
            break
    if cand is None and any(k in obj for k in ("w", "wins", "pnl")):
        cand = obj
    if not cand:
        return None
    if isinstance(cand.get("record"), dict):
        cand = cand["record"]
    w = cand.get("w", cand.get("wins"))
    l = cand.get("l", cand.get("losses"))
    if w is None and l is None and cand.get("pnl") is None:
        return None
    return pack_record(
        w=w, l=l, pending=cand.get("pending") or cand.get("open"),
        pnl=cand.get("pnl"),
        unit=cand.get("unit") or "paper",
        period=cand.get("period") or period_from_iso(cand.get("startedAt") or cand.get("started") or cand.get("start")),
    )


def _race_lane(sides, key, period):
    s = (sides or {}).get(key) or {}
    if isinstance(s.get("fresh"), dict):  # fresh start: trades opened at/after the cutoff only
        rec = s["fresh"]
        return pack_record(
            w=rec.get("w"), l=rec.get("l"), pending=_i(s.get("freshOpen")),
            pnl=rec.get("pnl"), unit="$100 paper race (bankroll not reset)", period=FRESH_PERIOD,
            p=rec.get("p") or rec.get("co") or 0,
        )
    rec = s.get("all") or s.get("record") or {}
    eq = ((s.get("portfolio") or {}).get("total") if isinstance(s.get("portfolio"), dict) else None)
    if eq is None:
        eq = s.get("equity")
    return pack_record(
        w=rec.get("w"), l=rec.get("l"), pending=_i(s.get("open")),
        pnl=rec.get("pnl"), unit="$100 paper race", period=period,
        equity=_f(eq), p=rec.get("p") or rec.get("co") or 0,
    )


def _prescreen_rows(learn_obj):
    """Main Kalshi / Polymarket rows: each feed's own Learning Bot pre-screening + paper results."""
    feeds = (learn_obj or {}).get("feeds") if isinstance(learn_obj, dict) else None
    out = []
    for fid, rid, name, accent in (("kalshi_scanner", "kalshi-prescreen", "Kalshi Scanner", "#047857"),
                                   ("polymarket_scanner", "poly-prescreen", "Polymarket Scanner", "#1D4ED8")):
        f = (feeds or {}).get(fid)
        if not isinstance(f, dict):
            out.append(row(rid, "scanners", name, pack_record(unit="$4 paper per passed pick", period=FRESH_PERIOD),
                           url=URLS["learning"], status="starting", accent=accent,
                           subtitle="Learning Bot pre-screen of this feed's picks",
                           note="Waiting for the Learning Bot's first pre-screening record."))
            continue
        rec = pack_record(w=f.get("w"), l=f.get("l"), pending=f.get("open"), pnl=f.get("pnl") or 0,
                          unit="$4 paper per passed pick", period=FRESH_PERIOD)
        top = f.get("topSkip") or {}
        txt = "%s screened · %s passed · %s skipped" % (_i(f.get("screened")), _i(f.get("passed")), _i(f.get("skipped")))
        if top.get("reason"):
            txt += " · top skip: %s (%s)" % (top["reason"], _i(top.get("n")))
        if f.get("misses"):
            txt += " · %s passed but no fill" % _i(f.get("misses"))
        rec["secondary"] = {"label": "Pre-screen", "text": txt, "screened": _i(f.get("screened")),
                            "passed": _i(f.get("passed")), "skipped": _i(f.get("skipped"))}
        out.append(row(rid, "scanners", name, rec, url=URLS["learning"], status="live", accent=accent,
                       subtitle="Learning Bot pre-screen · own feed only · rules v%s" % (f.get("version") or 1),
                       updated_at=(learn_obj or {}).get("generatedPt"),
                       note="Every pick this feed showed since 8:15 AM PT, screened by its own learner; passed picks are $4 paper trades."))
    return out


def build(now=None, fetch=None, sources=None, passcode=None, published=None, sides=None,
          started_at=None, race_no=None):
    """Build the all-records payload.

    `fetch(repo, path, timeout=...)` returns parsed JSON or raises / returns None.
    `sources` supplies already-loaded dicts for tests (no network):
      precision_record, btc_state, btc_live, btc_live_gate, learning, published, sides.
    `passcode` decrypts the BTC live ledger in memory only (same scanner passcode).
    """
    now = now or datetime.now(PT)
    if isinstance(now, (int, float)):
        now = datetime.fromtimestamp(int(now), PT)
    sources = sources or {}

    def load(repo_key, path, source_key=None, timeout=25):
        if source_key and source_key in sources:
            return sources.get(source_key)
        if path in sources:
            return sources.get(path)
        return _load(fetch, REPOS[repo_key], path, timeout=timeout)

    published = published or sources.get("published") or {}
    sides = sides or sources.get("sides") or {}
    race_period = None
    if started_at:
        race_period = started_at if str(started_at).lower().startswith("since") else "since " + str(started_at)
    else:
        race_period = "since Nov 29, 2026"

    rows = []

    # --- Learning Bot record (per feed): drives the main Kalshi / Polymarket rows ---
    learn_obj = sources.get("learning")
    if learn_obj is None and fetch:
        for path in LEARNING_PATHS:
            learn_obj = load("learning", path, timeout=15)
            if learn_obj:
                break
    rows.extend(_prescreen_rows(learn_obj))

    # --- Kalshi Scanner (live precision site) ---
    prec_side = published.get("precision") or {}
    prec_rec = None
    if prec_side.get("all"):
        started = prec_side.get("started") or "2026-11-30"
        prec_rec = _from_published_side(prec_side, "flat $1 at first-shown ask", FRESH_PERIOD)
    else:
        raw = load("precision", PRECISION_RECORD, "precision_record") or {}
        picks = list((raw.get("picks") or {}).values()) if isinstance(raw.get("picks"), dict) else (raw.get("picks") or [])
        picks = [p for p in picks if _after_fresh(p.get("firstTs"))]  # fresh start
        w = sum(1 for p in picks if (p.get("status") or "") == "win")
        l = sum(1 for p in picks if (p.get("status") or "") == "loss")
        pending = sum(1 for p in picks if (p.get("status") or "") in ("open", "pending"))
        pnl = 0.0
        pnl_n = 0
        first = None
        for p in picks:
            st = p.get("status")
            px = _f(p.get("price"))
            if st == "win" and px and 0 < px < 1:
                pnl += 1.0 / px - 1.0
                pnl_n += 1
            elif st == "loss":
                pnl -= 1.0
                pnl_n += 1
            ts = p.get("startTs")
            if ts and (first is None or int(ts) < first):
                first = int(ts)
        period = FRESH_PERIOD
        prec_rec = pack_record(w=w, l=l, pending=pending, pnl=round(pnl, 2) if pnl_n else None,
                               unit="flat $1 at first-shown ask", period=period)
        if raw.get("updatedAt"):
            prec_rec["updatedAt"] = raw.get("updatedAt")
    prec_rec.pop("secondary", None)
    rows.append(row(
        "kalshi-live", "scanners", "Kalshi Scanner · raw ledger", prec_rec,
        url=URLS["kalshi-live"], status="live",
        subtitle="Every pick the live site showed, flat $1",
        accent="#047857", updated_at=(prec_rec or {}).get("updatedAt"),
        note="From the Precision Scanner ledger (this is the live Kalshi Scanner).",
    ))

    # --- Polymarket Scanner ---
    poly_side = published.get("poly") or {}
    if poly_side.get("all") or (poly_side.get("official") or {}).get("all"):
        poly_rec = _from_published_side(
            poly_side, "flat $1 · all published unique contracts",
            FRESH_PERIOD,
        )
        updated = (poly_rec or {}).get("updatedAt") or ((poly_side.get("official") or {}).get("updatedAt"))
    else:
        poly_rec = pack_record(unit="flat $1", period=FRESH_PERIOD)
        updated = None
    poly_rec.pop("secondary", None)  # official scorecard is pre-reset history (shown separately, labeled)
    rows.append(row(
        "poly", "scanners", "Polymarket Scanner · raw ledger", poly_rec,
        url=URLS["poly"], status="live",
        subtitle="Every published unique contract, flat $1",
        accent="#1D4ED8", updated_at=updated,
    ))

    # --- Retired Kalshi Scanner ---
    k_side = published.get("kalshi") or {}
    if k_side.get("all"):
        k_rec = _from_published_side(
            k_side, "flat $1 · all published unique contracts",
            FRESH_PERIOD + " · site retired",
        )
        k_updated = (k_rec or {}).get("updatedAt")
    else:
        k_rec = pack_record(unit="flat $1", period=FRESH_PERIOD + " · site retired")
        k_updated = None
    k_rec.pop("secondary", None)
    rows.append(row(
        "kalshi-retired", "scanners", "Retired Kalshi Scanner", k_rec,
        url=None, status="retired",
        subtitle="Historical paper lane still grades",
        accent="#5B21B6", updated_at=k_updated,
        note="The live site is gone; this is the published-pick ledger the race still grades.",
    ))

    # --- Paper race lanes ---
    for key, name, accent, subtitle in (
        ("kalshi", "Paper race · Kalshi side", "#5B21B6", "Historical lane from the retired scanner"),
        ("poly", "Paper race · Polymarket side", "#1D4ED8", "Copies the Polymarket Scanner"),
        ("optimal", "Paper race · Optimal (test)", "#92400E", "Test lane · does not change the scanners"),
    ):
        rec = _race_lane(sides, key, race_period)
        status = "test" if key == "optimal" else "live"
        rows.append(row(
            "race-" + key, "race", name, rec,
            url=URLS["race"], status=status, subtitle=subtitle, accent=accent,
        ))

    # --- BTC paper V1 / V2 ---
    btc_state = load("btc", BTC_STATE, "btc_state", timeout=60) or {}
    race = btc_state.get("race") or {}
    for key, label, accent in (
        ("v2", "BTC bot · Paper V2", "#EA580C"),
        ("v1", "BTC bot · Paper V1", "#C2410C"),
    ):
        book = race.get(key) or sources.get("btc_" + key) or {}
        rec = paper_book_record(book)
        status = "retired" if rec.get("retired") else "live"
        note = rec.get("retiredNote") if rec.get("retired") else (book.get("badge") or rec.get("shortName"))
        period = rec.get("period")
        if rec.get("retired"):
            period = (period or "since Nov 29, 2026") + " · retired Dec 3, 2026"
        rec["period"] = (period or "since Nov 29, 2026") + " · " + BTC_NOTE
        rows.append(row(
            "btc-" + key, "btc", label, rec,
            url=URLS["btc"], status=status,
            subtitle=rec.get("shortName") or None,
            accent=accent, updated_at=rec.get("updatedAt"), note=note,
        ))

    # --- BTC Live (real money) ---
    live_rec = None
    live_status = "unavailable"
    live_note = "Live ledger could not be read this tick."
    live_obj = sources.get("btc_live")
    if live_obj is None:
        live_obj = load("btc", BTC_LIVE, timeout=30)
    gate = sources.get("btc_live_gate")
    if gate is None:
        gate = load("btc", BTC_LIVE_GATE, timeout=15)
    if isinstance(live_obj, dict):
        try:
            if live_obj.get("enc") == 1:
                live_obj = _decrypt(live_obj, gate, passcode)
            live_rec = live_bot_record(live_obj)
            live_status = "live-money"
            live_note = live_rec.get("testNote")
        except Exception:
            live_rec = pack_record(unit="$50 baseline", period="since Dec 3, 3:11 PM PT")
            live_status = "unavailable"
            live_note = "Live ledger could not be decrypted this tick."
    if live_rec is None:
        live_rec = pack_record(unit="$50 baseline", period="since Dec 3, 3:11 PM PT")
    live_rec["period"] = (live_rec.get("period") or "since Dec 3, 3:11 PM PT") + " · " + BTC_NOTE
    rows.append(row(
        "btc-live", "btc", "BTC bot · Live", live_rec,
        url=URLS["btc"], status=live_status,
        subtitle="Real money · $50 baseline",
        accent="#B45309", note=live_note,
        updated_at=(live_obj or {}).get("updated_at_pt") if isinstance(live_obj, dict) else None,
    ))

    # --- Learning Bot Pick Trading ---
    learn_rec = None
    if isinstance(learn_obj, dict) and isinstance(learn_obj.get("combined"), dict):
        c = learn_obj["combined"]
        learn_rec = pack_record(w=c.get("w"), l=c.get("l"), pending=c.get("open"), pnl=c.get("pnl") or 0,
                                unit="$4 paper per passed pick", period=FRESH_PERIOD)
        tr = learn_obj.get("trial") or {}
        if tr.get("endPt"):
            learn_rec["secondary"] = {"label": "Trial", "text": "Both feeds combined · 48h trial %s → %s · %s" % (
                tr.get("startPt") or "", tr.get("endPt"), tr.get("status") or "")}
    elif not (isinstance(learn_obj, dict) and learn_obj.get("feeds")):
        learn_rec = _learning_from_obj(learn_obj)
    if learn_rec:
        rows.append(row(
            "learning-pick-trading", "learning", "Learning Bot · Pick Trading", learn_rec,
            url=URLS["learning"], status="live",
            subtitle="Combined total of the two feed rows above (paper only, no Kalshi key)",
            accent="#6D28D9",
        ))
    else:
        rows.append(row(
            "learning-pick-trading", "learning", "Learning Bot · Pick Trading",
            pack_record(unit="paper", period=FRESH_PERIOD),
            url=None, status="starting",
            subtitle="Paper trades from both scanners",
            accent="#6D28D9",
            note="The site is being built. This row will fill in once it publishes a record.",
        ))

    groups = [
        {"id": "scanners", "label": "Scanners"},
        {"id": "race", "label": "Paper race · $100 lanes" + ((" · Race %s" % race_no) if race_no is not None else "")},
        {"id": "btc", "label": "BTC bot"},
        {"id": "learning", "label": "Learning Bot"},
    ]
    return {
        "updatedAt": now.astimezone(PT).strftime("%a %b %-d · %-I:%M %p PT"),
        "freshStart": {"ts": FRESH_START_TS, "pt": FRESH_START_PT, "text": BANNER, "note": BANNER_NOTE,
                       "btcNote": "Bitcoin bot rows: " + BTC_NOTE + "."},
        "note": "Each number is pulled on the scoreboard's regular 30-minute tick from that project's published record. Kalshi Scanner and Polymarket Scanner (top rows) are each feed's own Learning Bot pre-screen and paper results; the raw ledgers are listed below them. BTC Live is a summary only (record and realized P&L). TEST fills are not in that record.",
        "groups": groups,
        "rows": rows,
    }


def public_review(board):
    """Plain daily-review snippet: summaries only, no ledgers."""
    if not board:
        return {}

    def clean(r):
        return {k: r.get(k) for k in (
            "id", "group", "name", "subtitle", "status", "w", "l", "pending", "n",
            "winRate", "pnl", "unit", "period", "equity", "note",
        )}

    return {
        "updatedAt": board.get("updatedAt"),
        "freshStart": board.get("freshStart"),
        "note": board.get("note"),
        "rows": [clean(r) for r in (board.get("rows") or [])],
    }
