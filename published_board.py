#!/usr/bin/env python3
"""Display-only ledger of every pick the two scanners publish.

Graded at flat $1 at the first-shown Kalshi price (same unit formula as the
official scorecards; Polymarket's public card is that unit × $100). Collected
on each paper-race tick from public scorecard.json, scanner_record.json, and
history.json. Does not change race funding, cash-out rules, or scanner pick logic.
"""
from __future__ import annotations

import re
from collections import defaultdict
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

PT = ZoneInfo("America/Los_Angeles")
from fresh_start import FRESH_START_TS, FRESH_START_PT, after as _after_fresh
PX_MIN, PX_MAX = 0.03, 0.97
WORK_N = 8  # all-time highlight minimum
WORK_N_WEEK = 5
CAPPER_TOP = 8

REPOS = {
    "kalshi": "nfm0984-png/kalshi-scanner",
    "poly": "nfm0984-png/whale-scanner-kexg2auz",
    "precision": "nfm0984-png/precision-scanner",
}
PRECISION_RECORD = "data/precision_record.json"
PRECISION_LANE_TAB = {
    "k-combo": "Kalshi combos", "k-soccer": "Kalshi soccer", "p-proven": "Proven whale $500+",
    "p-dog": "Whale underdogs <40¢", "p-soccer": "Whale soccer", "p-one": "Single proven whale",
}

# Official daily cards started mid-late November; all-time published uses the ledgers.
KALSHI_RECORD = "data/scanner_record.json"
KALSHI_SCORECARD = "scorecard.json"
POLY_HISTORY = "scanner/history.json"
POLY_SCORECARD = "scorecard.json"

TIER_TAB = {
    "top": "Top 20",
    "fun": "Fun",
    "poly": "Polymarket-only",
    "glue": "Glue",
    "biggest": "Biggest bets",
    "longshots": "Longshots",
    "props": "Player props",
    "hot": "Golden Picks",
    "golden": "Golden Picks",
    "elite": "Ranked",
    "ranked": "Ranked",
    "coming": "Coming Up",
    "double": "Best Double",
    "alerts": "Alerts",
    "soccer": "Soccer",
    "pe": "Politics & Econ",
    "combo": "Combos",
}

# First matching KX series prefix (longest first). Display-only sport labels.
_KX_SPORT = (
    ("KXNCAAFB", "NCAAF"), ("KXNCAAMB", "NCAAB"), ("KXNCAAF", "NCAAF"), ("KXNCAAB", "NCAAB"),
    ("KXBUNDESLIGA", "Soccer"), ("KXLALIGA", "Soccer"), ("KXSERIEA", "Soccer"),
    ("KXLIGUE1", "Soccer"), ("KXEREDIVISIE", "Soccer"), ("KXAFCCL", "Soccer"),
    ("KXNWSL", "Soccer"), ("KXUCL", "Soccer"), ("KXUEL", "Soccer"), ("KXEPL", "Soccer"),
    ("KXMLS", "Soccer"), ("KXEFL", "Soccer"), ("KXWSL", "Soccer"),
    ("KXNFL", "NFL"), ("KXNBA", "NBA"), ("KXNHL", "NHL"), ("KXMLB", "MLB"),
    ("KXCFB", "NCAAF"), ("KXCBB", "NCAAB"), ("KXATP", "Tennis"), ("KXWTA", "Tennis"),
    ("KXITF", "Tennis"), ("KXTENNIS", "Tennis"), ("KXUFC", "MMA"), ("KXMMA", "MMA"),
    ("KXBOXING", "MMA"), ("KXCRICKET", "Cricket"), ("KXGOLF", "Golf"),
    ("KXMLS", "Soccer"),
)

_SOCCER_RE = re.compile(
    r"EPL|UCL|UEL|MLS|SERIE|LALIGA|\bLIGA\b|BUNDES|LIGUE|SOCCER|NWSL|WSL|AFCCL|"
    r"EFL|EREDI|LIGAMX|SAUDI|WORLD.?CUP|\bEURO\b|COPA|CHAMPIONS|PREMIER|"
    r"BRIGHTON|ARSENAL|CHELSEA|LIVERPOOL|EVERTON|FULHAM|WEST HAM|NEWCASTLE|"
    r"MANCHESTER|TOTTENHAM|REAL MADRID|BARCELONA|BAYERN|DORTMUND|PSG|"
    r"INTER MILAN|AC MILAN|JUVENTUS|ATLETICO|AJAX|BENFICA|PORTO|NAPOLI|"
    r"AFC |FC\b|UNITED|WANDERERS|ALBION",
    re.I,
)
START_RE = re.compile(
    r"(?:^[A-Za-z]{3} )?([A-Za-z]{3}) (\d{1,2}),? (?:(\d{4}),? )?(\d{1,2}):(\d{2})\s*(AM|PM)",
    re.I,
)
ISO_RE = re.compile(r"^(\d{4})-(\d{2})-(\d{2})")
MONTHS = {m: i for i, m in enumerate("Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split(), 1)}


def fnum(x, default=None):
    try:
        if x is None or x == "":
            return default
        return float(x)
    except (TypeError, ValueError):
        return default


def usable_price(px):
    p = fnum(px)
    return p is not None and PX_MIN <= p <= PX_MAX


def flat1_pnl(result, px, drop_priced_out=False):
    """Flat $1 stake at the first-shown Kalshi price. Win = 1/px - 1, loss = -1."""
    res = _result(result)
    if res not in ("W", "L"):
        return None
    p = fnum(px)
    if p is None or not (0 < p < 1):
        return None
    if drop_priced_out and not usable_price(p):
        return None
    return round((1.0 / p - 1.0) if res == "W" else -1.0, 4)


def _result(v):
    s = (v or "").strip().lower()
    if s in ("w", "win"):
        return "W"
    if s in ("l", "loss", "missed"):
        return "L"
    if s in ("p", "push"):
        return "P"
    if s in ("pending", "open"):
        return "pending"
    return ""


def parse_start(s, year_hint=None):
    if s is None or s == "":
        return None
    if isinstance(s, (int, float)) and s > 1e9:
        return datetime.fromtimestamp(int(s), PT)
    if not isinstance(s, str):
        return None
    t = s.strip()
    m = ISO_RE.match(t)
    if m:
        try:
            return datetime(int(m.group(1)), int(m.group(2)), int(m.group(3)), tzinfo=PT)
        except ValueError:
            return None
    m = START_RE.search(t)
    if not m:
        return None
    mon, day, year_s, hour, minute, ampm = m.group(1).title(), int(m.group(2)), m.group(3), int(m.group(4)), int(m.group(5)), m.group(6).upper()
    mo = MONTHS.get(mon)
    if not mo:
        return None
    if hour == 12:
        hour = 0 if ampm == "AM" else 12
    elif ampm == "PM":
        hour += 12
    year = int(year_s) if year_s else int(year_hint or datetime.now(PT).year)
    try:
        return datetime(year, mo, day, hour, minute, tzinfo=PT)
    except ValueError:
        return None


def sport_of(league=None, ticker=None, text=None):
    lg = (league or "").strip()
    if lg:
        u = lg.upper()
        if u in ("CFB", "NCAAF", "NCAAFB"):
            return "NCAAF"
        if u in ("CBB", "NCAAB", "NCAAMB"):
            return "NCAAB"
        if u in ("ATP", "WTA", "ITF", "TENNIS"):
            return "Tennis"
        if u in ("UFC", "MMA", "BOXING"):
            return "MMA"
        if u in ("EPL", "UCL", "UEL", "MLS", "LAL", "SOCCER", "SERIE", "NWSL", "WSL"):
            return "Soccer"
        if lg in ("NBA", "NFL", "NHL", "MLB", "NCAAF", "NCAAB", "Tennis", "Soccer", "Cricket", "Golf", "MMA"):
            return lg
        if is_soccer(lg, ticker, text):
            return "Soccer"
        if lg not in ("Sports", "Combo", "Other", ""):
            return lg
    tk = (ticker or "").upper()
    for pref, sport in _KX_SPORT:
        if tk.startswith(pref):
            return sport
    if is_soccer(lg, ticker, text):
        return "Soccer"
    blob = " ".join(x for x in (lg, ticker, text) if x)
    if re.search(r"\bNFL\b|THURSDAY NIGHT|SUNDAY NIGHT|MONDAY NIGHT", blob, re.I):
        return "NFL"
    if re.search(r"\bNBA\b", blob, re.I):
        return "NBA"
    if re.search(r"\bNHL\b", blob, re.I):
        return "NHL"
    if re.search(r"\bMLB\b", blob, re.I):
        return "MLB"
    if re.search(r"NCAAF|COLLEGE FOOTBALL|\bCFB\b", blob, re.I):
        return "NCAAF"
    if re.search(r"NCAAB|COLLEGE BASKETBALL|\bCBB\b", blob, re.I):
        return "NCAAB"
    if re.search(r"ATP|WTA|\bTENNIS\b", blob, re.I):
        return "Tennis"
    if re.search(r"UFC|\bMMA\b", blob, re.I):
        return "MMA"
    return "Other"


def is_soccer(league=None, ticker=None, text=None):
    u = (league or "").upper()
    if u in ("EPL", "UCL", "UEL", "MLS", "LAL", "SOCCER", "SERIE", "NWSL", "WSL"):
        return True
    tk = (ticker or "").upper()
    if re.match(r"^KX(EPL|UCL|UEL|MLS|LALIGA|SERIEA|BUNDESLIGA|LIGUE1|AFCCL|NWSL|WSL|EFL|EREDIVISIE)", tk):
        return True
    blob = " ".join(x for x in (league, ticker, text) if x)
    return bool(blob and _SOCCER_RE.search(blob))


def band_of(px):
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


def agree_bucket(n):
    try:
        n = int(n or 1)
    except (TypeError, ValueError):
        n = 1
    if n >= 4:
        return "4+ agree"
    if n == 3:
        return "3 agree"
    if n == 2:
        return "2 agree"
    return "Single capper"


def verdict(row, min_n=WORK_N):
    """working / not-working / thin. PnL at flat $1 is the judge; thin samples stay unmarked."""
    n = int(row.get("n") or 0)
    graded = int(row.get("w") or 0) + int(row.get("l") or 0)
    if graded < min_n and n < min_n:
        return "thin"
    pnl = row.get("pnl")
    if pnl is None:
        return "thin"
    if pnl > 0.005:
        return "working"
    if pnl < -0.005:
        return "not-working"
    return "mixed"


def rec_of(picks, min_n=WORK_N):
    w = l = pending = 0
    pnl = 0.0
    pnl_n = 0
    staked = 0.0
    for p in picks:
        res = p.get("result")
        if res == "W":
            w += 1
        elif res == "L":
            l += 1
        elif res == "pending":
            pending += 1
        u = p.get("pnl")
        if isinstance(u, (int, float)):
            pnl += u
            pnl_n += 1
            staked += 1.0  # flat $1 stake on each graded priced pick
    n = w + l + pending
    out = {
        "n": n, "w": w, "l": l, "pending": pending,
        "pnl": round(pnl, 2) if pnl_n else None,
        "staked": round(staked, 2),
        "roi": round(pnl / staked * 100, 1) if staked else None,
    }
    out["verdict"] = verdict(out, min_n)
    return out


def _split(picks, keyf, min_n=WORK_N, limit=None, sort="n", multi=False):
    bags = defaultdict(list)
    for p in picks:
        keys = keyf(p)
        if not multi:
            keys = [keys]
        for k in keys:
            if k is None or k == "":
                continue
            bags[k].append(p)
    rows = []
    for k, rows_p in bags.items():
        r = rec_of(rows_p, min_n)
        r["label"] = k
        rows.append(r)
    if sort == "pnl":
        rows.sort(key=lambda r: (r.get("pnl") is None, -(r.get("pnl") or 0), -r["n"]))
    else:
        rows.sort(key=lambda r: (-r["n"], r.get("pnl") is None, -(r.get("pnl") or 0)))
    if limit:
        rows = rows[:limit]
    return rows


def official_windows(card, today):
    """Today / Yesterday / Week / All-time from a public scorecard.json (official units)."""
    hist = list((card or {}).get("history") or [])
    by = {h.get("date"): h for h in hist if h.get("date")}
    # If the live card's date isn't in history yet, include it.
    d = (card or {}).get("date")
    if d and d not in by:
        by[d] = {k: (card or {}).get(k) for k in ("date", "label", "w", "l", "pending", "pnl", "n")}
    yday = (today - timedelta(days=1)).isoformat()
    today_s = today.isoformat()
    week_dates = [(today - timedelta(days=i)).isoformat() for i in range(0, 7)]

    def pack(row, official_mult=1):
        if not row:
            return None
        w, l = int(row.get("w") or 0), int(row.get("l") or 0)
        pending = int(row.get("pending") or 0)
        n = int(row.get("n") or (w + l + pending))
        pnl = row.get("pnl")
        return {
            "date": row.get("date"), "label": row.get("label") or row.get("date"),
            "w": w, "l": l, "pending": pending, "n": n,
            "pnl": None if pnl is None else round(float(pnl), 2),
            "pnl1": None if pnl is None else round(float(pnl) / official_mult, 2),
            "roi": None if pnl is None or not (w + l) else round(float(pnl) / official_mult / (w + l) * 100, 1),
        }

    def sum_rows(dates, official_mult=1):
        rows = [by[d] for d in dates if d in by]
        if not rows:
            return None
        w = sum(int(r.get("w") or 0) for r in rows)
        l = sum(int(r.get("l") or 0) for r in rows)
        pending = sum(int(r.get("pending") or 0) for r in rows)
        pnls = [float(r["pnl"]) for r in rows if r.get("pnl") is not None]
        n = sum(int(r.get("n") or ((r.get("w") or 0) + (r.get("l") or 0) + (r.get("pending") or 0))) for r in rows)
        pnl = round(sum(pnls), 2) if pnls else None
        return {
            "from": rows[-1].get("date") if rows else None,
            "to": rows[0].get("date") if rows else None,
            "days": len(rows), "w": w, "l": l, "pending": pending, "n": n,
            "pnl": pnl,
            "pnl1": None if pnl is None else round(pnl / official_mult, 2),
            "roi": None if pnl is None or not (w + l) else round(pnl / official_mult / (w + l) * 100, 1),
        }

    return {
        "today": pack(by.get(today_s)),
        "yesterday": pack(by.get(yday)),
        "week": sum_rows(week_dates),
        "all": sum_rows(sorted(by.keys(), reverse=True)),
        "latest": pack(by.get(d) if d else (hist[-1] if hist else None)),
        "history": [{"date": h.get("date"), "label": h.get("label"), "w": h.get("w") or 0, "l": h.get("l") or 0,
                     "pending": h.get("pending") or 0, "pnl": h.get("pnl"), "n": h.get("n")}
                    for h in sorted(hist, key=lambda x: x.get("date") or "")],
        "updatedAt": (card or {}).get("updatedAt"),
        "pnlNote": (card or {}).get("pnlNote"),
        "breakdown": (card or {}).get("breakdown") or [],
    }


def _norm_kalshi(row):
    st = row.get("startTs") or 0
    dt = datetime.fromtimestamp(int(st), PT).date().isoformat() if st else None
    status = row.get("status") or "open"
    res = "W" if status == "win" else ("L" if status == "loss" else "pending")
    px = fnum(row.get("price"))
    text = " ".join(x for x in (row.get("label"), row.get("game"), row.get("league"), row.get("ticker")) if x)
    sport = sport_of(row.get("league"), row.get("ticker"), text)
    tabs = ["Published (Coming Up / Ranked)"]  # same $1,000+ pool on both tabs
    if is_soccer(row.get("league"), row.get("ticker"), text) or sport == "Soccer":
        tabs.append("Soccer")
    if row.get("combo"):
        tabs.append("Combos")
    return {
        "side": "kalshi",
        "date": dt,
        "result": res,
        "price": px,
        "pnl": flat1_pnl(res, px, drop_priced_out=False) if res in ("W", "L") else None,
        "combo": bool(row.get("combo")),
        "sport": sport,
        "tabs": tabs,
        "agree": 1,  # filled after capper collapse
        "capper": (row.get("capper") or "").strip(),
        "band": band_of(px) if px is not None else "?",
        "ticker": (row.get("ticker") or "").upper(),
        "sideBet": (row.get("side") or "").upper(),
        "startTs": int(st) if st else None,
        "firstTs": int(row["firstTs"]) if row.get("firstTs") else None,
        "key": "%s|%s|%s" % (dt or "", (row.get("ticker") or "").upper(), (row.get("side") or "").upper()),
    }


def _norm_precision(row):
    """Precision Scanner ledger row (no capper names). Same flat $1 at the first-shown Kalshi ask."""
    st = row.get("startTs") or 0
    dt = datetime.fromtimestamp(int(st), PT).date().isoformat() if st else None
    status = row.get("status") or "open"
    res = "W" if status == "win" else ("L" if status == "loss" else ("P" if status == "void" else "pending"))
    px = fnum(row.get("price"))
    text = " ".join(x for x in (row.get("label"), row.get("game"), row.get("league"), row.get("ticker")) if x)
    sport = "Soccer" if (row.get("sport") == "Soccer" or is_soccer(row.get("league"), row.get("ticker"), text)) else (
        "Combo" if row.get("combo") else sport_of(row.get("league"), row.get("ticker"), text))
    tabs = [PRECISION_LANE_TAB.get(row.get("lane"), row.get("lane") or "Other")]
    if sport == "Soccer":
        tabs.append("Soccer")
    if row.get("combo"):
        tabs.append("Combos")
    return {
        "side": "precision", "date": dt, "result": res, "price": px,
        "pnl": flat1_pnl(res, px, drop_priced_out=False) if res in ("W", "L") else None,
        "combo": bool(row.get("combo")), "sport": sport, "tabs": tabs, "agree": int(row.get("agree") or 1),
        "capper": "", "band": band_of(px) if px is not None else "?", "ticker": (row.get("ticker") or "").upper(),
        "sideBet": (row.get("side") or "").upper(), "startTs": int(st) if st else None,
        "firstTs": int(row["firstTs"]) if row.get("firstTs") else None,
        "key": "%s|%s|%s" % (dt or "", (row.get("ticker") or "").upper(), (row.get("side") or "").upper()),
        "verdict": row.get("verdict"),
    }


def _poly_skip(row):
    kal = (row.get("kalshi") or "")
    if kal.lower().startswith("polymarket only") and row.get("kprice") is None:
        return True
    px = fnum(row.get("kprice") if row.get("kprice") is not None else row.get("price"))
    if usable_price(px) is False and isinstance(px, (int, float)):
        # priced-out: official card drops these entirely
        return True
    return False


def _norm_poly(row, year_hint):
    if _poly_skip(row):
        return None
    st = parse_start(row.get("start") or "", year_hint)
    dt = st.date().isoformat() if st else None
    raw = row.get("result")
    if raw in ("W", "WIN", "win"):
        res = "W"
    elif raw in ("L", "LOSS", "loss", "MISSED", "missed"):
        res = "L"
    elif raw in ("P", "PUSH", "push"):
        res = "P"
    else:
        res = "pending"
    px = fnum(row.get("kprice") if row.get("kprice") is not None else row.get("price"))
    text = " ".join(x for x in (row.get("label"), row.get("q"), row.get("kalshi")) if x)
    sport = sport_of(None, row.get("ticker") or row.get("kalshi"), text)
    tier = (row.get("tier") or "").strip().lower()
    tab = TIER_TAB.get(tier) or (tier.title() if tier else "Other")
    tabs = [tab]
    if is_soccer(None, row.get("ticker") or row.get("kalshi"), text) or sport == "Soccer":
        tabs.append("Soccer")
    if row.get("combo") or tier == "combo" or "combo" in (row.get("kalshi") or "").lower():
        tabs.append("Combos")
    agree = int(row.get("whales") or row.get("agree") or 1)
    capper = (row.get("capper") or "").strip()
    ticker = (row.get("ticker") or "").strip()
    if not ticker.upper().startswith("KX"):
        tok = ((row.get("kalshi") or "").split() or [""])[0]
        ticker = tok if tok.upper().startswith("KX") else ticker
    label = row.get("label") or row.get("q") or ""
    return {
        "side": "poly",
        "date": dt,
        "result": res,
        "price": px,
        "pnl": flat1_pnl(res, px, drop_priced_out=True) if res in ("W", "L") else None,
        "combo": "Combos" in tabs,
        "sport": sport,
        "tabs": tabs,
        "agree": agree,
        "capper": capper,
        "band": band_of(px) if px is not None else "?",
        "ticker": ticker.upper(),
        "sideBet": (row.get("side") or row.get("yesNo") or "").upper(),
        "startTs": int(st.timestamp()) if st else None,
        "firstTs": int(row["first_seen"]) if row.get("first_seen") else None,
        "key": "%s|%s|%s|%s" % (dt or "", ticker.upper() or label[:80], (row.get("side") or "").upper(), agree),
        "label": label[:80],
    }


def _dedupe(picks):
    """Unique contracts (official scorecard style). Keeps max agree and first capper list."""
    groups, order = {}, []
    for p in picks:
        k = "%s|%s|%s" % (p.get("date") or "", p.get("ticker") or p.get("label") or "", p.get("sideBet") or "")
        if k not in groups:
            groups[k] = []
            order.append(k)
        groups[k].append(p)
    out = []
    for k in order:
        rows = groups[k]
        proto = dict(rows[0])
        names = []
        for r in rows:
            n = r.get("capper") or ""
            if n and n not in names:
                names.append(n)
        agree = max([r.get("agree") or 1 for r in rows] + [len(names) or 1, len(rows)])
        proto["agree"] = agree
        proto["cappers"] = names
        results = [r.get("result") for r in rows]
        if "W" in results and "L" not in results:
            proto["result"] = "W"
        elif "L" in results and "W" not in results:
            proto["result"] = "L"
        drop = proto.get("side") == "poly"
        proto["pnl"] = flat1_pnl(proto["result"], proto.get("price"), drop_priced_out=drop) if proto["result"] in ("W", "L") else None
        # union tabs
        tabs = []
        for r in rows:
            for t in r.get("tabs") or []:
                if t not in tabs:
                    tabs.append(t)
        proto["tabs"] = tabs
        out.append(proto)
    return out


def _daily(picks, today, days=7):
    dates = [(today - timedelta(days=i)).isoformat() for i in range(days)]
    out = []
    for d in reversed(dates):
        r = rec_of([p for p in picks if p.get("date") == d], min_n=3)
        r["date"] = d
        out.append(r)
    return out


def _capper_rows(picks, min_n=WORK_N):
    # Per-capper, a shared contract can count more than once.
    named = [p for p in picks if p.get("capper")]
    rows = _split(named, lambda p: p["capper"], min_n=min_n, sort="pnl")
    carriers = [r for r in rows if r["verdict"] == "working"][:CAPPER_TOP]
    drags = [r for r in rows if r["verdict"] == "not-working"]
    drags.sort(key=lambda r: (r.get("pnl") or 0, -r["n"]))
    return {"carriers": carriers, "drags": drags[:CAPPER_TOP], "named": len(named), "unnamed": len(picks) - len(named)}


def side_report(uniq, raw, today, official, name, official_mult):
    all_rec = rec_of(uniq, WORK_N)
    today_p = [p for p in uniq if p.get("date") == today.isoformat()]
    yday = (today - timedelta(days=1)).isoformat()
    yday_p = [p for p in uniq if p.get("date") == yday]
    week_dates = {(today - timedelta(days=i)).isoformat() for i in range(0, 7)}
    week_p = [p for p in uniq if p.get("date") in week_dates]
    off = official_windows(official, today)
    # official_windows used official $; patch multiplier
    for key in ("today", "yesterday", "week", "all", "latest"):
        row = off.get(key)
        if not row:
            continue
        if official_mult != 1 and row.get("pnl") is not None:
            row["pnl1"] = round(row["pnl"] / official_mult, 2)
            wl = (row.get("w") or 0) + (row.get("l") or 0)
            row["roi"] = round(row["pnl1"] / wl * 100, 1) if wl else None
        elif row.get("pnl") is not None:
            row["pnl1"] = row["pnl"]
    off["mult"] = official_mult
    # tab breakdown: a soccer pick also lives on Coming Up / Ranked — that's intended
    by_tab = _split(uniq, lambda p: [t for t in (p.get("tabs") or ["Other"]) if t != "Combos"] or ["Other"], min_n=WORK_N, multi=True)
    # Also explicit Soccer filter (may overlap)
    soccer = rec_of([p for p in uniq if "Soccer" in (p.get("tabs") or []) or p.get("sport") == "Soccer"], WORK_N)
    soccer["label"] = "Soccer"
    # Prepend Soccer as its own filter row if not already first-tab
    tab_labels = {r["label"] for r in by_tab}
    if soccer["n"] and "Soccer" not in tab_labels:
        by_tab.append(soccer)
        by_tab.sort(key=lambda r: (-r["n"], r.get("pnl") is None, -(r.get("pnl") or 0)))

    caps = _capper_rows(raw, WORK_N)  # undeduped per capper
    trend = _daily(uniq, today, 7)
    # streak on unique graded, newest first
    graded = [p for p in uniq if p.get("result") in ("W", "L")]
    graded.sort(key=lambda p: p.get("startTs") or 0, reverse=True)
    streak_n, streak_r = 0, None
    for p in graded:
        if streak_r is None:
            streak_r = p["result"]
            streak_n = 1
        elif p["result"] == streak_r:
            streak_n += 1
        else:
            break
    GENERIC = {"Other", "Published (Coming Up / Ranked)", "Coming Up", "Ranked", "Single capper", "?"}
    pool = by_tab + _split(uniq, lambda p: p.get("sport") or "Other") + _split(uniq, lambda p: p.get("band") or "?") + _split(uniq, lambda p: agree_bucket(p.get("agree"))) + _split(uniq, lambda p: "Combos" if p.get("combo") else "Singles")
    working = [r for r in pool if r["verdict"] == "working" and r.get("label") not in GENERIC]
    notw = [r for r in pool if r["verdict"] == "not-working" and r.get("label") not in GENERIC]
    # unique labels for headlines
    def uniq_rows(rows):
        seen, out = set(), []
        for r in rows:
            k = r.get("label")
            if k in seen:
                continue
            seen.add(k)
            out.append(r)
        return out

    return {
        "name": name,
        "all": all_rec,
        "today": rec_of(today_p, 3),
        "yesterday": rec_of(yday_p, 3),
        "week": rec_of(week_p, WORK_N_WEEK),
        "byTab": by_tab,
        "bySport": _split(uniq, lambda p: p.get("sport") or "Other", min_n=WORK_N),
        "byBand": _split(uniq, lambda p: p.get("band") or "?", min_n=WORK_N),
        "byAgree": _split(uniq, lambda p: agree_bucket(p.get("agree")), min_n=WORK_N),
        "byKind": _split(uniq, lambda p: "Combos" if p.get("combo") else "Singles", min_n=WORK_N),
        "cappers": caps,
        "trend": trend,
        "streak": {"result": streak_r, "n": streak_n} if streak_r else {"result": None, "n": 0},
        "official": off,
        "working": uniq_rows(sorted(working, key=lambda r: -(r.get("pnl") or 0)))[:8],
        "notWorking": uniq_rows(sorted(notw, key=lambda r: (r.get("pnl") or 0)))[:8],
        "counts": {"raw": len(raw), "unique": len(uniq), "graded": all_rec["w"] + all_rec["l"], "pending": all_rec["pending"]},
        "unit": "Flat $1 at the first-shown Kalshi price",
    }


def build(now=None, fetch=None, sources=None):
    """Build the published-picks scoreboard. `fetch(repo, path)` returns parsed JSON.
    `sources` can supply already-loaded dicts for tests: kalshi_record, kalshi_card, poly_history, poly_card.
    """
    now = now or datetime.now(PT)
    if isinstance(now, (int, float)):
        now = datetime.fromtimestamp(int(now), PT)
    today = now.astimezone(PT).date()
    year_hint = today.year

    def load(side, path, default=None, timeout=25):
        if sources and path in (sources or {}):
            return sources[path]
        if not fetch:
            return default or {}
        try:
            return fetch(REPOS[side], path, timeout=timeout) or {}
        except Exception:
            return default or {}

    k_rec = load("kalshi", KALSHI_RECORD) if not sources else (sources.get("kalshi_record") or {})
    k_card = load("kalshi", KALSHI_SCORECARD) if not sources else (sources.get("kalshi_card") or {})
    p_hist = load("poly", POLY_HISTORY, timeout=60) if not sources else (sources.get("poly_history") or {})
    p_card = load("poly", POLY_SCORECARD) if not sources else (sources.get("poly_card") or {})
    x_rec = load("precision", PRECISION_RECORD) if not sources else (sources.get("precision_record") or {})

    # Fresh start: only picks the scanner first showed at/after 8:15 AM PT Dec 4 count.
    def fresh(rows):
        return [p for p in rows if p and _after_fresh(p.get("firstTs"))]

    k_raw = [_norm_kalshi(r) for r in (k_rec.get("picks") or {}).values()]
    k_raw = fresh(k_raw)
    k_uniq = _dedupe(k_raw)

    raw_poly = p_hist.get("picks") or {}
    if isinstance(raw_poly, dict):
        raw_poly = list(raw_poly.values())
    p_raw = []
    for r in raw_poly:
        n = _norm_poly(r, year_hint)
        if n:
            p_raw.append(n)
    p_raw = fresh(p_raw)
    p_uniq = _dedupe(p_raw)

    kalshi = side_report(k_uniq, k_raw, today, k_card, "Kalshi Scanner", 1)
    poly = side_report(p_uniq, p_raw, today, p_card, "Polymarket Scanner", 100)
    x_raw = [_norm_precision(r) for r in (x_rec.get("picks") or {}).values()]
    x_raw = fresh(x_raw)
    x_uniq = _dedupe(x_raw)
    precision = side_report(x_uniq, x_raw, today, {}, "Precision Scanner", 1)
    precision["byVerdict"] = _split(x_uniq, lambda p: p.get("verdict") or "?", min_n=WORK_N)
    precision["started"] = min([p["date"] for p in x_uniq if p.get("date")] or [None]) if x_uniq else None
    # Precision only exists since Nov 30, so the fair comparison is ROI per graded pick, not total P&L.
    roi_board = []
    for nm, side in (("Kalshi Scanner", kalshi), ("Polymarket Scanner", poly), ("Precision Scanner", precision)):
        a = side.get("all") or {}
        roi_board.append({"name": nm, "w": a.get("w"), "l": a.get("l"), "graded": (a.get("w") or 0) + (a.get("l") or 0),
                          "pnl": a.get("pnl"), "roi": a.get("roi"), "verdict": a.get("verdict")})
    ranked = sorted([r for r in roi_board if r["graded"] >= 10 and r["roi"] is not None], key=lambda r: -r["roi"])
    precise_leader = ranked[0]["name"] if ranked else None

    # Headline comparison at flat $1 (published unique contracts)
    k_pnl, p_pnl = kalshi["all"].get("pnl"), poly["all"].get("pnl")
    if k_pnl is None and p_pnl is None:
        pub_leader = "Tied"
        pub_gap = 0
    elif k_pnl is None:
        pub_leader = "Polymarket Scanner"
        pub_gap = p_pnl
    elif p_pnl is None:
        pub_leader = "Kalshi Scanner"
        pub_gap = k_pnl
    elif abs(k_pnl - p_pnl) < 0.005:
        pub_leader = "Tied"
        pub_gap = 0
    elif k_pnl > p_pnl:
        pub_leader = "Kalshi Scanner"
        pub_gap = round(k_pnl - p_pnl, 2)
    else:
        pub_leader = "Polymarket Scanner"
        pub_gap = round(p_pnl - k_pnl, 2)

    return {
        "freshStartTs": FRESH_START_TS, "freshStartPt": FRESH_START_PT,
        "updatedAt": now.astimezone(PT).strftime("%a %b %-d · %-I:%M %p PT"),
        "note": "Fresh start: only picks first shown at or after Fri Dec 4, 8:15 AM PT count. Every unique contract the scanners published, graded at flat $1 at the first-shown Kalshi price. Does not change which picks the scanners show or how the paper race bets. Official Polymarket daily cards use the same units × $100; the official row keeps those published dollars and also shows the $1 equivalent. Coming Up and Ranked share the same Kalshi published pool. Polymarket history is tagged with the scan list at the time (Top 20, Fun, and the older lists). Capper rows can count a shared pick more than once.",
        "unit": "flat $1",
        "leader": pub_leader,
        "gap": pub_gap,
        "kalshi": kalshi,
        "poly": poly,
        "precision": precision,
        "roiBoard": roi_board,
        "mostPrecise": precise_leader,
    }


def public_review(board):
    """daily_review snippet: no capper names."""
    if not board:
        return {}

    def strip_side(s):
        if not s:
            return {}
        return {k: s[k] for k in s if k != "cappers"}

    def clean(s):
        out = {k: s.get(k) for k in ("name", "all", "today", "yesterday", "week", "byTab", "bySport", "byBand", "byAgree", "byKind", "trend", "streak", "working", "notWorking", "counts", "unit")}
        off = dict(s.get("official") or {})
        off.pop("breakdown", None)
        out["official"] = off
        return out

    return {
        "note": board.get("note"),
        "unit": board.get("unit"),
        "leader": board.get("leader"),
        "gap": board.get("gap"),
        "kalshi": clean(board.get("kalshi") or {}),
        "poly": clean(board.get("poly") or {}),
        "precision": clean(board.get("precision") or {}),
        "roiBoard": board.get("roiBoard"),
        "mostPrecise": board.get("mostPrecise"),
    }
