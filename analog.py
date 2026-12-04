# -*- coding: utf-8 -*-
"""
طبقة "الحالات المشابهة" (Historical analogs) للأسهم المصرية.

لكل سهم بنقيس حالته من بيانات يومية (آخر ~6 سنين من Yahoo): البعد عن متوسط 20 يوم، طول الموجة (10 أيام)،
حجم التداول، تذبذب السهم مقارنة بالعادي، واتساع السوق (كام سهم فوق متوسطه). بعدين نجيب أقرب
K حالة مشابهة في تاريخ كل الأسهم، ونحسب كام مرة منهم صعد السهم بعد 5 أيام تداول.

نتيجة الاختبار خارج العينة (تدريب على الماضي واختبار على ربع السنة اللي بعده، 2023-2026، 36,913 حالة):
  • الاحتمال الخام مبالغ فيه: لما قال 63% الفعلي كان 54%، ولما قال 38% الفعلي كان 49%.
  • بعد حذف حركة السوق في نفس اليوم مفيش ميزة معنوية إحصائياً (t بين 0.3 و1.0).
عشان كده الكود بيصحّح الاحتمال (CALIB_SLOPE) وبيرجع "محايد" إلا لو الحالة متطرفة وعدد الحالات كفاية.
الأخبار مش داخلة هنا (مفيش أرشيف أخبار بتاريخ كفاية لكل سنين التدريب)؛ هي في الدرجة المركبة.
"""
import time
import numpy as np
import pandas as pd
import requests

HORIZON = 5
K_NEIGHBORS = 150
MIN_HISTORY_ROWS = 8000          # أقل عدد حالات تاريخية لتشغيل الطبقة
CALIB_SLOPE = 0.17               # من الاختبار خارج العينة: الفرق الفعلي ≈ 0.17 × الفرق المتوقع
LEAN_EDGE = 0.12                 # أقل فرق خام عن المعدل العام نعتبره "ميل"، لأن تحته الاختبار مفيهوش أثر
FEATS = ["ext", "run", "volr", "volreg", "breadth"]
UA = {"User-Agent": "Mozilla/5.0 (halal-stock-scanner)"}


def fetch_daily(symbols, suffix=".CA", years=6):
    out = {}
    for s in symbols:
        try:
            r = requests.get(f"https://query1.finance.yahoo.com/v8/finance/chart/{s}{suffix}",
                             params={"range": f"{years}y", "interval": "1d"}, headers=UA, timeout=20)
            if r.status_code != 200:
                continue
            j = r.json()["chart"]["result"][0]
            q = j["indicators"]["quote"][0]
            df = pd.DataFrame({"t": j["timestamp"], "c": q["close"], "v": q["volume"]}).dropna(subset=["c"])
            df["d"] = pd.to_datetime(df.t, unit="s").dt.normalize()
            out[s] = df.drop_duplicates("d").set_index("d").sort_index()
        except Exception:
            continue
        time.sleep(0.2)
    return out


def build_features(frames):
    close = pd.DataFrame({s: f.c for s, f in frames.items()}).sort_index().ffill(limit=5)
    vol = pd.DataFrame({s: f.v for s, f in frames.items()}).reindex(close.index).fillna(0)
    ret = close.pct_change(fill_method=None)
    sd20 = ret.rolling(20, min_periods=15).std().replace(0, np.nan)
    sma20 = close.rolling(20, min_periods=15).mean()
    ext = (close / sma20 - 1) / sd20
    run = (close / close.shift(10) - 1) / (sd20 * np.sqrt(10))
    volr = np.log((vol.rolling(3, min_periods=2).mean() + 1) / (vol.rolling(20, min_periods=15).mean() + 1))
    volreg = np.log(sd20 / sd20.rolling(120, min_periods=60).median())
    valid = close.notna() & sma20.notna()
    breadth = (close > sma20).where(valid).mean(axis=1)
    fwd = close.shift(-HORIZON) / close - 1
    rows = []
    for s in close.columns:
        rows.append(pd.DataFrame({"d": close.index, "sym": s, "ext": ext[s].values, "run": run[s].values,
                                  "volr": volr[s].values, "volreg": volreg[s].values,
                                  "breadth": breadth.values, "fwd": fwd[s].values}))
    X = pd.concat(rows, ignore_index=True)
    X[FEATS + ["fwd"]] = X[FEATS + ["fwd"]].astype(float).replace([np.inf, -np.inf], np.nan)
    return X


def analog_stats(symbols):
    """يرجع {الرمز: dict} للأسهم المصرية. أي فشل أو داتا ناقصة = لا يوجد الرمز في النتيجة (يعني محايد)."""
    frames = fetch_daily(symbols)
    if len(frames) < 10:
        print("[WARN] داتا يومية غير كافية لطبقة الحالات المشابهة.")
        return {}
    X = build_features(frames)
    hist = X.dropna(subset=FEATS + ["fwd"])
    last_day = X.d.max()
    hist = hist[hist.d < last_day - pd.Timedelta(days=8)]      # نفس الفاصل المستخدم في الاختبار
    if len(hist) < MIN_HISTORY_ROWS:
        return {}
    A = hist[FEATS].values
    mu, sd = A.mean(0), A.std(0)
    A = np.clip((A - mu) / sd, -4, 4)
    y = (hist.fwd.values > 0).astype(float)
    base = float(y.mean())
    out = {}
    for s in frames:
        cur = X[(X.sym == s) & (X.d == last_day)]
        if cur.empty or cur[FEATS].isna().any(axis=1).iloc[0]:
            continue
        b = np.clip((cur[FEATS].values.astype(float) - mu) / sd, -4, 4)
        d2 = ((A - b) ** 2).sum(1)
        idx = np.argpartition(d2, K_NEIGHBORS)[:K_NEIGHBORS]
        p = float(y[idx].mean())
        edge = p - base
        p_cal = base + CALIB_SLOPE * edge
        if edge >= LEAN_EDGE:
            lean = "UP"
        else:
            lean = "NEUTRAL"          # الاختبار ملقاش ميزة موثوقة للهبوط، فمفيش "ميل هابط"
        out[s] = {"p_up_raw": round(p, 3), "p_up_cal": round(p_cal, 3), "base": round(base, 3),
                  "n": K_NEIGHBORS, "lean": lean}
    return out
