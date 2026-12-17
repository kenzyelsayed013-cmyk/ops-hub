"""Targets, grading, segments and the action list. EDIT TARGETS here: every colour in the app follows them."""
import json
import numpy as np
from pathlib import Path
import pandas as pd
from . import metrics as M
from .config import SLOT_COLS, SLOTS

# (good, bad, higher_is_better)
TARGETS = {
    "ontime_rate": (0.996, 0.99, True),
    "cancel_rate_di": (0.0019, 0.005, False),   # Keeta Delivery Issue rate
    "attendance": (1.0, 0.95, True),     # scheduled courier-days where the courier actually worked
    "valid_rate": (1.0, 0.90, True),     # scheduled courier-days where every shift qualified
}
RATE_KEYS = {"ontime_rate", "cancel_rate", "cancel_rate_di", "attendance", "valid_rate", "completion_rate", "large_ontime_rate",
             "large_cancel_rate", "over55_prop", "couriers_delivered_prop", "acceptance_5min"}
COACH_BELOW = 97   # courier on-time % under this (with 30+ deliveries) = needs coaching

RULES_FILE = Path(__file__).resolve().parent.parent / "rules.json"
DEFAULT_RULES = {
    "min_orders_normal": 3, "min_orders_mandatory": 7, "mandatory_weekdays": [], "mandatory_dates": [],
    "mand_required": 6, "mand_total": 7, "min_days_month": 26, "di_total": "average",
    "month_orders_default": 380, "month_orders_city": {}, "month_orders_by_month": {},
    "max_invalid_days": 4, "rule_orders_target": True, "rule_invalid_days": True, "rule_mandatory": True, "rule_min_days": False,
    "require_all_shifts": True, "violation_rate_max": 8.65,
    "targets": {"ontime_rate": [99.6, 99.0], "cancel_rate_di": [0.19, 0.5], "attendance": [100, 95], "valid_rate": [100, 90]},
}
RULES = json.loads(json.dumps(DEFAULT_RULES))
WEEKDAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]


def _sync():
    for k, (g, b) in RULES["targets"].items():
        TARGETS[k] = (g / 100, b / 100, k != "cancel_rate_di")
    o, c, a, v = (RULES["targets"][k] for k in ("ontime_rate", "cancel_rate_di", "attendance", "valid_rate"))
    TABLE_RULES.update({"On-time %": (o[0], o[1], True), "Delivery Issue %": (c[0], c[1], False), "Attendance %": (a[0], a[1], True),
                        "Valid %": (v[0], v[1], True), "Completed all %": (v[0], v[1], True), "Qualified shifts %": (v[0], v[1], True)})


def load_rules():
    try:
        saved = json.loads(RULES_FILE.read_text())
        for k, v in saved.items():
            if k == "targets":
                if "cancel_rate" in v:
                    v["cancel_rate_di"] = v.pop("cancel_rate")
                RULES["targets"].update(v)
            else:
                RULES[k] = v
    except Exception:
        pass
    _sync()


def save_rules(new):
    RULES.update({k: v for k, v in new.items() if k != "targets"})
    RULES["targets"].update(new.get("targets", {}))
    RULES_FILE.write_text(json.dumps(RULES, indent=2))
    try:
        from . import backup
        backup.push_text("rules.json", RULES_FILE.read_text())
    except Exception:
        pass
    _sync()


def rule_sentence():
    R = RULES
    days = ", ".join(WEEKDAYS[i] for i in R["mandatory_weekdays"]) or "none"
    extra = f" + {len(R['mandatory_dates'])} extra date(s)" if R["mandatory_dates"] else ""
    return (f"A courier is VALID on a scheduled day if he " + ("completes all his shifts and " if R["require_all_shifts"] else "")
            + f"delivers at least {R['min_orders_normal']} orders on a normal day or {R['min_orders_mandatory']} on a mandatory day "
            f"(mandatory: {days}{extra}). The order minimum applies only to couriers who deliver at all in the period. "
            f"Monthly: attend {R['mand_required']} of {R['mand_total']} mandatory days, at least {R['min_days_month']} days, and the monthly orders of his city (default {R['month_orders_default']}).")

TABLE_RULES = {
    "On-time %": (99.6, 99, True), "Delivery Issue %": (0.19, 0.5, False),
    "Rejected (Courier)": (0, 0, False), "Courier Rejects": (0, 0, False),
    "Attendance %": (100, 95, True), "Valid %": (100, 90, True),
    "Completed all %": (100, 90, True), "Qualified shifts %": (100, 90, True),
    "Days Not Completed": (0, 2, False), "INVALID (shifts)": (0, 0, False), "INVALID (orders)": (0, 0, False),
    "INVALID Days (shifts)": (0, 0, False), "INVALID Days (orders)": (0, 0, False), "INVALID": (0, 0, False), "INVALID Days": (0, 0, False), "Missed Mandatory": (0, 1, False), "Absent": (0, 0, False),
    "Delivered vs prev day %": (0, -10, True),
    "Short per Day": (0, 2, False), "Short / Over at Month End": (0, -20, True), "Behind Pace (couriers)": (0, 0, False),
    "Below Minimum": (0, 0, False), "Days Below Minimum": (0, 3, False),
    "Pace %": (100, 85, True), "Over / Under": (0, -20, True), "Invalid Days": (0, 4, False), "Projected vs Target": (0, -20, True), "Orders vs Expected": (0, -20, True), "Behind %": (0, 20, False),
    "Below Min %": (0, 10, False), "Days Below Min %": (0, 30, False), "Current Streak": (0, 2, False), "Short By": (0, 2, False),
}
TAGS = {"good": "ON TARGET", "warn": "WATCH", "bad": "ACT NOW"}
SEG_ORDER = ["Star", "Solid", "Low efficiency", "Needs coaching", "Idle (0 deliveries)"]
SEG_ACTION = {
    "Star": "Keep and reward.", "Solid": "No action.",
    "Low efficiency": "Online but far below median pace. Check or move.",
    "Needs coaching": f"On-time under {COACH_BELOW}%. Coach or review.",
    "Idle (0 deliveries)": "Listed, zero deliveries. Activate or remove.",
}


def is_num(v):
    return isinstance(v, (int, float, np.integer, np.floating)) and not isinstance(v, bool) and not pd.isna(v)


def grade(v, good, bad, hb=True, zero_neutral=False):
    if not is_num(v) or (zero_neutral and v == 0):
        return "neutral"
    if hb:
        return "good" if v >= good else ("bad" if v < bad else "warn")
    return "good" if v <= good else ("bad" if v > bad else "warn")


def status(key, v):
    t = TARGETS.get(key)
    return grade(v, *t) if t else "neutral"


def target_hint(key):
    t = TARGETS.get(key)
    return f"Target {'≥' if t[2] else '≤'} {t[0] * 100:g}%" if t else ""


def gap_txt(key, v):
    t = TARGETS.get(key)
    if not t or not is_num(v):
        return ""
    d = (v - t[0]) * 100
    return "On target" if abs(d) < 0.005 else f"{d:+.2f} pp vs target"


def fmtv(k, v):
    if v is None or pd.isna(v):
        return "–"
    return f"{v * 100:.2f}%" if k in RATE_KEYS else f"{v:,.0f}"


def tone_of_text(v):
    s = str(v)
    if s.startswith("INVALID"):
        return "bad"
    if s.startswith(("✔", "✅", "Star", "VALID")):
        return "good"
    if s.startswith("AT RISK"):
        return "risk"
    if s.startswith(("⚠", "Low eff")):
        return "warn"
    if s.startswith(("✖", "❌", "Idle", "Needs")):
        return "bad"
    return "neutral"


def enrich(t):
    if not t:
        return {}
    t = dict(t)
    t["couriers_delivered_prop"] = t["couriers_delivered"] / t["registered"] if t.get("registered") else np.nan
    return t


# ---------------------------------------------------------------- shifts / attendance
def sched_days(cd):
    """Scheduled courier-days with the validity rule applied (columns: valid, reason, mandatory, shifts_ok, orders_ok)."""
    if cd is None or cd.empty:
        return pd.DataFrame()
    R = RULES
    s = cd[cd["shifts_scheduled"] > 0].copy()
    s["attended"] = s["valid_hrs"] > 0
    regular = cd.groupby("courier_id")["delivered"].sum() > 0
    s["regular"] = s["courier_id"].map(regular).fillna(False).astype(bool)
    s["mandatory"] = s["date"].dt.dayofweek.isin(R["mandatory_weekdays"]) | s["date"].dt.strftime("%Y-%m-%d").isin(R["mandatory_dates"])
    s["min_orders"] = np.where(s["mandatory"], R["min_orders_mandatory"], R["min_orders_normal"])
    s["shifts_ok"] = s["completed_all"] if R["require_all_shifts"] else True
    s["orders_ok"] = ~s["regular"] | (s["delivered"] >= s["min_orders"])
    s["valid"] = s["shifts_ok"] & s["orders_ok"]
    sh = "Missed shifts (" + s["shifts_qualified"].astype(int).astype(str) + "/" + s["shifts_scheduled"].astype(int).astype(str) + ")"
    od = "Low orders (" + s["delivered"].astype(int).astype(str) + " < " + s["min_orders"].astype(int).astype(str) + (
        np.where(s["mandatory"], ", mandatory day)", ")"))
    s["reason"] = np.select([~s["shifts_ok"] & ~s["orders_ok"], ~s["shifts_ok"], ~s["orders_ok"]], [sh + " + " + od, sh, od], "OK")
    return s


def attendance_stats(cd):
    s = sched_days(cd)
    if s.empty:
        return dict(n=0, att=np.nan, valid=np.nan, qual=np.nan)
    return dict(n=len(s), att=s["attended"].mean(), valid=s["valid"].mean(),
                qual=s["shifts_qualified"].sum() / s["shifts_scheduled"].sum())


def valid_by_day(cd):
    s = sched_days(cd)
    if s.empty:
        return pd.DataFrame()
    g = s.groupby("date").agg(Scheduled=("courier_id", "count"), Attended=("attended", "sum"), Valid=("valid", "sum"),
                              ShiftFail=("shifts_ok", lambda x: int((~x).sum())), OrderFail=("orders_ok", lambda x: int((~x).sum())),
                              SS=("shifts_scheduled", "sum"), SQ=("shifts_qualified", "sum"), Mand=("mandatory", "max")).reset_index()
    g["Absent"] = g["Scheduled"] - g["Attended"]
    g["Dropped"] = g["Scheduled"] - g["Valid"]
    g["Attendance %"] = g["Attended"] / g["Scheduled"] * 100
    g["Valid %"] = g["Valid"] / g["Scheduled"] * 100
    g["Qualified shifts %"] = g["SQ"] / g["SS"] * 100
    return g.sort_values("date", ascending=False)


def day_lists(cd, day):
    """(valid_df, dropped_df) for one date, display-ready."""
    s = sched_days(cd)
    s = s[s["date"] == pd.Timestamp(day)]
    sym = {"qualified": "✅", "unqualified": "❌", "off": "·"}

    def fmt(x, reason, status):
        cols = ["courier_id", "name", "city", "supervisor", "delivered", "min_orders", "shifts_scheduled", "shifts_qualified", "valid_hrs"]
        o = x[cols + (["reason"] if reason else []) + SLOT_COLS].copy()
        for c in SLOT_COLS:
            o[c] = o[c].map(sym).fillna("·")
        o.insert(2, "Status", status)
        return o.rename(columns={"courier_id": "Courier ID", "name": "Name", "city": "City", "supervisor": "Supervisor",
                                 "delivered": "Orders", "min_orders": "Min Orders", "shifts_scheduled": "Shifts", "shifts_qualified": "Qualified",
                                 "valid_hrs": "Valid Hrs", "reason": "Why INVALID", **dict(zip(SLOT_COLS, SLOTS))}).reset_index(drop=True)
    return fmt(s[s["valid"]], False, "VALID"), fmt(s[~s["valid"]].sort_values("delivered"), True, "INVALID")


def mandatory_between(d1, d2):
    R = RULES
    return [d for d in pd.date_range(d1, d2) if d.dayofweek in R["mandatory_weekdays"] or d.strftime("%Y-%m-%d") in R["mandatory_dates"]]


def di_avg(df, rate_col="cancel_rate_di", w_col="accepted"):
    """Delivery Issue rate for a group of rows. Each row's rate is Keeta's own rate, untouched.
    Period figure = plain average of those rates (default), or weighted by volume if RULES['di_total'] == 'weighted'."""
    if df is None or len(df) == 0:
        return np.nan
    x = pd.to_numeric(df[rate_col], errors="coerce")
    if RULES.get("di_total", "average") == "weighted":
        w = pd.to_numeric(df[w_col], errors="coerce").fillna(0)
        m = x.notna() & (w > 0)
        return float((x[m] * w[m]).sum() / w[m].sum()) if m.any() else np.nan
    return float(x.mean()) if x.notna().any() else np.nan


# ---------------------------------------------------------------- cancel = accepted - delivered
def fix_daily(daily):
    """Cancelled = accepted - delivered (never below 0 per day). cancel_rate_di is overwritten with this definition."""
    if daily is None or daily.empty:
        return daily
    d = daily.copy()
    d["cancelled"] = (d["accepted"] - d["delivered"]).clip(lower=0)
    d["cancel_rate"] = np.where(d["accepted"] > 0, d["cancelled"] / d["accepted"], np.nan)
    return d


def company_stats(co):
    """(daily, totals) from a company-file frame, using the accepted - delivered cancel definition."""
    if co is None or co.empty:
        return pd.DataFrame(), {}
    daily = fix_daily(M.company_by_day(co))
    tot = enrich(M.company_total(daily))
    acc, can = daily["accepted"].sum(), daily["cancelled"].sum()
    tot["cancelled"] = can
    tot["cancel_rate"] = can / acc if acc else np.nan
    tot["cancel_rate_di"] = di_avg(daily, "cancel_rate_di", "assigned")
    return daily, tot


def month_target(city, month=None):
    """Monthly orders a courier needs in `city` for `month` ("YYYY-MM"). Month-specific value first, then the city default."""
    by = RULES.get("month_orders_by_month", {})
    if month:
        ms = sorted(m for m, v in by.items() if m <= month and city in v)     # the latest month set at or before this one
        if ms:
            return int(by[ms[-1]][city])
    return int(RULES["month_orders_city"].get(city, RULES["month_orders_default"]))


def day_target(city, month=None):
    """Orders a courier needs per working day to be on his monthly target (city target / required days)."""
    return month_target(city, month) / max(1, RULES["min_days_month"])


def orders_tone(orders, minimum, target):
    """Three colours for an orders number: bad = under the minimum, good = at the target pace or above, warn = in between."""
    if not is_num(orders) or not is_num(minimum):
        return "neutral"
    if orders < minimum:
        return "bad"
    return "good" if orders >= max(minimum, target if is_num(target) else minimum) else "warn"


def work_days(cd):
    """Per courier: Days Worked (online that day), Valid Days, Invalid Days (worked but failed the day rule), Absent Days (scheduled, not online)."""
    cols = ["Days Worked", "Valid Days", "Invalid Days", "Absent Days"]
    if cd is None or cd.empty:
        return pd.DataFrame(columns=cols)
    worked = cd[(cd["valid_hrs"] > 0) | (cd["delivered"] > 0)].groupby("courier_id")["date"].nunique()
    s = sched_days(cd)
    if s.empty:
        inv = absent = pd.Series(dtype=int)
    else:
        on = (s["valid_hrs"] > 0) | (s["delivered"] > 0)
        inv = s[on & ~s["valid"]].groupby("courier_id")["date"].nunique()
        absent = s[~on].groupby("courier_id")["date"].nunique()
    out = pd.DataFrame({"Days Worked": worked}).join(inv.rename("Invalid Days"), how="outer").join(absent.rename("Absent Days"), how="outer").fillna(0).astype(int)
    out["Valid Days"] = out["Days Worked"] - out["Invalid Days"]
    return out[cols]


def day_lists3(cd, day):
    """(valid, invalid_by_shifts, invalid_by_orders) for one date, display-ready. A courier failing both is in both lists."""
    s = sched_days(cd)
    s = s[s["date"] == pd.Timestamp(day)]
    sym = {"qualified": "✅", "unqualified": "❌", "off": "·"}
    SL = dict(zip(SLOT_COLS, SLOTS))
    ren = {"courier_id": "Courier ID", "name": "Name", "city": "City", "supervisor": "Supervisor", "valid_hrs": "Valid Hrs"}

    def shifts_view(x, status):
        o = x[["courier_id", "name", "city", "supervisor", "shifts_scheduled", "shifts_qualified", "valid_hrs"] + SLOT_COLS].copy()
        for c in SLOT_COLS:
            o[c] = o[c].map(sym).fillna("·")
        o.insert(2, "Status", status)
        return o.rename(columns={**ren, "shifts_scheduled": "Shifts", "shifts_qualified": "Qualified", **SL}).reset_index(drop=True)

    def orders_view(x, status):
        o = x[["courier_id", "name", "city", "supervisor", "delivered", "min_orders", "mandatory", "valid_hrs"]].copy()
        o["mandatory"] = o["mandatory"].map({True: "Yes", False: "No"})
        o.insert(2, "Status", status)
        return o.rename(columns={**ren, "delivered": "Orders", "min_orders": "Min Orders", "mandatory": "Mandatory Day"}).sort_values("Orders").reset_index(drop=True)
    return (shifts_view(s[s["valid"]], "VALID").drop(columns=list(SL.values())).join(orders_view(s[s["valid"]], "VALID")[["Orders", "Min Orders"]]),
            shifts_view(s[~s["shifts_ok"]].sort_values("shifts_qualified"), "INVALID (shifts)"),
            orders_view(s[~s["orders_ok"]], "INVALID (orders)"))


def month_orders(d, last, left, keep_all=False):
    """Per courier: orders vs the monthly target of his city, and whether his daily pace is enough."""
    if d is None or d.empty:
        return pd.DataFrame()
    g = d.groupby("courier_id").agg(Name=("name", "last"), City=("city", "last"), Supervisor=("supervisor", "last"),
                                    Orders=("delivered", "sum"), Working=("valid_hrs", lambda x: int((x > 0).sum())),
                                    Best=("delivered", "max")).reset_index().rename(columns={"courier_id": "Courier ID"})
    g = (g if keep_all else g[(g["Orders"] > 0) | (g["Working"] > 0)]).copy()
    mkey = pd.Timestamp(last).strftime("%Y-%m")
    g["Target"] = [month_target(c, mkey) for c in g["City"]]
    g["Remaining"] = (g["Target"] - g["Orders"]).clip(lower=0)
    g["Avg / Working Day"] = np.where(g["Working"] > 0, g["Orders"] / g["Working"].replace(0, np.nan), np.nan)
    req = max(1, RULES["min_days_month"])
    g["Needed / Day"] = g["Target"] / req
    # a courier's own target = monthly target / 26 x the days he worked (a late starter is judged on his days only)
    g["Prorated Target"] = g["Needed / Day"] * np.minimum(g["Working"], req)
    g["Over / Under"] = g["Orders"] - g["Prorated Target"]

    def orders_rule(r):
        if r["Orders"] >= r["Target"]:
            return "✔ Reached"
        short = r["Prorated Target"] - r["Orders"]
        if short <= 0:
            return "✔ On track" if left > 0 else "✔ Met"
        return f"✖ Behind by {short:.0f} orders" if left > 0 else f"✖ Missed by {short:.0f} orders"

    def pace(r):
        if r["Orders"] >= r["Target"]:
            return "✔ Reached"
        short = r["Prorated Target"] - r["Orders"]
        return "✔ On pace" if short <= 0 else f"✖ Behind ({short:.0f} orders)"
    g["Orders Rule"] = g.apply(orders_rule, axis=1)
    g["Pace"] = g.apply(pace, axis=1)
    return g


STAGES = [("assigned", "Assigned"), ("accepted", "Accepted"), ("arrivals", "Arrived at restaurant"), ("picked", "Picked up"), ("delivered", "Delivered")]


def funnel(t):
    """Stage table from company totals: where orders are lost."""
    rows, prev, first = [], None, t["assigned"]
    for k, lab in STAGES:
        v = t[k]
        lost = (prev - v) if prev is not None else np.nan
        rows.append({"Stage": lab, "Orders": v, "Lost vs previous stage": lost,
                     "Lost %": (lost / prev * 100) if prev else np.nan, "Remaining % of assigned": v / first * 100 if first else np.nan})
        prev = v
    return pd.DataFrame(rows)


def funnel_row(label, t):
    return {"Assigned": t["assigned"], "Not accepted": t["assigned"] - t["accepted"], "Accepted": t["accepted"],
            "Lost before restaurant": t["accepted"] - t["arrivals"], "Arrived": t["arrivals"],
            "Lost before pickup": t["arrivals"] - t["picked"], "Picked": t["picked"],
            "Lost before delivery": t["picked"] - t["delivered"], "Delivered": t["delivered"],
            "Total lost": t["assigned"] - t["delivered"],
            "Lost %": (t["assigned"] - t["delivered"]) / t["assigned"] * 100 if t["assigned"] else np.nan, **label}

def validation_text():
    R = RULES
    parts = []
    if R.get("rule_orders_target", True):
        parts.append(f"reached his orders target (his city's monthly target ÷ {int(R['min_days_month'])} × the days he worked; behind that pace = AT RISK until the month closes, then INVALID)")
    if R.get("rule_invalid_days", True):
        parts.append(f"has no more than {int(R['max_invalid_days'])} INVALID days in the month (shifts or orders)")
    if R.get("rule_mandatory", True):
        parts.append(f"attended {int(R['mand_required'])} of {int(R['mand_total'])} mandatory days")
    if R.get("rule_min_days", False):
        parts.append(f"worked at least {int(R['min_days_month'])} days")
    return "A courier is VALID for the month if he " + "; ".join(parts) + "." if parts else "No monthly rule is switched on."


def monthly_verdict(d, last, left, m1, m2):
    """One row per courier for a month: VALID / AT RISK / INVALID and why. d = all courier rows of that month."""
    R = RULES
    if d is None or d.empty:
        return pd.DataFrame()
    pace = month_orders(d, last, left, keep_all=True).set_index("Courier ID")
    s = sched_days(d)
    ids = set(pace.index[(pace["Orders"] > 0) | (pace["Working"] > 0)])
    if not s.empty:
        ids |= set(s["courier_id"]) & set(pace.index)
    out = pace.loc[sorted(ids)].copy()
    if not s.empty and (~s["valid"]).any():
        bad = s[~s["valid"]]
        inv = bad.groupby("courier_id").agg(**{"Invalid Days": ("valid", "size"), "Invalid by Shifts": ("shifts_ok", lambda x: int((~x).sum())),
                                              "Invalid by Orders": ("orders_ok", lambda x: int((~x).sum()))})
        out = out.join(inv, how="left")
    for c in ("Invalid Days", "Invalid by Shifts", "Invalid by Orders"):
        out[c] = out[c].fillna(0).astype(int) if c in out else 0
    mand = mandatory_between(m1, m2)
    passed = [x for x in mand if x <= last]
    mw = d[d["date"].isin(mand) & (d["valid_hrs"] > 0)].groupby("courier_id")["date"].nunique() if mand else pd.Series(dtype=int)
    out["Mandatory Worked"] = out.index.map(mw).fillna(0).astype(int)
    out["Mandatory Missed"] = (len(passed) - out["Mandatory Worked"]).clip(lower=0) if mand else 0
    allowed = max(0, int(R["mand_total"]) - int(R["mand_required"]))
    off = pd.Series(False, index=out.index)
    month_over = left <= 0
    behind = (out["Orders"] < out["Prorated Target"]) & (out["Orders"] < out["Target"])
    f_orders = behind if (R.get("rule_orders_target", True) and month_over) else off          # INVALID only when the month is closed
    r_orders = behind if (R.get("rule_orders_target", True) and not month_over) else off      # until then: AT RISK
    f_inv = (out["Invalid Days"] > int(R["max_invalid_days"])) if R.get("rule_invalid_days", True) else off
    r_inv = ((out["Invalid Days"] == int(R["max_invalid_days"])) & (not month_over)) if R.get("rule_invalid_days", True) else off
    f_mand = ((out["Mandatory Missed"] > allowed) if mand and R.get("rule_mandatory", True) else off)
    r_mand = (((out["Mandatory Missed"] == allowed) & (len(mand) > len(passed))) if mand and R.get("rule_mandatory", True) else off)
    mind = int(R["min_days_month"])
    f_days = ((out["Working"] < mind) & ((left <= 0) | (out["Working"] + left < mind))) if R.get("rule_min_days", False) else off
    out["f_orders"], out["f_inv"], out["f_mand"], out["f_days"], out["r_orders"] = f_orders, f_inv, f_mand, f_days, r_orders
    out["Result"] = np.select([f_orders | f_inv | f_mand | f_days, r_inv | r_mand | r_orders], ["INVALID", "AT RISK"], "VALID")

    def why(r):
        w = []
        if r["f_orders"]:
            w.append(f"Orders {r['Orders']:.0f} of {r['Prorated Target']:.0f}")
        if r["f_inv"]:
            w.append(f"{r['Invalid Days']} INVALID days")
        if r["f_mand"]:
            w.append(f"Missed {r['Mandatory Missed']} mandatory days")
        if r["f_days"]:
            w.append(f"Only {r['Working']} working days")
        if not w and r["Result"] == "AT RISK":
            if r["r_orders"]:
                w.append(f"Behind the orders pace: {r['Orders']:.0f} of {r['Prorated Target']:.0f}")
            if R.get("rule_invalid_days", True) and r["Invalid Days"] == int(R["max_invalid_days"]):
                w.append(f"{r['Invalid Days']} INVALID days, one more fails")
            if r["Mandatory Missed"] == allowed and mand and R.get("rule_mandatory", True):
                w.append("One more missed mandatory day fails")
        return " · ".join(w) if w else "–"
    out["Why"] = out.apply(why, axis=1)
    out["_o"] = out["Result"].map({"INVALID": 0, "AT RISK": 1, "VALID": 2})
    return out.reset_index().sort_values(["_o", "Over / Under"]).drop(columns="_o").reset_index(drop=True)


# ---------------------------------------------------------------- who is behind a number
def _who_base(cd, cols):
    return cd.groupby("courier_id").agg(**cols).reset_index().rename(columns={"courier_id": "Courier ID"})


def who_ontime(cd):
    """Couriers with late orders in the selected period, most late orders first."""
    if cd is None or cd.empty:
        return pd.DataFrame()
    x = cd.assign(late=(cd["delivered"] - cd["w_ontime"]).clip(lower=0))
    g = _who_base(x, dict(Name=("name", "last"), City=("city", "last"), Supervisor=("supervisor", "last"), Delivered=("delivered", "sum"),
                          Late=("late", "sum"), OnTime=("w_ontime", "sum"), Overdue=("overdue", "sum"), Severe=("severe_overdue", "sum"),
                          Days=("late", lambda s: int((s >= 0.5).sum()))))
    g = g[g["Late"] >= 0.5].copy()
    if g.empty:
        return g
    g["Late Orders"] = g["Late"].round().astype(int)
    g["On-time %"] = g["OnTime"] / g["Delivered"].replace(0, np.nan) * 100
    g["Share of All Late Orders %"] = g["Late"] / g["Late"].sum() * 100
    g = g.rename(columns={"Delivered": "Orders Delivered", "Days": "Days With Late Orders", "Overdue": "Overdue", "Severe": "Severely Overdue"})
    return g[["Courier ID", "Name", "City", "Supervisor", "Orders Delivered", "Late Orders", "On-time %", "Days With Late Orders", "Overdue",
              "Severely Overdue", "Share of All Late Orders %"]].sort_values("Late Orders", ascending=False).reset_index(drop=True)


def who_di(cd):
    """Couriers with Delivery Issue cancels in the selected period."""
    if cd is None or cd.empty:
        return pd.DataFrame()
    rows = []
    for cid, g in cd.groupby("courier_id"):
        est, rate = g["di_cancels"].sum(), di_avg(g, "cancel_rate_di", "accepted")
        if est > 0 or (pd.notna(rate) and rate > 0):
            rows.append({"Courier ID": cid, "Name": g["name"].iloc[-1], "City": g["city"].iloc[-1], "Supervisor": g["supervisor"].iloc[-1],
                         "Orders Accepted": g["accepted"].sum(), "Delivery-Issue (est.)": est, "Delivery Issue %": rate * 100,
                         "Days With Delivery Issue": int((pd.to_numeric(g["cancel_rate_di"], errors="coerce") > 0).sum())})
    return pd.DataFrame(rows).sort_values("Delivery-Issue (est.)", ascending=False).reset_index(drop=True) if rows else pd.DataFrame()


def who_attendance(cd):
    s = sched_days(cd)
    if s.empty or s["attended"].all():
        return pd.DataFrame()
    n = s.groupby("courier_id").size()
    b = s[~s["attended"]]
    g = b.groupby("courier_id").agg(Name=("name", "last"), City=("city", "last"), Supervisor=("supervisor", "last"), Absent=("date", "size"),
                                    Last=("date", "max")).reset_index().rename(columns={"courier_id": "Courier ID"})
    g["Scheduled Days"] = g["Courier ID"].map(n)
    g["Last Absent Day"] = g["Last"].dt.strftime("%Y-%m-%d")
    return g.rename(columns={"Absent": "Absent Days"})[["Courier ID", "Name", "City", "Supervisor", "Scheduled Days", "Absent Days", "Last Absent Day"]].sort_values(
        "Absent Days", ascending=False).reset_index(drop=True)


def who_invalid(cd):
    s = sched_days(cd)
    if s.empty or s["valid"].all():
        return pd.DataFrame()
    n = s.groupby("courier_id").size()
    b = s[~s["valid"]]
    g = b.groupby("courier_id").agg(Name=("name", "last"), City=("city", "last"), Supervisor=("supervisor", "last"), Inv=("date", "size"),
                                    S=("shifts_ok", lambda x: int((~x).sum())), O=("orders_ok", lambda x: int((~x).sum())), Last=("date", "max")).reset_index().rename(
        columns={"courier_id": "Courier ID"})
    g["Scheduled Days"] = g["Courier ID"].map(n)
    g["Last INVALID Day"] = g["Last"].dt.strftime("%Y-%m-%d")
    return g.rename(columns={"Inv": "INVALID Days", "S": "Invalid Days (shifts)", "O": "Invalid Days (orders)"})[[
        "Courier ID", "Name", "City", "Supervisor", "Scheduled Days", "INVALID Days", "Invalid Days (shifts)", "Invalid Days (orders)", "Last INVALID Day"]].sort_values(
        "INVALID Days", ascending=False).reset_index(drop=True)


def who_rejects(cd):
    if cd is None or cd.empty or not (cd["rejected_courier"] > 0).any():
        return pd.DataFrame()
    g = cd[cd["rejected_courier"] > 0].groupby("courier_id").agg(Name=("name", "last"), City=("city", "last"), Supervisor=("supervisor", "last"),
                                                                  Rej=("rejected_courier", "sum"), Days=("date", "nunique")).reset_index().rename(columns={"courier_id": "Courier ID"})
    return g.rename(columns={"Rej": "Rejected (Courier)", "Days": "Days With Rejects"}).sort_values("Rejected (Courier)", ascending=False).reset_index(drop=True)


def invalid_by_day(cd):
    """Every INVALID courier on every day of the selected dates, one row each, newest day first."""
    s = sched_days(cd)
    if s.empty or s["valid"].all():
        return pd.DataFrame()
    b = s[~s["valid"]].copy()
    res = np.select([~b["shifts_ok"] & ~b["orders_ok"], ~b["shifts_ok"]], ["INVALID (shifts + orders)", "INVALID (shifts)"], "INVALID (orders)")
    out = pd.DataFrame({"Date": b["date"].dt.strftime("%Y-%m-%d").values, "Day": (b["date"].dt.strftime("%a") + np.where(b["mandatory"], " ★", "")).values,
                        "Courier ID": b["courier_id"].values, "Name": b["name"].values, "City": b["city"].values, "Supervisor": b["supervisor"].values,
                        "Result": res, "Orders": b["delivered"].values, "Min Orders": b["min_orders"].values,
                        "Shifts Completed": (b["shifts_qualified"].astype(int).astype(str) + " of " + b["shifts_scheduled"].astype(int).astype(str)).values,
                        "Online Hrs": b["valid_hrs"].values, "Why": b["reason"].values})
    return out.sort_values(["Date", "Result", "City", "Name"], ascending=[False, True, True, True]).reset_index(drop=True)


# ---------------------------------------------------------------- cities
def city_table(co, cd, day=None):
    if day is not None:
        co = co[co["date"] == pd.Timestamp(day)] if not co.empty else co
        cd = cd[cd["date"] == pd.Timestamp(day)] if not cd.empty else cd
    names = set()
    for x in (co, cd):
        if x is not None and not x.empty and "city" in x.columns:
            names |= set(x["city"].unique())

    def one(label, a, b):
        r = {"City": label}
        if a is not None and not a.empty:
            _, t = company_stats(a)
            r.update({"Delivered": t["delivered"], "Cancelled": t["cancelled"], "On-time %": t["ontime_rate"] * 100, "Cancel %": t["cancel_rate"] * 100,
                      "Delivery Issue %": t["cancel_rate_di"] * 100,
                      "Online Couriers / day": t["online"]})
        if b is not None and not b.empty:
            st_ = attendance_stats(b)
            s = sched_days(b)
            r.update({"Scheduled Courier-days": st_["n"], "Attendance %": st_["att"] * 100 if st_["n"] else np.nan,
                      "Valid %": st_["valid"] * 100 if st_["n"] else np.nan,
                      "VALID Courier-days": int(s["valid"].sum()) if len(s) else 0, "INVALID Courier-days": int((~s["valid"]).sum()) if len(s) else 0,
                      "Couriers with INVALID day": int(s.loc[~s["valid"], "courier_id"].nunique()) if len(s) else 0,
                      "INVALID shifts (courier-days)": int((~s["shifts_ok"]).sum()) if len(s) else 0,
                      "INVALID orders (courier-days)": int((~s["orders_ok"]).sum()) if len(s) else 0,
                      "Courier Rejects": b["rejected_courier"].sum()})
        return r
    rows = [one("ALL CITIES", co, cd)]
    for c in sorted(names):
        rows.append(one(c, co[co["city"] == c] if not co.empty else co, cd[cd["city"] == c] if not cd.empty else cd))
    return pd.DataFrame(rows)


# ---------------------------------------------------------------- segments
def segment_couriers(s):
    if s is None or s.empty:
        return s
    s = s.copy()
    med_eff = s.loc[s["Valid_Hrs"] >= 10, "Orders_per_Valid_Hr"].median()
    med_day = s.loc[s["Delivered"] > 0, "Orders_per_Active_Day"].median()

    def seg(r):
        ot = r["On_time_%"]
        if r["Delivered"] == 0:
            return "Idle (0 deliveries)"
        if r["Delivered"] >= 30 and pd.notna(ot) and ot < COACH_BELOW:
            return "Needs coaching"
        if r["Valid_Hrs"] >= 20 and pd.notna(med_eff) and r["Orders_per_Valid_Hr"] < 0.5 * med_eff:
            return "Low efficiency"
        if pd.notna(ot) and ot >= 99.6 and r["Orders_per_Active_Day"] >= (med_day if pd.notna(med_day) else 0):
            return "Star"
        return "Solid"
    s["Segment"] = s.apply(seg, axis=1)
    s.attrs["med_eff"] = med_eff
    return s


# ---------------------------------------------------------------- actions
def _names(df, col, val, n=3):
    return ", ".join(f"{a} ({b:g})" for a, b in df.nlargest(n, val)[[col, val]].itertuples(index=False))


def build_actions(co, daily, tot, ptot, cd, s, n_days):
    A = []
    add = lambda sev, t, e, a: A.append(dict(sev=sev, title=t, evidence=e, action=a))
    tot, ptot = tot or {}, ptot or {}

    for k, lab, act in [("ontime_rate", "On-time rate", "Review worst days and late couriers below."),
                        ("cancel_rate_di", "Delivery Issue %", "Find the days and couriers with the most delivery-issue cancels.")]:
        v = tot.get(k)
        st_ = status(k, v)
        if st_ != "neutral":
            add(st_, f"{lab} {fmtv(k, v)}", f"{target_hint(k)}  ·  {gap_txt(k, v)}  ·  previous {fmtv(k, ptot.get(k))}",
                "On target." if st_ == "good" else act)

    if cd is not None and not cd.empty:
        rc = cd.groupby(["courier_id", "name"])["rejected_courier"].sum().reset_index()
        rc = rc[rc["rejected_courier"] > 0]
        tr = cd["rejected_courier"].sum()
        if tr > 0:
            add("bad", f"{tr:,.0f} orders rejected by couriers", f"Target is zero  ·  {len(rc)} couriers  ·  top: {_names(rc, 'name', 'rejected_courier')}",
                "Call every courier on the list below. No rejection is acceptable.")
        else:
            add("good", "No courier rejections", "Target is zero", "On target.")

        a = attendance_stats(cd)
        if a["n"]:
            for k, v, lab in [("attendance", a["att"], "Attendance on scheduled days"), ("valid_rate", a["valid"], "Couriers completing all shifts")]:
                st_ = status(k, v)
                s_ = sched_days(cd)
                miss = int((~s_["attended"]).sum()) if k == "attendance" else int((~s_["valid"]).sum())
                extra = "" if k == "attendance" else f"  ·  {int((~s_['shifts_ok']).sum())} missed shifts, {int((~s_['orders_ok']).sum())} low orders"
                add(st_, f"{lab} {v * 100:.1f}%", f"{target_hint(k)}  ·  {gap_txt(k, v)}  ·  {miss:,} of {a['n']:,} courier-days missed" + extra,
                    "On target." if st_ == "good" else
                    ("Contact couriers who skipped scheduled days (Shifts page)." if k == "attendance" else "See who dropped each day (Shifts page)."))
            vd = valid_by_day(cd)
            if not vd.empty:
                w = vd.loc[vd["Valid %"].idxmin()]
                if w["Valid %"] < 100:
                    add("warn", f"Worst shift day: {w['date']:%a %d %b}", f"{w['Valid']:.0f} valid, {w['Dropped']:.0f} INVALID of {w['Scheduled']:.0f} scheduled ({w['Valid %']:.1f}%)",
                        "Find why that day lost couriers.")

    if daily is not None and not daily.empty:
        ok = daily.dropna(subset=["ontime_rate"])
        if not ok.empty:
            w = ok.loc[ok["ontime_rate"].idxmin()]
            if status("ontime_rate", w["ontime_rate"]) != "good":
                add(status("ontime_rate", w["ontime_rate"]), f"Worst on-time day: {w['date']:%a %d %b}",
                    f"{w['ontime_rate'] * 100:.2f}%  ·  {w['overdue'] + w['severe_overdue']:,.0f} overdue  ·  {w['delivered']:,.0f} delivered", "Check cause for that date.")

    ct = city_table(co, cd)
    if len(ct) > 2:
        c = ct.iloc[1:]
        for col, key, hb in [("On-time %", "ontime_rate", True), ("Delivery Issue %", "cancel_rate_di", False),
                             ("Attendance %", "attendance", True), ("Valid %", "valid_rate", True)]:
            if col in c.columns and c[col].notna().any():
                r = c.loc[c[col].idxmin() if hb else c[col].idxmax()]
                st_ = status(key, r[col] / 100)
                if st_ != "good":
                    add(st_, f"Weakest city for {col.replace(' %', '').lower()}: {r['City']}", f"{r[col]:.2f}%  ·  {target_hint(key)}", f"Focus {r['City']} first.")

    if s is not None and not s.empty:
        tot_ov = float((s["Overdue"] + s["Severe_Overdue"]).sum())
        c = s[(s["Delivered"] >= 30) & (s["On_time_%"] < COACH_BELOW)]
        if len(c):
            share = float((c["Overdue"] + c["Severe_Overdue"]).sum()) / tot_ov if tot_ov else 0
            add("bad" if share >= 0.3 or len(c) >= 5 else "warn", f"{len(c)} couriers late too often",
                f"On-time under {COACH_BELOW}% with 30+ deliveries  ·  they cause {share:.0%} of overdue orders", "Coach them (list below).")
        idle = int((s["Delivered"] == 0).sum())
        if idle / len(s) >= 0.2:
            add("warn", f"{idle:,} of {len(s):,} listed couriers delivered nothing", f"{idle / len(s):.0%} of roster", "Activate or remove them.")
        stars = segment_couriers(s)
        stars = stars[stars["Segment"] == "Star"]
        if len(stars):
            add("good", f"{len(stars)} star couriers", f"On-time ≥ 99.6% and above-median volume  ·  {stars['Delivered'].sum() / s['Delivered'].sum():.0%} of orders", "Reward and protect.")
    if tot and tot.get("days", n_days) < n_days:
        add("warn", "Missing days", f"Only {int(tot['days'])} of {n_days} days loaded", "Upload the missing days.")
    return sorted(A, key=lambda a: {"bad": 0, "warn": 1, "good": 2, "neutral": 3}[a["sev"]])
