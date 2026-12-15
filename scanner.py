#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
رادار الأسهم الشرعية (EGX 33 Shariah & US Halal - Spot Only)

الكود بيرتب الأسهم ويقيّمها. مش بيعرف هو ماسك إيه، ومش بيقول "اشتري" أو "بيع":
- يسحب مؤشرات الساعة وإغلاق الجلسة السابقة من TradingView، في طلب مجمع لكل سوق.
- يسحب أخبار أموال الغد وDaily News Egypt، يحوّلها لرقم، ويدمجها بوزن صغير مع الدرجة الفنية.
- يحفظ كل النتائج في data.json لتحديث موقع GitHub Pages تلقائياً.
- يرسل تقرير ترتيب ودرجات إلى تليجرام، ومعه تاريخ الجلسة اللي الأسعار جاية منها.
- لو مصدر فشل، الرسالة بتقول أنهي مصدر فشل بدل ما تسكت.

الفئات الخمس (نفس أرقام النسخة المختبرة، ومفيش أي تتبع لصفقات):
  • 90 وفوق: شراء قوي | 72-89: شراء | 43-71: محايد | 33-42: بيع | 32 وتحت: بيع قوي.
  • الفئة دي ترتيب للسهم في اللحظة دي، مش أمر تنفيذ ولا نصيحة بيع لسهم ماسكه.
"""
from datetime import datetime, timezone, timedelta
import json
import math
import os
import re
import sys
import traceback
from slot_gate import MARKETS, pick_slot
import requests
from tradingview_ta.technicals import Compute

try:
    import analog
except Exception as _exc:  # numpy/pandas ناقصين: الطبقة دي بس تتعطل
    analog = None
    print(f"[WARN] طبقة الحالات المشابهة معطلة: {_exc}")

ANALOG = {}  # {الرمز: إحصاءات الحالات المشابهة} للأسهم المصرية، بتتملى في main


def analog_text(sym: str) -> str:
    a = ANALOG.get(sym)
    if not a:
        return "الحالات المشابهة: غير متاحة (محايد)"
    lean = "ميل صاعد غير مؤكد" if a["lean"] == "UP" else "لا ميزة مثبتة (محايد)"
    return (f"الحالات المشابهة: في {a['n']} حالة صعد {a['p_up_raw']*100:.0f}% خلال 5 أيام "
            f"(المعدل العام {a['base']*100:.0f}%)، بعد التصحيح ~{a['p_up_cal']*100:.0f}% | {lean}")

try:
    from zoneinfo import ZoneInfo
    CAIRO_TZ = ZoneInfo("Africa/Cairo")
    NEW_YORK_TZ = ZoneInfo("America/New_York")
except Exception:  # احتياط لو المنطقة الزمنية مش متاحة على الجهاز
    CAIRO_TZ = timezone(timedelta(hours=2))
    NEW_YORK_TZ = None  # Fail closed on US session comparisons without timezone data.

# ==============================================================================
# 1. القائمة البيضاء المغلقة للأسهم المتوافقة مع الشريعة (Long / Spot Only)
# ==============================================================================
EGX33_SHARIAH_STOCKS = [
    {"symbol": "EGAS", "exchange": "EGX", "sector": "طاقة وغاز", "name": "غاز مصر (Egypt Gas)", "query": "غاز مصر EGAS سهم"},
    {"symbol": "PHDC", "exchange": "EGX", "sector": "عقارات", "name": "بالم هيلز للتعمير (Palm Hills)", "query": "بالم هيلز PHDC سهم"},
    {"symbol": "AMOC", "exchange": "EGX", "sector": "طاقة وبترول", "name": "الإسكندرية للزيوت المعدنية (أموك)", "query": "أموك AMOC سهم"},
    {"symbol": "FAIT", "exchange": "EGX", "sector": "بنوك إسلامية", "name": "بنك فيصل الإسلامي المصري", "query": "بنك فيصل الإسلامي FAIT"},
    {"symbol": "MPCO", "exchange": "EGX", "sector": "أغذية وزراعة", "name": "المنصورة للدواجن", "query": "المنصورة للدواجن MPCO"},
    {"symbol": "ATQA", "exchange": "EGX", "sector": "مواد أساسية وحديد", "name": "مصر الوطنية للصلب - عتاقة", "query": "حديد عتاقة ATQA"},
    {"symbol": "ORWE", "exchange": "EGX", "sector": "صناعة ومنسوجات", "name": "النساجون الشرقيون للسجاد", "query": "النساجون الشرقيون ORWE"},
    {"symbol": "ETEL", "exchange": "EGX", "sector": "اتصالات وتكنولوجيا", "name": "المصرية للاتصالات (Telecom Egypt)", "query": "المصرية للاتصالات ETEL"},
    {"symbol": "EFIH", "exchange": "EGX", "sector": "تكنولوجيا مالية", "name": "إي فاينانس للاستثمارات المالية", "query": "إي فاينانس EFIH سهم"},
    {"symbol": "EFID", "exchange": "EGX", "sector": "أغذية ومشروبات", "name": "إيديتا للصناعات الغذائية (Edita)", "query": "إيديتا EFID سهم"},
    {"symbol": "ARCC", "exchange": "EGX", "sector": "مواد بناء", "name": "العربية للأسمنت", "query": "العربية للأسمنت ARCC"},
    {"symbol": "ORAS", "exchange": "EGX", "sector": "مقاولات وإنشاءات", "name": "أوراسكوم كونستراكشون (Orascom)", "query": "أوراسكوم كونستراكشون ORAS"},
    {"symbol": "ETRS", "exchange": "EGX", "sector": "نقل ولوجستيات", "name": "المصرية لخدمات النقل (إيجيترانس)", "query": "إيجيترانس ETRS سهم"},
    {"symbol": "ORHD", "exchange": "EGX", "sector": "عقارات وسياحة", "name": "أوراسكوم للتنمية مصر", "query": "أوراسكوم للتنمية ORHD"},
    {"symbol": "MTIE", "exchange": "EGX", "sector": "تجارة وتوزيع", "name": "إم إم جروب (MTI)", "query": "إم إم جروب MTIE"},
    {"symbol": "ACGC", "exchange": "EGX", "sector": "صناعة ومنسوجات", "name": "العربية لحليج الأقطان", "query": "العربية لحليج الأقطان ACGC"},
    {"symbol": "OCDI", "exchange": "EGX", "sector": "عقارات", "name": "سوديك للتنمية والاستثمار", "query": "سوديك OCDI سهم"},
    {"symbol": "SKPC", "exchange": "EGX", "sector": "بتروكيماويات", "name": "سيدي كرير للبتروكيماويات", "query": "سيدي كرير SKPC سهم"},
    {"symbol": "TMGH", "exchange": "EGX", "sector": "عقارات", "name": "طلعت مصطفى (TMG Holding)"},
    {"symbol": "ADIB", "exchange": "EGX", "sector": "بنوك إسلامية", "name": "مصرف أبوظبي الإسلامي - مصر"},
    {"symbol": "EGAL", "exchange": "EGX", "sector": "صناعة ومعادن", "name": "مصر للألومنيوم"},
    {"symbol": "ISPH", "exchange": "EGX", "sector": "أدوية", "name": "ابن سينا فارما"},
    {"symbol": "MASR", "exchange": "EGX", "sector": "عقارات", "name": "مدينة مصر للإسكان والتعمير"},
    {"symbol": "RMDA", "exchange": "EGX", "sector": "أدوية", "name": "العاشر من رمضان للصناعات الدوائية (رميدا)"},
    {"symbol": "JUFO", "exchange": "EGX", "sector": "أغذية ومشروبات", "name": "جهينة للصناعات الغذائية"},
    {"symbol": "CLHO", "exchange": "EGX", "sector": "رعاية صحية", "name": "مستشفى كليوباترا"},
    {"symbol": "MCQE", "exchange": "EGX", "sector": "مواد بناء", "name": "مصر للأسمنت - قنا"},
    {"symbol": "ICFC", "exchange": "EGX", "sector": "كيماويات وأسمدة", "name": "الدولية للأسمدة والكيماويات"},
    {"symbol": "LCSW", "exchange": "EGX", "sector": "سيراميك وصحي", "name": "ليسيكو مصر"},
    {"symbol": "GOUR", "exchange": "EGX", "sector": "أغذية ومشروبات", "name": "جورميه إيجيبت"},
    {"symbol": "RACC", "exchange": "EGX", "sector": "خدمات اتصالات", "name": "راية لخدمات مراكز الاتصالات"},
    {"symbol": "SAUD", "exchange": "EGX", "sector": "بنوك إسلامية", "name": "بنك البركة مصر"},
    {"symbol": "IFAP", "exchange": "EGX", "sector": "زراعة", "name": "الدولية للمحاصيل الزراعية"},
]

US_HALAL_STOCKS = [
    {"symbol": "AVGO", "exchange": "NASDAQ", "sector": "أشباه الموصلات والذكاء الاصطناعي", "name": "Broadcom Inc. (برودكوم)", "query": "Broadcom AVGO stock AI"},
    {"symbol": "LLY",  "exchange": "NYSE",   "sector": "رعاية صحية وأدوية", "name": "Eli Lilly & Co. (إيلي ليلي)", "query": "Eli Lilly LLY stock"},
    {"symbol": "TSLA", "exchange": "NASDAQ", "sector": "سيارات كهربائية وطاقة", "name": "Tesla Inc. (تسلا)", "query": "Tesla TSLA stock"},
    {"symbol": "AAPL", "exchange": "NASDAQ", "sector": "تكنولوجيا وإلكترونيات", "name": "Apple Inc. (أبل)", "query": "Apple AAPL stock"},
    {"symbol": "NVDA", "exchange": "NASDAQ", "sector": "أشباه الموصلات والذكاء الاصطناعي", "name": "NVIDIA Corp. (إنفيديا)", "query": "NVIDIA NVDA stock"},
]

# وزن الأخبار صغير: الأخبار بتتسعّر في نفس يوم نزولها (اختبار 1386 خبر 2023-2026)، فأقصى تأثير ±8 نقاط.
NEWS_WEIGHT = float(os.getenv("NEWS_WEIGHT", "0.16"))  # 0.16 × (±50) = ±8 نقطة

# --- حدود الفئات الخمس (نفس الأرقام المختبرة: 90 / 72 / 42 / 32) ---
# دي حدود تصنيف السهم في الترتيب، مفيش هنا أي هدف ربح أو وقف خسارة أو مدة صفقة.
BAND_STRONG_BUY = int(os.getenv("BAND_STRONG_BUY", "90"))
BAND_BUY = int(os.getenv("ENTRY_SCORE", "72"))
BAND_SELL = int(os.getenv("EXIT_SCORE", "42"))
BAND_STRONG_SELL = int(os.getenv("BAND_STRONG_SELL", "32"))

# مواعيد التداول بتوقيت القاهرة. بنستخدمها عشان نعرف الجلسة اللي الأرقام جاية منها،
# ونمنع إن أرقام جلسة مقفولة تتعرض على إنها جلسة النهاردة.
# weekday: الإثنين = 0 ... الأحد = 6.
MARKET_SESSIONS = {
    "EGX33": {"days": {6, 0, 1, 2, 3}, "open": (10, 0), "close": (14, 30)},   # الأحد-الخميس
    "US_HALAL": {"days": {0, 1, 2, 3, 4}, "open": (16, 30), "close": (23, 0)},  # الإثنين-الجمعة
}

TG_BOT_TOKEN = os.getenv("TG_BOT_TOKEN", "").strip()
if TG_BOT_TOKEN.lower().startswith("bot"):
    TG_BOT_TOKEN = TG_BOT_TOKEN[3:].strip()
TG_CHAT_ID = os.getenv("TG_CHAT_ID", "").strip()


# ==============================================================================
# 2. سحب المؤشرات الفنية في طلب واحد لكل سوق
# ==============================================================================
TV_COLUMNS = (
    "close|60", "time|60", "Recommend.All|60", "RSI|60", "MACD.macd|60",
    "MACD.signal|60", "EMA20|60", "time", "time[1]", "close[1]", "update_mode",
)
BASE_SCORES = {"STRONG_BUY": 85, "BUY": 74, "NEUTRAL": 52, "SELL": 35, "STRONG_SELL": 20}


def finite_number(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        return None
    return value


def candle_timestamp(value, now):
    ts = finite_number(value)
    if ts is None:
        return None
    try:
        dt = datetime.fromtimestamp(ts, tz=timezone.utc)
    except (ValueError, OverflowError, OSError):
        return None
    return dt if dt.year >= 2000 and dt <= now else None


def session_change(price, stamp, indicators, market_tz, now):
    """Compare the displayed price with the preceding daily close for the same session."""
    current = candle_timestamp(indicators.get("time"), now)
    previous = candle_timestamp(indicators.get("time[1]"), now)
    prior_close = finite_number(indicators.get("close[1]"))
    if market_tz is None or current is None or previous is None or not prior_close or prior_close < 0:
        return None, None, None
    session = stamp.astimezone(market_tz).date()
    previous_session = previous.astimezone(market_tz).date()
    if not previous_session < session == current.astimezone(market_tz).date() or current > stamp:
        return None, None, None
    return round(price - prior_close, 2), round((price / prior_close - 1) * 100, 2), previous_session.isoformat()


def score_technical(price, indicators):
    raw_rec = finite_number(indicators.get("Recommend.All|60"))
    rec = Compute.Recommend(raw_rec) if raw_rec is not None else None
    rsi = finite_number(indicators.get("RSI|60"))
    macd = finite_number(indicators.get("MACD.macd|60"))
    signal = finite_number(indicators.get("MACD.signal|60"))
    ema20 = finite_number(indicators.get("EMA20|60"))
    missing = [label for valid, label in (
        (rec in BASE_SCORES, "تصنيف TradingView"),
        (rsi is not None and 0 <= rsi <= 100, "RSI"),
        (macd is not None, "MACD"),
        (signal is not None, "خط إشارة MACD"),
        (ema20 is not None and ema20 > 0, "EMA20"),
    ) if not valid]
    if missing:
        return None, None, None, None, missing, "بيانات فنية ناقصة: " + "، ".join(missing)
    parts = {
        "base": BASE_SCORES[rec],
        "macd": 6 if macd > signal else 0,
        "ema20": 4 if price >= ema20 else 0,
        "rsi": 5 if 30 <= rsi <= 45 else -8 if rsi >= 75 else 0,
    }
    raw_tech = int(sum(parts.values()))
    tech = max(5, min(98, raw_tech))
    parts["cap"] = tech - raw_tech
    macd_text = "تقاطع MACD إيجابي" if parts["macd"] else "زخم MACD هابط"
    ema_text = "أعلى EMA20" if parts["ema20"] else "أدنى EMA20"
    return tech, rec, round(rsi, 1), parts, [], (
        f"توصية TradingView ({rec}) | RSI(1H): {round(rsi, 1)} | {macd_text} | السعر {ema_text}."
    )


def fetch_market_technicals(stocks: list[dict], screener: str) -> tuple[dict, dict]:
    results = {}
    meta = {"ok": False, "error": None, "candle_time": None,
            "requested": len(stocks), "returned": 0, "missing": []}
    symbols = [f"{s['exchange']}:{s['symbol']}".upper() for s in stocks]
    market_tz = CAIRO_TZ if screener == "egypt" else NEW_YORK_TZ
    try:
        response = requests.post(
            f"https://scanner.tradingview.com/{screener}/scan",
            json={"symbols": {"tickers": symbols}, "columns": list(TV_COLUMNS)},
            timeout=20,
        )
        response.raise_for_status()
        raw = response.json()["data"]
        if not isinstance(raw, list):
            raise ValueError("Expected a TradingView data list")
        bulk = {row["s"]: dict(zip(TV_COLUMNS, row["d"])) for row in raw
                if isinstance(row, dict) and isinstance(row.get("s"), str)
                and isinstance(row.get("d"), list)}
    except (requests.RequestException, ValueError, KeyError, TypeError) as exc:
        meta["error"] = "تعذر جلب البيانات من TradingView"
        print(f"[WARN] TradingView {screener}: {type(exc).__name__}")
        return results, meta

    now = datetime.now(timezone.utc)
    for stock, key in zip(stocks, symbols):
        sym = stock["symbol"]
        ind = bulk.get(key, {})
        price = finite_number(ind.get("close|60"))
        stamp = candle_timestamp(ind.get("time|60"), now)
        if not price or price < 0 or stamp is None:
            meta["missing"].append(sym)
            continue
        current = meta["candle_time"]
        if current is None or stamp > current:
            meta["candle_time"] = stamp
        # Use the exact displayed price as the numerator.
        shown_price = round(price, 2)
        abs_change, pct_change, baseline_session = session_change(shown_price, stamp, ind, market_tz, now)
        tech, rec, rsi, parts, missing, summary = score_technical(price, ind)
        update_mode = ind.get("update_mode")
        results[sym] = {
            "price": shown_price,
            "candle_at": stamp.astimezone(CAIRO_TZ).isoformat(),
            "price_session": stamp.astimezone(market_tz).date().isoformat() if market_tz else None,
            "baseline_session": baseline_session,
            "price_delayed": isinstance(update_mode, str) and update_mode.startswith("delayed"),
            "changeAbs": abs_change,
            "changePct": pct_change,
            "rsi": rsi,
            "tv_rec": rec,
            "tech_score": tech,
            "tech_parts": parts,
            "missing_tech": missing,
            "tech_summary": summary,
        }
    meta["returned"] = len(results)
    meta["ok"] = bool(results)
    if not results:
        meta["error"] = "مفيش أسعار مؤرخة صالحة من TradingView"
    return results, meta


# ==============================================================================
# 3. الأخبار: سحب أخبار أموال الغد + Daily News Egypt، ربط الخبر بالسهم باسم الشركة
#    في العنوان، وتحويله لرقم من -100 إلى +100. مفيش خبر = 0 (محايد 50 بعد التحويل).
# ==============================================================================
NEWS_SOURCES = [
    {"name": "أموال الغد", "url": "https://www.amwalalghad.com/wp-json/wp/v2/posts"},
    {"name": "Daily News Egypt", "url": "https://dailynewsegypt.com/wp-json/wp/v2/posts"},
]

# أسماء الشركات للمطابقة في عناوين الأخبار (عربي وإنجليزي). المطابقة بالاسم في العنوان بس.
NEWS_ALIASES = {
    "EGAS": ["غاز مصر", "egypt gas", "egyptian natural gas"],
    "PHDC": ["بالم هيلز", "palm hills"],
    "AMOC": ["أموك", "الإسكندرية للزيوت المعدنية", "amoc", "alexandria mineral oils"],
    "FAIT": ["بنك فيصل الإسلامي", "فيصل الإسلامي", "faisal islamic bank"],
    "MPCO": ["المنصورة للدواجن", "mansourah poultry"],
    "ATQA": ["مصر الوطنية للصلب", "عتاقة", "ataqa", "egyptian national steel"],
    "ORWE": ["النساجون الشرقيون", "oriental weavers"],
    "ETEL": ["المصرية للاتصالات", "تليكوم إيجيبت", "telecom egypt"],
    "EFIH": ["إي فاينانس", "e-finance", "efinance", "e finance"],
    "EFID": ["إيديتا", "edita"],
    "ARCC": ["العربية للأسمنت", "arabian cement"],
    "ORAS": ["أوراسكوم كونستراكشون", "orascom construction"],
    "ETRS": ["إيجيترانس", "المصرية لخدمات النقل", "egytrans"],
    "ORHD": ["أوراسكوم للتنمية", "orascom development"],
    "MTIE": ["إم إم جروب", "ام ام جروب", "mm group", "mti"],
    "ACGC": ["العربية لحليج الأقطان", "arab cotton ginning"],
    "OCDI": ["سوديك", "sodic", "sixth of october development"],
    "SKPC": ["سيدي كرير", "sidi kerir"],
    "TMGH": ["طلعت مصطفى", "talaat moustafa", "tmg holding"],
    "ADIB": ["أبوظبي الإسلامي", "abu dhabi islamic bank", "adib egypt"],
    "EGAL": ["مصر للألومنيوم", "egyptalum", "egypt aluminium", "egypt aluminum"],
    "ISPH": ["ابن سينا فارما", "ibnsina pharma", "ibn sina pharma"],
    "MASR": ["مدينة مصر للإسكان", "مدينة مصر", "madinet masr", "city of masr"],
    "RMDA": ["رميدا", "العاشر من رمضان للصناعات الدوائية", "rameda"],
    "JUFO": ["جهينة", "juhayna"],
    "CLHO": ["كليوباترا", "cleopatra hospital"],
    "MCQE": ["أسمنت قنا", "مصر للأسمنت قنا", "misr qena", "qena cement"],
    "ICFC": ["الدولية للأسمدة", "international company for fertilizers", "icfc"],
    "LCSW": ["ليسيكو", "lecico"],
    "GOUR": ["جورميه", "gourmet egypt"],
    "RACC": ["راية لخدمات مراكز الاتصالات", "راية للاتصالات", "raya contact center", "raya customer experience"],
    "SAUD": ["بنك البركة مصر", "al baraka bank egypt", "baraka bank egypt"],
    "IFAP": ["الدولية للمحاصيل الزراعية", "international agricultural products", "ifap"],
    "AVGO": ["broadcom", "برودكوم"],
    "LLY": ["eli lilly", "إيلي ليلي"],
    "TSLA": ["tesla", "تسلا"],
    "AAPL": ["apple"],
    "NVDA": ["nvidia", "إنفيديا"],
}

NEWS_LOOKBACK_HOURS = float(os.getenv("NEWS_LOOKBACK_HOURS", "36"))
NEWS_HALF_LIFE_HOURS = float(os.getenv("NEWS_HALF_LIFE_HOURS", "12"))

POS_WORDS = [
    # عربي
    "ارتفاع", "ارتفع", "ترتفع", "نمو", "ينمو", "أرباح", "ارباح", "ربح", "توزيعات", "توزيع كوبون", "توسع", "توسعات",
    "قفزة", "قفز", "إيجابي", "ايجابي", "عقد جديد", "عقود", "صعود", "يصعد", "مكاسب", "طفرة", "رفع التوصية",
    "استحواذ", "صفقة", "زيادة رأس المال", "نتائج قوية", "تحقق", "يحقق",
    # English
    "surge", "growth", "beat", "bullish", "upgrade", "record", "rally", "gain", "profit rises", "profit up",
    "jumps", "soars", "dividend", "wins", "secures", "expands", "acquires", "net profit",
]
NEG_WORDS = [
    # عربي
    "تراجع", "تراجعت", "انخفاض", "انخفض", "خسائر", "خسارة", "تحقيق", "هبوط", "هبط", "ضغوط", "سلبي", "إيقاف", "ايقاف",
    "غرامة", "شطب", "تعثر", "عجز", "تخفيض التوصية", "نتائج ضعيفة", "تجميد", "مخالفة", "تأجيل", "ديون متعثرة",
    # English
    "drop", "fall", "falls", "investigation", "risk", "downgrade", "miss", "loss", "losses", "selloff", "slump",
    "plunge", "decline", "fine", "suspend", "suspension", "delist", "default", "probe", "lawsuit", "profit falls",
]


def normalize_text(s: str) -> str:
    """توحيد الحروف العربية وتنظيف الوسوم عشان المطابقة تشتغل مع اختلاف الكتابة."""
    s = re.sub(r"<[^>]+>", " ", s or "")
    s = s.replace("&#8217;", "'").replace("&amp;", "&").replace("&#038;", "&").replace("&#8211;", "-")
    s = re.sub(r"[\u064B-\u0652\u0640]", "", s)  # تشكيل وتطويل
    s = re.sub(r"[أإآٱ]", "ا", s).replace("ى", "ي").replace("ة", "ه")
    return s.lower()


def alias_in_title(alias_norm: str, title_norm: str) -> bool:
    if re.search(r"[a-z]", alias_norm):
        return re.search(r"(?<![a-z0-9])" + re.escape(alias_norm) + r"(?![a-z0-9])", title_norm) is not None
    return alias_norm in title_norm


def fetch_recent_posts(source: dict, since_utc: datetime, max_pages: int = 5) -> tuple[list[dict], bool]:
    """كل المقالات المنشورة من since_utc (WordPress REST API، مفتوح ومن غير مفتاح).

    بيرجع (المقالات، هل المصدر رد بنجاح؟). لازم نفرّق بين "المصدر رد ومفيش أخبار"
    و"المصدر نفسه وقع" — التانية لازم تتقال في الرسالة.
    """
    posts = []
    ok = False
    for page in range(1, max_pages + 1):
        try:
            resp = requests.get(
                source["url"],
                params={
                    "after": since_utc.strftime("%Y-%m-%dT%H:%M:%S"),
                    "per_page": 100,
                    "page": page,
                    "orderby": "date",
                    "order": "desc",
                    "_fields": "date_gmt,title,excerpt,link",
                },
                timeout=15,
                headers={"User-Agent": "Mozilla/5.0 (halal-stock-scanner)"},
            )
        except Exception as exc:
            print(f"[WARN] تعذر سحب أخبار {source['name']}: {exc}")
            return posts, False
        if resp.status_code != 200:
            if page == 1:
                print(f"[WARN] {source['name']} رجع الحالة {resp.status_code}.")
                break
            if resp.status_code == 400:
                try:
                    if resp.json().get("code") == "rest_post_invalid_page_number":
                        break
                except (AttributeError, ValueError):
                    pass
            return posts, False
        try:
            batch = resp.json()
        except Exception:
            print(f"[WARN] {source['name']} رجع رد مش صالح (مش JSON).")
            return posts, False
        if not isinstance(batch, list):
            return posts, False
        ok = True
        if not batch:
            break
        for p in batch:
            try:
                ts = datetime.fromisoformat(p["date_gmt"]).replace(tzinfo=timezone.utc)
            except Exception:
                continue
            posts.append({
                "source": source["name"],
                "time": ts,
                "title": (p.get("title") or {}).get("rendered", ""),
                "excerpt": (p.get("excerpt") or {}).get("rendered", ""),
                "link": p.get("link", ""),
            })
        if len(batch) < 100:
            break
    return posts, ok


def headline_sentiment(text_norm: str) -> int:
    """عدد الكلمات الإيجابية - السلبية، بحد أقصى ±3. كلمات مفتاحية بسيطة (مش نموذج ذكاء اصطناعي)."""
    pos = sum(1 for w in POS_WORDS if normalize_text(w) in text_norm)
    neg = sum(1 for w in NEG_WORDS if normalize_text(w) in text_norm)
    return max(-3, min(3, pos - neg))


def score_news(stocks: list[dict], now_utc: datetime) -> tuple[dict, dict]:
    """يرجع ({الرمز: (درجة الأخبار من -100 إلى +100، ملخص، عدد الأخبار)}, حالة المصادر).

    مفيش خبر مطابق = (0، ...، 0) يعني محايد 50 بعد التحويل.
    الأخبار الأحدث أثقل (نص عمرها NEWS_HALF_LIFE_HOURS ساعة).
    """
    since = now_utc - timedelta(hours=NEWS_LOOKBACK_HOURS)
    posts = []
    sources_status = []
    for src in NEWS_SOURCES:
        got, ok = fetch_recent_posts(src, since)
        posts.extend(got)
        sources_status.append({"name": src["name"], "posts": len(got), "ok": ok})
        print(f"[INFO] {src['name']}: {len(got)} مقال (المصدر {'شغال' if ok else 'فشل'}).")
    print(f"[INFO] تم سحب {len(posts)} مقال خلال آخر {NEWS_LOOKBACK_HOURS:g} ساعة.")

    news_meta = {
        "ok": any(s["ok"] for s in sources_status),
        "sources": sources_status,
        "posts": len(posts),
        "failed": [s["name"] for s in sources_status if not s["ok"]],
    }

    prepared = [(p, normalize_text(p["title"]), normalize_text(p["title"] + " " + p["excerpt"])) for p in posts]
    results = {}
    for item in stocks:
        sym = item["symbol"]
        aliases = [normalize_text(a) for a in NEWS_ALIASES.get(sym, [])]
        matched = []
        for p, title_n, full_n in prepared:
            if p["time"] < since:
                continue
            if any(alias_in_title(a, title_n) for a in aliases):
                matched.append((p, headline_sentiment(full_n)))
        if not matched:
            results[sym] = (0, "لا توجد أخبار للسهم في آخر 36 ساعة (محايد 50).", 0)
            continue
        wsum = 0.0
        acc = 0.0
        for p, s in matched:
            age_h = max(0.0, (now_utc - p["time"]).total_seconds() / 3600.0)
            w = 0.5 ** (age_h / NEWS_HALF_LIFE_HOURS)
            acc += w * s * 33.0
            wsum += w
        score = int(round(max(-100.0, min(100.0, acc / wsum if wsum else 0.0))))
        top = max(matched, key=lambda m: m[0]["time"])[0]
        title = re.sub(r"<[^>]+>", "", top["title"]).replace("&#8217;", "'").replace("&amp;", "&").strip()
        results[sym] = (score, f"{title[:130]} ({top['source']}) | {len(matched)} خبر", len(matched))
    return results, news_meta


# ==============================================================================
# 3-ب. تحويل الدرجة المركبة لخمس فئات
# ==============================================================================
# الحدود الأربعة معرّفة فوق مرة واحدة. الفئة دي تصنيف، مش قاعدة دخول أو خروج.


def score_band(composite: int) -> tuple[str, str, str]:
    """يرجع (كود الفئة، الاسم بالعربي، الأيقونة)."""
    if composite >= BAND_STRONG_BUY:
        return "STRONG_BUY", "شراء قوي", "🟢🟢"
    if composite >= BAND_BUY:
        return "BUY", "شراء", "🟢"
    if composite <= BAND_STRONG_SELL:
        return "STRONG_SELL", "بيع قوي", "🔴🔴"
    if composite <= BAND_SELL:
        return "SELL", "بيع", "🔴"
    return "NEUTRAL", "محايد", "⚪"


def combine_scores(tech_score: int, news_score: int) -> int:
    """الدرجة المركبة = الفني + تعديل صغير من الأخبار (±NEWS_MAX_POINTS نقطة بحد أقصى).

    الأخبار مفيش بتسبق السعر (بيتسعّر في نفس اليوم) فوزنها صغير، ومن غير خبر
    الدرجة المركبة = الدرجة الفنية بالظبط، فحدود 72 و42 المختبرة تفضل على نفس المقياس.
    """
    news_norm = max(0, min(100, round((news_score + 100) / 2)))  # 0..100، ومحايد = 50
    return max(0, min(100, round(tech_score + NEWS_WEIGHT * (news_norm - 50))))


# ==============================================================================
# 4. الجلسة اللي الأرقام جاية منها (من وقت الشمعة، مش من وقت التشغيل)
# ==============================================================================
def previous_trading_day(day, cfg: dict):
    """آخر يوم تداول قبل اليوم ده."""
    d = day - timedelta(days=1)
    for _ in range(10):
        if d.weekday() in cfg["days"]:
            return d
        d -= timedelta(days=1)
    return d


def expected_session_date(now: datetime, cfg: dict):
    """الجلسة المتوقعة دلوقتي: جلسة النهاردة لو السوق فتح خلاص، وغير كده آخر جلسة قبله."""
    today = now.date()
    if today.weekday() in cfg["days"] and (now.hour, now.minute) >= cfg["open"]:
        return today
    return previous_trading_day(today, cfg)


def session_state(market_code: str, candle_time, now: datetime) -> dict:
    """حالة جلسة سوق واحد، مبنية على وقت آخر شمعة راجعة من المصدر (مش على وقت التشغيل)."""
    cfg = MARKET_SESSIONS.get(market_code, {})
    candle_cairo = candle_time.astimezone(CAIRO_TZ) if candle_time else None
    session_date = candle_cairo.date() if candle_cairo else None
    is_trading_day = now.weekday() in cfg.get("days", set())
    is_open = bool(cfg) and is_trading_day and cfg["open"] <= (now.hour, now.minute) < cfg["close"]
    expected = expected_session_date(now, cfg) if cfg else None
    stale = bool(session_date and expected and session_date < expected)
    return {
        "candle_cairo": candle_cairo,
        "session_date": session_date,
        "expected_date": expected,
        "is_open": is_open,
        "stale": stale,
        "has_stamp": candle_cairo is not None,
    }


def session_stamp_line(market_label: str, state: dict) -> str:
    """سطر تاريخ الجلسة + تحذير لو الأرقام مش من الجلسة الحالية."""
    if not state["has_stamp"]:
        return (f"📅 {market_label}: المصدر مارجعش وقت آخر شمعة، "
                f"فمفيش تاريخ جلسة مؤكد للأرقام دي.")
    d = state["session_date"]
    line = (f"📅 {market_label}: أرقام جلسة {d.isoformat()} (أحدث تاريخ متاح) "
            f"(أحدث شمعة 1H: {state['candle_cairo']:%H:%M} القاهرة)")
    if state["stale"]:
        line += (f"\n   ⚠️ دي مش أرقام جلسة النهاردة: أحدث شمعة متاحة من {d.isoformat()} "
                 f"والمفروض تكون من {state['expected_date'].isoformat()}.")
        if not state["is_open"]:
            line += " والسوق مقفول دلوقتي."
    elif not state["is_open"]:
        line += "\n   ⏸ السوق مقفول دلوقتي، والأرقام دي من آخر جلسة مفتوحة."
    return line


# ==============================================================================
# 5. بناء صفوف data.json وتجهيز التقرير
# ==============================================================================
def build_rows(stocks: list[dict], tech_map: dict, news_results: dict, news_meta: dict, is_egypt: bool) -> list[dict]:
    """يبني صف لكل سهم للرسالة وللموقع. مفيش أي تتبع صفقات ولا دخول/خروج هنا."""
    currency = "EGP" if is_egypt else "USD"
    curr_ar = "ج.م" if is_egypt else "$"
    market_code = "EGX33" if is_egypt else "US_HALAL"
    market_name = "EGX 33 Shariah" if is_egypt else "US Halal (AAOIFI)"

    rows = []
    news_coverage = "offline" if not news_meta["ok"] else "partial" if news_meta["failed"] else "full"
    for item in stocks:
        sym = item["symbol"]
        ta = tech_map.get(sym)
        if not ta:
            continue

        news_score, news_summary, news_count = news_results.get(
            sym, (0, "لا توجد أخبار للسهم (محايد 50).", 0))
        if news_coverage == "offline":
            news_score, news_summary, news_count = None, "مصادر الأخبار غير متاحة", 0
        elif news_coverage == "partial":
            news_summary = (news_summary if news_count else "مفيش خبر مطابق في البيانات المتاحة") + " | تغطية الأخبار ناقصة"
        tech_score = ta["tech_score"]
        composite = combine_scores(tech_score, news_score if news_score is not None else 0) if tech_score is not None else None
        band_code, band_ar, band_icon = score_band(composite) if composite is not None else (None, "الدرجة غير متاحة", "⚠️")

        rows.append({
            # حقول الموقع (data.json) زي ما هي
            "ticker": sym,
            "code": f"{sym}.CA" if is_egypt else f"{item['exchange']}:{sym}",
            "name": item["name"],
            "market": market_code,
            "currency": currency,
            "sector": item["sector"],
            "price": ta["price"],
            "candleAt": ta["candle_at"],
            "priceSession": ta["price_session"],
            "previousCloseSession": ta["baseline_session"],
            "priceDelayed": ta["price_delayed"],
            "changeAbs": ta["changeAbs"],
            "changePct": ta["changePct"],
            "techScore": ta["tech_score"],
            "newsScore": news_score,
            "newsCoverage": news_coverage,
            "missingTechnical": ta["missing_tech"],
            "scoreContributions": {**ta["tech_parts"], "news": composite - tech_score} if composite is not None else None,
            "newsCount": news_count,
            "analog": ANALOG.get(sym),
            "composite": composite,
            "band": band_code,
            "bandLabel": band_ar,
            "techSummary": ta["tech_summary"],
            "newsSummary": news_summary,
            # حقول إضافية للرسالة
            "market_code": market_code,
            "market_name": market_name,
            "currencyAr": curr_ar,
            "rsi": ta["rsi"],
            "tv_rec": ta["tv_rec"],
            "band_ar": band_ar,
            "band_icon": band_icon,
            "analog_text": analog_text(sym),
        })
    return rows


BAND_ORDER = [("STRONG_BUY", "🟢🟢 شراء قوي"), ("BUY", "🟢 شراء"), ("NEUTRAL", "⚪ محايد"),
              ("SELL", "🔴 بيع"), ("STRONG_SELL", "🔴🔴 بيع قوي")]


def band_summary(rows: list[dict]) -> str:
    """ملخص كل الأسهم حسب الفئة الخمسة (الرموز بس عشان الرسالة تفضل قصيرة)."""
    out = ["📊 تصنيف كل الأسهم:"]
    ranked = sorted((r for r in rows if r["composite"] is not None), key=lambda r: -r["composite"])
    for code, label in BAND_ORDER:
        syms = [f"{r['ticker']}({r['composite']})" for r in ranked if r.get("band") == code]
        out.append(f"{label} [{len(syms)}]: " + (" ".join(syms) if syms else "-"))
    return "\n".join(out)


def send_telegram_message(text: str) -> None:
    if not TG_BOT_TOKEN or not TG_CHAT_ID:
        print("[INFO] لم يتم ضبط TG_BOT_TOKEN أو TG_CHAT_ID.")
        print(text)
        return

    market = os.getenv("SCAN_MARKET")
    if market not in MARKETS or pick_slot(datetime.now(CAIRO_TZ), MARKETS[market])[0] is None:
        print("[INFO] لم يُرسل التقرير خارج جلسة التداول المحددة.")
        return

    url = f"https://api.telegram.org/bot{TG_BOT_TOKEN}/sendMessage"
    # حد تليجرام 4096 حرف للرسالة: نقسم على حدود الأسطر
    chunks, cur = [], ""
    for line in text.split("\n"):
        if len(cur) + len(line) + 1 > 3800 and cur:
            chunks.append(cur)
            cur = "\n".join(text.splitlines()[:4]) + "\n"
        cur += line + "\n"
    if cur.strip():
        chunks.append(cur)
    for chunk in chunks:
        try:
            resp = requests.post(url, json={"chat_id": TG_CHAT_ID, "text": chunk}, timeout=12)
            if resp.status_code == 200:
                print("[OK] تم إرسال تقرير تليجرام بنجاح.")
            else:
                print(f"[ERROR] فشل إرسال تليجرام: {resp.text}")
        except Exception as exc:
            print(f"[ERROR] خطأ أثناء الاتصال بتليجرام: {type(exc).__name__}")


def source_status_lines(egx_meta: dict, us_meta: dict, news_meta: dict, analog_error) -> list[str]:
    """سطر لكل مصدر: شغال ولا فشل. ده اللي بيمنع إن الفشل يبان كأنه سكوت."""
    lines = ["🔧 حالة المصادر:"]
    for label, meta in (("EGX", egx_meta), ("US", us_meta)):
        if meta["ok"]:
            extra = ""
            if meta["missing"]:
                extra = f"، ناقص {len(meta['missing'])}: {' '.join(meta['missing'])}"
            lines.append(f"• الأسعار {label} (TradingView): ✅ {meta['returned']}/{meta['requested']} سهم{extra}")
        else:
            lines.append(f"• الأسعار {label} (TradingView): ❌ فشل — {meta['error'] or 'مفيش رد من المصدر'}")

    parts = [f"{s['name']} {'✅' if s['ok'] else '❌'} {s['posts']} خبر" for s in news_meta["sources"]]
    if news_meta["ok"]:
        lines.append(f"• الأخبار: {' | '.join(parts)} — إجمالي {news_meta['posts']} خبر في آخر {NEWS_LOOKBACK_HOURS:g} ساعة")
        if news_meta["failed"]:
            lines.append(f"   ⚠️ مصدر أخبار فشل: {'، '.join(news_meta['failed'])} — التقييم مبني على الأخبار المتاحة بس.")
    else:
        names = "، ".join(s["name"] for s in news_meta["sources"])
        lines.append(f"• الأخبار: ❌ كل المصادر فشلت ({names}) — أي درجة متاحة فنية بس، "
                     f"والأخبار مش داخلة فيها خالص.")

    if analog_error:
        lines.append(f"• الحالات المشابهة: ❌ متعطلة — {analog_error}")
    else:
        lines.append(f"• الحالات المشابهة: ✅ شغالة على {len(ANALOG)} سهم مصري")
    return lines


def price_line(row):
    session = row["priceSession"] or "غير مؤكدة"
    delayed = " (بيانات متأخرة)" if row["priceDelayed"] else ""
    price = f"• السعر: {row['price']:.2f} {row['currencyAr']}{delayed} | جلسة السعر: {session}"
    if row["changePct"] is None:
        return price + " | التغيّر اليومي غير متاح"
    return (price + f" | تغيّر الجلسة عن إغلاق {row['previousCloseSession']}: "
            f"{row['changePct']:+.2f}%")


def market_section(rows: list[dict], meta: dict, market_label: str) -> list[str]:
    if not rows:
        return [f"\n❌ {market_label}: مفيش ترتيب — مصدر الأسعار مارجعش بيانات صالحة."]

    ranked = sorted((r for r in rows if r["composite"] is not None), key=lambda r: -r["composite"])
    missing = [r for r in rows if r["composite"] is None]
    qualified = [r for r in ranked if r["composite"] >= BAND_BUY]
    lines = [f"\n🏆 {market_label}: {len(ranked)} سهم اتقيّموا من {len(rows)} بسعر متاح"]
    for row in missing:
        lines.append(f"⚠️ {row['ticker']}: الدرجة غير متاحة ({'، '.join(row['missingTechnical'])})\n{price_line(row)}")
    if not qualified:
        if ranked:
            top = ranked[:3]
            top_txt = " | ".join(f"{r['ticker']} {r['composite']}" for r in top)
            lines.append(f"مفيش سهم عدّى حد الشراء ({BAND_BUY}). أعلى {len(top)}: {top_txt}")
        return lines

    lines.append(f"أسهم فوق حد الشراء ({BAND_BUY}):")
    for row in qualified[:8]:
        p = row["scoreContributions"]
        cap = f"، ضبط السقف {p['cap']:+d}" if p["cap"] else ""
        coverage = {"offline": " | درجة فنية فقط", "partial": " | تغطية الأخبار ناقصة"}.get(row["newsCoverage"], "")
        lines.append(
            f"\n{row['band_icon']} {row['band_ar']} - {row['ticker']} ({row['name']}) - {row['composite']}/100{coverage}\n"
            f"{price_line(row)} | RSI(1H): {row['rsi']} | TradingView: {row['tv_rec']}\n"
            f"• الفني {row['techScore']}: تصنيف {p['base']}، MACD {p['macd']:+d}، "
            f"EMA20 {p['ema20']:+d}، RSI {p['rsi']:+d}{cap} | تأثير الأخبار {p['news']:+d} نقطة\n"
            f"• الخبر: {row['newsSummary']}\n"
            f"• {row['analog_text']}"
        )
    if len(qualified) > 8:
        lines.append(f"\nوفيه {len(qualified) - 8} سهم كمان فوق {BAND_BUY}، كلهم في تصنيف الأسهم تحت.")
    return lines


def main() -> None:
    now = datetime.now(CAIRO_TZ)

    print("=== 1. سحب المؤشرات الفنية لمصر وأمريكا (طلبان فقط) ===")
    egx_tech, egx_meta = fetch_market_technicals(EGX33_SHARIAH_STOCKS, screener="egypt")
    us_tech, us_meta = fetch_market_technicals(US_HALAL_STOCKS, screener="america")

    print("=== 1-ب. الحالات المشابهة (بيانات يومية، الأسهم المصرية) ===")
    analog_error = None
    if analog is None:
        analog_error = "مكتبات الطبقة مش متاحة على السيرفر"
    else:
        try:
            ANALOG.update(analog.analog_stats([s["symbol"] for s in EGX33_SHARIAH_STOCKS]))
            print(f"[OK] طبقة الحالات المشابهة اشتغلت على {len(ANALOG)} سهم.")
        except Exception as exc:
            analog_error = f"{type(exc).__name__}: {exc}"
            print(f"[WARN] تعذر حساب الحالات المشابهة: {exc}")
        if not ANALOG and not analog_error:
            analog_error = "الطبقة رجعت من غير أي سهم (البيانات مش كفاية)"

    print("=== 2. سحب الأخبار وتحويلها لدرجة (أموال الغد + Daily News Egypt) ===")
    try:
        news_results, news_meta = score_news(
            EGX33_SHARIAH_STOCKS + US_HALAL_STOCKS, now.astimezone(timezone.utc))
    except Exception as exc:
        print(f"[WARN] تعذر حساب درجة الأخبار: {exc}")
        news_results = {}
        news_meta = {
            "ok": False,
            "sources": [{"name": s["name"], "posts": 0, "ok": False} for s in NEWS_SOURCES],
            "posts": 0,
            "failed": [s["name"] for s in NEWS_SOURCES],
        }

    egx_rows = build_rows(EGX33_SHARIAH_STOCKS, egx_tech, news_results, news_meta, True)
    us_rows = build_rows(US_HALAL_STOCKS, us_tech, news_results, news_meta, False)
    all_rows = egx_rows + us_rows

    egx_state = session_state("EGX33", egx_meta["candle_time"], now)
    us_state = session_state("US_HALAL", us_meta["candle_time"], now)

    if all_rows:
        with open("data.json", "w", encoding="utf-8") as f:
            json.dump({
                "updated_at": now.strftime("%Y-%m-%d %H:%M Cairo"),
                "sessions": {
                    "EGX33": egx_state["session_date"].isoformat() if egx_state["session_date"] else None,
                    "US_HALAL": us_state["session_date"].isoformat() if us_state["session_date"] else None,
                },
                "stocks": all_rows,
            }, f, ensure_ascii=False, indent=2)
        print(f"[OK] تم تحديث data.json ببيانات {len(all_rows)} سهماً.")

    lines = [
        "☪ رادار الأسهم الشرعية (Spot Only)",
        f"🕐 وقت التشغيل: {now:%Y-%m-%d %H:%M} القاهرة",
        session_stamp_line("EGX 33 Shariah", egx_state),
        session_stamp_line("US Halal", us_state),
        "",
    ]
    lines.extend(source_status_lines(egx_meta, us_meta, news_meta, analog_error))
    lines.extend(market_section(egx_rows, egx_meta, "EGX 33 Shariah"))
    lines.extend(market_section(us_rows, us_meta, "US Halal (AAOIFI)"))
    lines.append("")
    if all_rows:
        lines.append(band_summary(all_rows))
    else:
        lines.append("📊 تصنيف كل الأسهم: مفيش بيانات كفاية للتصنيف في الجولة دي.")
    lines.append("\nالفئات دي ترتيب للسهم في اللحظة دي، مش أمر تنفيذ ولا نصيحة بيع. والقرار عليك.")
    send_telegram_message("\n".join(lines))


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        # الفشل لازم يتقال، مش يسكت: رسالة فيها اسم الخطأ بدل تقرير فاضي.
        print(f"[ERROR] السكانر وقع: {type(exc).__name__}: {exc}")
        traceback.print_exc()
        try:
            send_telegram_message(
                "⚠️ السكانر وقع قبل ما يجهز التقرير.\n"
                "أرقام الجلسة: غير متاحة.\n"
                "يعني مفيش ترتيب ولا درجات للجولة دي."
            )
        except Exception:
            pass
        sys.exit(1)
