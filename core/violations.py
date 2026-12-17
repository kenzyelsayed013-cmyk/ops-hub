"""Violations (المخالفات): the Keeta 'Violation Centre' export, added day by day. Kept apart from the courier / company data.

A violation is identified by its Violation ID. Uploading again updates it (the appeal result changes later), it never duplicates.
The courier's full name and city come from the courier files already uploaded (matched by Courier ID).
"""
import json
import pickle
from pathlib import Path

import numpy as np
import pandas as pd
import streamlit as st

ROOT = Path(__file__).resolve().parent.parent
STORE = ROOT / "violations_data.pkl"
AR_FILE = ROOT / "violation_ar.json"
UNKNOWN = "Unknown · غير معروف"

COLS = {"Date": "date", "Time": "time", "Courier name": "name_file", "Courier ID": "courier_id", "Violation type": "vtype", "Violation status": "status",
        "Appeal status": "appeal", "Violation ID": "violation_id", "Task ID": "task_id", "Vehicle type": "vehicle", "Settlement mode": "settlement"}

AR_TYPES = {
    "order slightly late": "تأخير بسيط في الطلب",
    "order severely late": "تأخير شديد في الطلب",
    "vehicle check failed": "فشل فحص المركبة",
    "off the delivery route": "الخروج عن مسار التوصيل",
    "poor service attitude": "سوء سلوك الخدمة",
    "tapped “dropped off” too early": "الضغط على «تم التسليم» مبكراً",
    "off-route violation (after pickup, before delivery)": "الخروج عن المسار (بعد الاستلام وقبل التسليم)",
    "off-route violation (after order acceptance, before arrival at store)": "الخروج عن المسار (بعد قبول الطلب وقبل الوصول للمتجر)",
    "arrived late at merchant": "الوصول متأخراً للمتجر",
    "drop-off in advance": "تسجيل التسليم قبل الوصول",
    "incorrect arrival location": "موقع وصول غير صحيح",
    "incorrect pickup location": "موقع استلام غير صحيح",
    "failure to complete identity verification in time": "عدم إتمام التحقق من الهوية في الوقت",
    "auto-accept not confirmed": "عدم تأكيد القبول التلقائي",
    "wrong items (full refund)": "أصناف خاطئة (استرداد كامل)",
    "items not received (full refund)": "أصناف لم تُستلم (استرداد كامل)",
    "order spilled (full refund)": "انسكاب الطلب (استرداد كامل)",
    "delayed tapping “drop off”": "التأخر في الضغط على «تم التسليم»",
    "unusual stop": "توقف غير اعتيادي",
    "order cancelled due to delay": "إلغاء الطلب بسبب التأخير",
    "order cancelled by cs": "إلغاء الطلب من خدمة العملاء",
    "task order cancelled": "إلغاء الطلب",
    "failed to meet tga regulations": "عدم الالتزام بلوائح هيئة النقل (TGA)",
    "courier unable to continue with delivery": "المندوب غير قادر على إكمال التوصيل",
    "order taken by another courier": "الطلب أخذه مندوب آخر",
}
AR_STATUS = {"established": "مثبتة", "voided": "ملغاة"}
AR_APPEAL = {"approved": "الاعتراض مقبول", "rejected": "الاعتراض مرفوض", "processing": "الاعتراض قيد المراجعة", "none": "بدون اعتراض (لم يُقدَّم أو لا يمكن الاعتراض)"}
BEHAVIOUR = {"all": "Appealed all · اعترض على الكل", "some": "Appealed some · اعترض على بعضها", "never": "Never appealed · ما اعترضش"}


def bi(en, ar):
    return f"{en} / {ar}"


# ---------------------------------------------------------------- parsing
def appeal_kind(s):
    s = str(s).lower()
    if "approved" in s:
        return "approved"
    if "rejected" in s:
        return "rejected"
    if "process" in s or "review" in s or "pending" in s:
        return "processing"
    return "none"


def parse_file(file, filename=""):
    """-> {'df', 'exported', 'shown', 'from', 'to'}"""
    import openpyxl
    wb = openpyxl.load_workbook(file, data_only=True)
    ws = next((w for w in wb.worksheets if w.title.strip().lower() == "violations"), None)
    if ws is None:
        raise ValueError("The workbook has no 'Violations' sheet. Export it from the Violation Centre report.")
    head = {str(c.value).strip(): c.column for c in ws[1] if c.value is not None}
    # Two layouts are accepted: the old export ("Date" + "Time") and the one-click export ("Violation time" = date and time together).
    combined = "Date" not in head and "Violation time" in head
    miss = [h for h in ("Courier ID", "Violation type", "Violation ID") if h not in head]
    if "Date" not in head and not combined:
        miss.insert(0, "Date / Violation time")
    if miss:
        raise ValueError("The Violations sheet is missing: " + ", ".join(miss))
    rows = []
    for r in range(2, ws.max_row + 1):
        if ws.cell(r, head["Violation ID"]).value in (None, ""):
            continue
        rows.append({k: ws.cell(r, head[h]).value if h in head else None for h, k in COLS.items()})
        if combined:
            when = pd.to_datetime(ws.cell(r, head["Violation time"]).value, errors="coerce")
            rows[-1]["date"] = when
            rows[-1]["time"] = "" if pd.isna(when) else when.strftime("%H:%M:%S")
    if not rows:
        raise ValueError("The Violations sheet has no violations.")
    df = pd.DataFrame(rows)
    df["date"] = pd.to_datetime(df["date"]).dt.normalize()
    if df["date"].isna().any():
        raise ValueError(f"{int(df['date'].isna().sum())} violation(s) have no readable date.")
    df["time"] = df["time"].astype(str).str[:8].replace({"None": ""})
    for c in ("courier_id", "violation_id", "task_id"):
        df[c] = df[c].astype(str).str.strip().replace({"None": ""})
    for c in ("name_file", "vtype", "status", "appeal", "vehicle", "settlement"):
        df[c] = df[c].astype(str).str.strip().replace({"None": ""})
    df = df.drop_duplicates("violation_id", keep="last")
    info = {}
    info_ws = next((w for w in wb.worksheets if w.title.strip().lower() == "info"), None)
    if info_ws is not None:
        for r in info_ws.iter_rows(min_row=2, values_only=True):
            if r and r[0] is not None:
                info[str(r[0]).strip().lower()] = r[1]
    num = lambda v: int(v) if isinstance(v, (int, float)) else None
    return {"df": df, "exported": num(info.get("violations exported")) or len(df), "shown": num(info.get("total shown on the page")),
            "from": df["date"].min(), "to": df["date"].max(), "file": filename}


# ---------------------------------------------------------------- storage
def load():
    try:
        df = pickle.loads(STORE.read_bytes())
    except Exception:
        return pd.DataFrame(columns=list(COLS.values()))
    if len(df):                                    # always real dates, whatever was stored
        df["date"] = pd.to_datetime(df["date"], errors="coerce").dt.normalize()
    return df


BACKUP_PATH = "violations/violations.bin"      # in the private data repo, next to data/ and config/
AR_BACKUP_PATH = "config/violation_ar.json"


def _backup_put(path, blob):
    """Save a file in the GitHub data repo (same repo as the courier data). Never raises."""
    try:
        from . import backup
        if not backup.enabled():
            return
        if hasattr(backup, "push_blob"):
            backup.push_blob(path, blob)
        else:
            sha, _ = backup._get(path)
            backup._put(path, blob, f"violations {path}", sha)
    except Exception:
        pass


def _backup_get(path):
    try:
        from . import backup
        if not backup.enabled():
            return None
        if hasattr(backup, "get_blob"):
            return backup.get_blob(path)
        return backup._get(path)[1]
    except Exception:
        return None


def _persist(df):
    blob = pickle.dumps(df, protocol=4)
    STORE.write_bytes(blob)
    _backup_put(BACKUP_PATH, blob)


def add(new):
    """Upsert by Violation ID. Returns (added, updated)."""
    old = load()
    have = set(old["violation_id"]) if len(old) else set()
    added = int((~new["violation_id"].isin(have)).sum())
    updated = len(new) - added
    allv = (pd.concat([old, new], ignore_index=True) if len(old) else new.copy()).drop_duplicates("violation_id", keep="last").sort_values(["date", "time"], ascending=False)
    _persist(allv.reset_index(drop=True))
    st.cache_data.clear()
    return added, updated


def delete_all():
    _persist(pd.DataFrame(columns=list(COLS.values())))
    st.cache_data.clear()


def restore_if_needed():
    """After a restart wiped the disk: bring the violations (and their Arabic names) back from the backup."""
    if not AR_FILE.exists():
        raw = _backup_get(AR_BACKUP_PATH)
        if raw:
            AR_FILE.write_bytes(raw)
    if STORE.exists():
        return False
    raw = _backup_get(BACKUP_PATH)
    if raw:
        STORE.write_bytes(raw)
        return True
    return False


# ---------------------------------------------------------------- violation rate (Keeta "Experience incentive")
# Violation Rate = (distinct orders with a violation + rider-level violations) / (assigned orders + rider-level violations)
# Types that are NOT in Keeta's list for this rate (compliance checks and refunds). Every other type counts.
NOT_IN_RATE = {"vehicle check failed", "failure to complete identity verification in time", "failed to meet tga regulations",
               "wrong items (full refund)", "items not received (full refund)"}
NO_TASK = {"", "nan", "none", "-", "0"}


def rate_counts(d1, d2):
    """Per courier in [d1, d2]: v_orders = distinct orders with a counted violation, v_rider = counted violations with no order.
    Voided violations and approved appeals do not count. Returns None when no violations at all were uploaded for the period."""
    v = load()
    if v.empty:
        return None
    v = v[(v["date"] >= pd.Timestamp(d1)) & (v["date"] <= pd.Timestamp(d2))]
    if v.empty:
        return None
    ok = (v["status"].astype(str).str.strip().str.lower() != "voided") & (v["appeal"].map(appeal_kind) != "approved") \
        & ~v["vtype"].astype(str).str.strip().str.lower().isin(NOT_IN_RATE)
    v = v[ok].assign(courier_id=lambda x: x["courier_id"].astype(str).str.strip())
    task = v["task_id"].astype(str).str.strip()
    has = ~task.str.lower().isin(NO_TASK)
    out = pd.DataFrame({"v_orders": v[has].assign(task_id=task[has]).groupby("courier_id")["task_id"].nunique(),
                        "v_rider": v[~has].groupby("courier_id").size()}).fillna(0).astype(int)
    return out


def rate(v_orders, v_rider, assigned):
    den = assigned + v_rider
    return (v_orders + v_rider) / den * 100 if den else float("nan")


# ---------------------------------------------------------------- Arabic names (editable)
def ar_overrides():
    try:
        return json.loads(AR_FILE.read_text(encoding="utf-8"))
    except Exception:
        return {}


def save_ar(d):
    AR_FILE.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
    _backup_put(AR_BACKUP_PATH, AR_FILE.read_bytes())


def type_ar(t):
    k = str(t).strip().lower()
    return ar_overrides().get(t) or AR_TYPES.get(k, "")


def type_label(t):
    a = type_ar(t)
    return f"{t} · {a}" if a else str(t)


def status_label(s):
    a = AR_STATUS.get(str(s).strip().lower(), "")
    return f"{s} · {a}" if a else str(s)


def appeal_label(s):
    k = appeal_kind(s)
    return f"{s} · {AR_APPEAL[k]}" if k != "none" else f"No appeal · {AR_APPEAL['none']}"


# ---------------------------------------------------------------- full name + city from the courier files, by Courier ID
@st.cache_data(ttl=600, show_spinner=False)
def directory():
    """courier_id -> (full name, city) from the uploaded courier data (latest row of each courier)."""
    from . import ui
    empty = pd.DataFrame(columns=["courier_id", "full_name", "city"])
    try:
        return _directory(ui)
    except Exception:
        return empty


def _directory(ui):
    m = ui.meta()
    if m.empty:
        return pd.DataFrame(columns=["courier_id", "full_name", "city"])
    frames = []
    for plat, g in m.groupby("platform"):
        d1, d2 = pd.to_datetime(g["dmin"]).min().date(), pd.to_datetime(g["dmax"]).max().date()
        x = ui._load("courier", plat, tuple(sorted(g["city"].unique())), d1, d2)
        if not x.empty:
            frames.append(x)
    if not frames:
        return pd.DataFrame(columns=["courier_id", "full_name", "city"])
    d = ui.merge_ids(pd.concat(frames, ignore_index=True))
    d = d.sort_values("date", kind="stable").drop_duplicates("courier_id", keep="last")
    part = lambda c: d[c].fillna("").astype(str) if c in d.columns else pd.Series("", index=d.index)
    name = (part("first_name") + " " + part("last_name")).str.split().str.join(" ")
    for c in ("name", "courier_name", "full_name"):
        if c in d.columns:
            name = name.where(name != "", part(c).str.strip())
    return pd.DataFrame({"courier_id": d["courier_id"].astype(str).values, "full_name": name.values, "city": d["city"].values})


def enriched():
    """All violations + full name + city. Unknown ID -> name from the file, city 'Unknown'."""
    v = load()
    if v.empty:
        return v
    v = v.merge(directory(), on="courier_id", how="left")
    v["full_name"] = v["full_name"].where(v["full_name"].notna() & (v["full_name"] != ""), v["name_file"])
    v["city"] = v["city"].fillna(UNKNOWN)
    v["kind"] = v["appeal"].map(appeal_kind)
    return v
