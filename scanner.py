#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
رادار الأسهم الحلال ومحرك إشارات ثاندر (EGX 33 Shariah & US Halal - Spot Only)
- يسحب مؤشرات TradingView في طلبين مجمعين (get_multiple_analysis).
- يسحب أخبار أموال الغد وDaily News Egypt، يحوّلها لرقم، ويدمجها بوزن صغير مع الدرجة الفنية.
- يحفظ كل النتائج في data.json لتحديث موقع GitHub Pages تلقائياً.
- يرسل الإشارات القوية إلى تليجرام.
- يتتبع الصفقات المفتوحة في positions.json حتى يعرف متى يخرج منها بدل ما يبعت
  إشارة بيع لكل سهم درجته واطية حتى لو مش ماسكه.

قواعد الإشارة (النسخة اللي اتاختبرت على البيانات التاريخية):
  • دخول عند الدرجة المركبة >= 72، وصفقة واحدة مفتوحة لكل سهم في نفس الوقت.
  • خروج عند الدرجة المركبة <= 42، أو عند هدف +15%، أو وقف -7%، أو بعد 60 شمعة (1H).
  • 89% من الصفقات في الاختبار خرجت بإشارة الدرجة، والهدف 15% اتحقق في 7.5% بس،
    وده سبب إن الهدف الصغير 4.5% والوقف 2% كانوا بيقتلوا النظام.
"""

from datetime import datetime, timezone, timedelta
import json
import os
import re
import requests
from tradingview_ta import get_multiple_analysis, Interval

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
except Exception:  # احتياط لو المنطقة الزمنية مش متاحة على الجهاز
    CAIRO_TZ = timezone(timedelta(hours=2))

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

# --- قواعد الإشارة (النسخة المختبرة: هدف 15% / وقف 7% / خروج بالدرجة أو بالمدة) ---
ENTRY_SCORE = int(os.getenv("ENTRY_SCORE", "72"))
EXIT_SCORE = int(os.getenv("EXIT_SCORE", "42"))
TAKE_PROFIT_PCT = float(os.getenv("TAKE_PROFIT_PCT", "15.0"))
STOP_LOSS_PCT = float(os.getenv("STOP_LOSS_PCT", "7.0"))
MAX_HOLD_CANDLES = int(os.getenv("MAX_HOLD_CANDLES", "60"))
POSITIONS_FILE = os.getenv("POSITIONS_FILE", "positions.json")

# مواعيد التداول بتوقيت القاهرة، عشان نحسب الشمعات (1H) اللي الصفقة قعدتها فعلاً
# من غير ما نحسب الليل والأجازات. weekday: الإثنين = 0 ... الأحد = 6.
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
def fetch_market_technicals(stocks: list[dict], screener: str) -> dict[str, dict]:
    results = {}
    symbols = [f"{s['exchange']}:{s['symbol']}".upper() for s in stocks]
    try:
        bulk_data = get_multiple_analysis(
            screener=screener,
            interval=Interval.INTERVAL_1_HOUR,
            symbols=symbols
        )
    except Exception as exc:
        print(f"[WARN] تعذر السحب المجمع من TradingView لسوق {screener}: {exc}")
        return results

    for s in stocks:
        key = f"{s['exchange']}:{s['symbol']}".upper()
        analysis = bulk_data.get(key)
        if not analysis:
            continue

        ind = analysis.indicators
        close_price = float(ind.get("close") or 0.0)
        if close_price <= 0:
            continue

        open_price = float(ind.get("open") or close_price)
        change_pct = float(ind.get("change") if ind.get("change") is not None else ((close_price - open_price) / open_price * 100 if open_price else 0.0))
        change_abs = close_price - (close_price / (1 + change_pct / 100.0)) if (1 + change_pct / 100.0) != 0 else 0.0

        rsi = float(ind.get("RSI") or 50.0)
        macd = float(ind.get("MACD.macd") or 0.0)
        macd_sig = float(ind.get("MACD.signal") or 0.0)
        ema20 = float(ind.get("EMA20") or close_price)
        rec = analysis.summary.get("RECOMMENDATION", "NEUTRAL")

        base_map = {
            "STRONG_BUY": 85,
            "BUY": 74,
            "NEUTRAL": 52,
            "SELL": 35,
            "STRONG_SELL": 20,
        }
        tech_score = base_map.get(rec, 50)
        if macd > macd_sig:
            tech_score += 6
        if close_price >= ema20:
            tech_score += 4
        if 30 <= rsi <= 45:
            tech_score += 5
        elif rsi >= 75:
            tech_score -= 8

        tech_score = max(5, min(98, int(tech_score)))
        macd_text = "تقاطع MACD إيجابي" if macd > macd_sig else "زخم MACD هابط"
        ema_text = "أعلى EMA20" if close_price >= ema20 else "أدنى EMA20"

        results[s["symbol"]] = {
            "price": round(close_price, 2),
            "changeAbs": round(change_abs, 2),
            "changePct": round(change_pct, 2),
            "rsi": round(rsi, 1),
            "tv_rec": rec,
            "tech_score": tech_score,
            "tech_summary": f"توصية TradingView ({rec}) | RSI(1H): {round(rsi, 1)} | {macd_text} | السعر {ema_text}."
        }

    return results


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


def fetch_recent_posts(source: dict, since_utc: datetime, max_pages: int = 5) -> list[dict]:
    """كل المقالات المنشورة من since_utc (WordPress REST API، مفتوح ومن غير مفتاح)."""
    posts = []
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
            break
        if resp.status_code != 200:
            # 400 على صفحة بعد آخر صفحة معناها انتهت النتائج
            if page == 1:
                print(f"[WARN] {source['name']} رجع الحالة {resp.status_code}.")
            break
        try:
            batch = resp.json()
        except Exception:
            break
        if not isinstance(batch, list) or not batch:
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
    return posts


def headline_sentiment(text_norm: str) -> int:
    """عدد الكلمات الإيجابية - السلبية، بحد أقصى ±3. كلمات مفتاحية بسيطة (مش نموذج ذكاء اصطناعي)."""
    pos = sum(1 for w in POS_WORDS if normalize_text(w) in text_norm)
    neg = sum(1 for w in NEG_WORDS if normalize_text(w) in text_norm)
    return max(-3, min(3, pos - neg))


def score_news(stocks: list[dict], now_utc: datetime) -> dict[str, tuple[int, str, int]]:
    """يرجع {الرمز: (درجة الأخبار من -100 إلى +100، ملخص، عدد الأخبار المطابقة)}.

    مفيش خبر مطابق = (0، ...، 0) يعني محايد 50 بعد التحويل، مش 75 زي النسخة القديمة.
    الأخبار الأحدث أثقل (نص عمرها NEWS_HALF_LIFE_HOURS ساعة)، لأن الاختبار أثبت إن السعر
    بيتسعّر في يوم الخبر نفسه.
    """
    since = now_utc - timedelta(hours=NEWS_LOOKBACK_HOURS)
    posts = []
    for src in NEWS_SOURCES:
        posts.extend(fetch_recent_posts(src, since))
    print(f"[INFO] تم سحب {len(posts)} مقال خلال آخر {NEWS_LOOKBACK_HOURS:g} ساعة.")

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
    return results


# ==============================================================================
# 3-ب. تحويل الدرجة المركبة لخمس فئات
# ==============================================================================
BAND_STRONG_BUY = int(os.getenv("BAND_STRONG_BUY", "90"))
BAND_BUY = ENTRY_SCORE   # 72: نفس حد الدخول المختبر
BAND_SELL = EXIT_SCORE   # 42: نفس حد الخروج المختبر
BAND_STRONG_SELL = int(os.getenv("BAND_STRONG_SELL", "32"))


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
# 4. تتبع الصفقات المفتوحة (positions.json) وحساب مدة الصفقة بالشمعات
# ==============================================================================
def load_positions(path: str = None) -> dict:
    path = path or POSITIONS_FILE
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, dict):
            return data
        print(f"[WARN] ملف {path} مش بالشكل المتوقع (dict)؛ هبدأ من جديد.")
    except FileNotFoundError:
        print(f"[INFO] مفيش ملف {path}؛ أول تشغيل هيبدأ تتبع صفقات جديد.")
    except Exception as exc:
        print(f"[WARN] تعذر قراءة {path}: {exc}")
    return {}


def save_positions(positions: dict, path: str = None) -> None:
    path = path or POSITIONS_FILE
    try:
        with open(path, "w", encoding="utf-8") as f:
            json.dump(positions, f, ensure_ascii=False, indent=2, sort_keys=True)
        print(f"[OK] تم حفظ {len(positions)} صفقة مفتوحة في {path}.")
    except Exception as exc:
        print(f"[ERROR] تعذر حفظ {path}: {exc}")


def parse_dt(value) -> datetime | None:
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(str(value))
    except Exception:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=CAIRO_TZ)
    return dt


def count_trading_hours(start: datetime, end: datetime, market_code: str) -> float:
    """عدد ساعات التداول بين وقتين = عدد شمعات 1H اللي الصفقة قعدتها فعلاً.

    الشمعة الواحدة على فريم الساعة = ساعة تداول واحدة، فبنستثني الليل والأجازات
    بدل ما نحسب الوقت الكامل على الساعة (اللي هيكمّل 60 شمعة في ٣ أيام غلط).
    """
    cfg = MARKET_SESSIONS.get(market_code)
    if end <= start:
        return 0.0
    if not cfg:
        return (end - start).total_seconds() / 3600.0

    start_c = start.astimezone(CAIRO_TZ)
    end_c = end.astimezone(CAIRO_TZ)
    total = 0.0
    day = start_c.date()
    last_day = end_c.date()
    guard = 0
    while day <= last_day and guard < 400:
        guard += 1
        if day.weekday() in cfg["days"]:
            win_start = datetime(day.year, day.month, day.day, cfg["open"][0], cfg["open"][1], tzinfo=CAIRO_TZ)
            win_end = datetime(day.year, day.month, day.day, cfg["close"][0], cfg["close"][1], tzinfo=CAIRO_TZ)
            lo = max(start_c, win_start)
            hi = min(end_c, win_end)
            if hi > lo:
                total += (hi - lo).total_seconds() / 3600.0
        day += timedelta(days=1)
    return total


# ==============================================================================
# 5. بناء بيانات الموقع data.json وإشارات الدخول والخروج
# ==============================================================================
def build_dashboard_and_signals(stocks: list[dict], tech_map: dict, news_results: dict,
                                is_egypt: bool, positions: dict, now: datetime) -> tuple[list[dict], list[dict]]:
    currency = "EGP" if is_egypt else "USD"
    curr_ar = "ج.م" if is_egypt else "$"
    market_code = "EGX33" if is_egypt else "US_HALAL"
    market_name = "EGX 33 Shariah" if is_egypt else "US Halal (AAOIFI)"

    dashboard_rows = []
    actionable_signals = []

    for item in stocks:
        sym = item["symbol"]
        ta = tech_map.get(sym)
        if not ta:
            continue

        news_score, news_summary, news_count = news_results.get(sym, (0, "لا توجد أخبار للسهم (محايد 50).", 0))
        composite = combine_scores(ta["tech_score"], news_score)
        band_code, band_ar, band_icon = score_band(composite)
        price = ta["price"]

        dashboard_rows.append({
            "ticker": sym,
            "code": f"{sym}.CA" if is_egypt else f"{item['exchange']}:{sym}",
            "name": item["name"],
            "market": market_code,
            "currency": currency,
            "sector": item["sector"],
            "price": price,
            "changeAbs": ta["changeAbs"],
            "changePct": ta["changePct"],
            "techScore": ta["tech_score"],
            "newsScore": news_score,
            "newsCount": news_count,
            "analog": ANALOG.get(sym),
            "composite": composite,
            "band": band_code,
            "bandLabel": band_ar,
            "techSummary": ta["tech_summary"],
            "newsSummary": news_summary,
        })

        base = {
            "symbol": sym,
            "name": item["name"],
            "market": market_name,
            "market_code": market_code,
            "currency": curr_ar,
            "price": price,
            "rsi": ta["rsi"],
            "tv_rec": ta["tv_rec"],
            "tech_score": ta["tech_score"],
            "news_score": news_score,
            "news_summary": news_summary,
            "news_count": news_count,
            "analog_text": analog_text(sym),
            "composite": composite,
            "band": band_code,
            "band_ar": band_ar,
            "band_icon": band_icon,
        }

        position = positions.get(sym)

        if position:
            # ===== فيه صفقة مفتوحة على السهم: نشوف هل خرجنا ولا لسه =====
            entry_price = float(position.get("entry_price") or 0.0)
            entry_time = parse_dt(position.get("entry_time"))
            pnl_pct = ((price - entry_price) / entry_price * 100) if entry_price > 0 else 0.0
            candles_held = count_trading_hours(entry_time, now, market_code) if entry_time else 0.0

            exit_reason = None
            if entry_price > 0 and pnl_pct >= TAKE_PROFIT_PCT:
                exit_reason = f"وصلت للهدف +{TAKE_PROFIT_PCT:g}%"
            elif entry_price > 0 and pnl_pct <= -STOP_LOSS_PCT:
                exit_reason = f"كسرت وقف الخسارة -{STOP_LOSS_PCT:g}%"
            elif composite <= EXIT_SCORE:
                exit_reason = f"الدرجة المركبة نزلت لـ{composite} (حد الخروج {EXIT_SCORE})"
            elif candles_held >= MAX_HOLD_CANDLES:
                exit_reason = f"قعدت {int(candles_held)} شمعة (الحد {MAX_HOLD_CANDLES} شمعة 1H)"

            if exit_reason:
                actionable_signals.append({
                    **base,
                    "tp_price": round(entry_price * (1 + TAKE_PROFIT_PCT / 100.0), 2) if entry_price else None,
                    "sl_price": round(entry_price * (1 - STOP_LOSS_PCT / 100.0), 2) if entry_price else None,
                    "signal_type": "SELL",
                    "signal_ar": f"{band_icon} {band_ar} - خروج من الصفقة (بيع ما تملكه)",
                    "kind": "EXIT",
                    "exit_reason": exit_reason,
                    "entry_price": entry_price,
                    "entry_time": position.get("entry_time"),
                    "pnl_pct": round(pnl_pct, 2),
                    "candles_held": int(candles_held),
                })
                positions.pop(sym, None)
            continue

        # ===== مفيش صفقة على السهم: إشارة دخول لو الدرجة عدّت الحد =====
        if composite >= ENTRY_SCORE:
            actionable_signals.append({
                **base,
                "tp_price": round(price * (1 + TAKE_PROFIT_PCT / 100.0), 2),
                "sl_price": round(price * (1 - STOP_LOSS_PCT / 100.0), 2),
                "signal_type": "BUY",
                "signal_ar": f"{band_icon} {band_ar} - دخول (Buy Spot)",
                "kind": "ENTRY",
                "entry_price": price,
                "entry_time": now.isoformat(timespec="seconds"),
                "pnl_pct": 0.0,
                "candles_held": 0,
            })
            positions[sym] = {
                "symbol": sym,
                "name": item["name"],
                "market": market_code,
                "entry_price": price,
                "entry_time": now.isoformat(timespec="seconds"),
                "entry_score": composite,
                "tp_price": round(price * (1 + TAKE_PROFIT_PCT / 100.0), 2),
                "sl_price": round(price * (1 - STOP_LOSS_PCT / 100.0), 2),
            }

    return dashboard_rows, actionable_signals


BAND_ORDER = [("STRONG_BUY", "🟢🟢 شراء قوي"), ("BUY", "🟢 شراء"), ("NEUTRAL", "⚪ محايد"),
              ("SELL", "🔴 بيع"), ("STRONG_SELL", "🔴🔴 بيع قوي")]


def band_summary(rows: list[dict]) -> str:
    """ملخص كل الأسهم حسب الفئة الخمسة (الرموز بس عشان الرسالة تفضل قصيرة)."""
    out = ["📊 تصنيف كل الأسهم:"]
    for code, label in BAND_ORDER:
        syms = [f"{r['ticker']}({r['composite']})" for r in sorted(rows, key=lambda r: -r["composite"]) if r.get("band") == code]
        out.append(f"{label} [{len(syms)}]: " + (" ".join(syms) if syms else "-"))
    return "\n".join(out)


def send_telegram_message(text: str) -> None:
    if not TG_BOT_TOKEN or not TG_CHAT_ID:
        print("[INFO] لم يتم ضبط TG_BOT_TOKEN أو TG_CHAT_ID.")
        print(text)
        return

    url = f"https://api.telegram.org/bot{TG_BOT_TOKEN}/sendMessage"
    # حد تليجرام 4096 حرف للرسالة: نقسم على حدود الأسطر
    chunks, cur = [], ""
    for line in text.split("\n"):
        if len(cur) + len(line) + 1 > 3800 and cur:
            chunks.append(cur)
            cur = ""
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
            print(f"[ERROR] خطأ أثناء الاتصال بتليجرام: {exc}")


def main() -> None:
    now = datetime.now(CAIRO_TZ)
    positions = load_positions()

    print("=== 1. سحب المؤشرات الفنية لمصر وأمريكا (طلبان فقط) ===")
    egx_tech = fetch_market_technicals(EGX33_SHARIAH_STOCKS, screener="egypt")
    us_tech = fetch_market_technicals(US_HALAL_STOCKS, screener="america")

    print("=== 1-ب. الحالات المشابهة (بيانات يومية، الأسهم المصرية) ===")
    if analog is not None:
        try:
            ANALOG.update(analog.analog_stats([s["symbol"] for s in EGX33_SHARIAH_STOCKS]))
            print(f"[OK] طبقة الحالات المشابهة اشتغلت على {len(ANALOG)} سهم.")
        except Exception as exc:
            print(f"[WARN] تعذر حساب الحالات المشابهة: {exc}")

    print("=== 2. سحب الأخبار وتحويلها لدرجة (أموال الغد + Daily News Egypt) ===")
    try:
        news_results = score_news(EGX33_SHARIAH_STOCKS + US_HALAL_STOCKS, now.astimezone(timezone.utc))
    except Exception as exc:
        print(f"[WARN] تعذر حساب درجة الأخبار، الكل محايد: {exc}")
        news_results = {}

    egx_rows, egx_sigs = build_dashboard_and_signals(EGX33_SHARIAH_STOCKS, egx_tech, news_results, True, positions, now)
    us_rows, us_sigs = build_dashboard_and_signals(US_HALAL_STOCKS, us_tech, news_results, False, positions, now)

    all_rows = egx_rows + us_rows
    if all_rows:
        now_cairo = now.strftime("%Y-%m-%d %H:%M Cairo")
        with open("data.json", "w", encoding="utf-8") as f:
            json.dump({"updated_at": now_cairo, "stocks": all_rows}, f, ensure_ascii=False, indent=2)
        print(f"[OK] تم تحديث data.json ببيانات {len(all_rows)} سهماً بتاريخ {now_cairo}.")

    actionable_signals = sorted(egx_sigs + us_sigs, key=lambda x: (x["kind"] != "EXIT", -x["composite"]))
    save_positions(positions)

    # متابعة محفظة المستخدم الفعلية (من سر MY_PORTFOLIO المشفّر أولاً، أو من ملف portfolio.json)
    portfolio_lines = []
    raw_portfolio_env = os.getenv("MY_PORTFOLIO", "").strip()
    holdings = []
    if raw_portfolio_env:
        try:
            holdings = json.loads(raw_portfolio_env)
        except Exception as exc:
            print(f"[WARN] تعذر قراءة سر MY_PORTFOLIO: {exc}")
    elif os.path.exists("portfolio.json"):
        try:
            with open("portfolio.json", "r", encoding="utf-8") as pf:
                holdings = json.load(pf)
        except Exception as exc:
            print(f"[WARN] تعذر قراءة portfolio.json: {exc}")

    if holdings:
        try:
            row_map = {r["ticker"]: r for r in all_rows}
            for h in holdings:
                sym = str(h.get("symbol", "")).upper()
                qty = float(h.get("qty", 0))
                buy_p = float(h.get("buy_price", 0))
                st = row_map.get(sym)
                if not st or qty <= 0 or buy_p <= 0:
                    continue
                cur_p = float(st["price"])
                pnl_pct = ((cur_p - buy_p) / buy_p) * 100
                pnl_val = (cur_p - buy_p) * qty
                c = "ج.م" if st["currency"] == "EGP" else "$"
                if pnl_pct >= TAKE_PROFIT_PCT:
                    adv = "🟢 بيع لجني الربح (وصلت للهدف)"
                elif pnl_pct <= -STOP_LOSS_PCT:
                    adv = "🔴 بيع فوري لوقف الخسارة"
                elif st.get("composite", 100) <= EXIT_SCORE:
                    adv = f"🟠 خروج احترازي (الدرجة المركبة {st['composite']} تحت {EXIT_SCORE})"
                elif pnl_pct >= 2.0 and st["techScore"] >= 70:
                    adv = f"🟢 استمر وارفع الوقف إلى {buy_p:.2f}"
                else:
                    adv = "🔵 احتفاظ ومراقبة"
                portfolio_lines.append(
                    f"• {sym} ({qty:g} سهم @ {buy_p:.2f} -> {cur_p:.2f} {c}) | {pnl_pct:+.2f}% ({pnl_val:+.2f} {c})\n  القرار: {adv}"
                )
        except Exception as exc:
            print(f"[WARN] تعذر قراءة portfolio.json: {exc}")

    lines = [f"☪ تقرير الأسهم الشرعية (ثاندر - Spot Only) | {now.strftime('%Y-%m-%d %H:%M')} القاهرة\n"]
    if portfolio_lines:
        lines.append("💼 متابعة محفظتك الحالية وقراراتك:")
        lines.extend(portfolio_lines)
        lines.append("────────────────────")

    exit_signals = [s for s in actionable_signals if s["kind"] == "EXIT"]
    entry_signals = [s for s in actionable_signals if s["kind"] == "ENTRY"]

    for sig in exit_signals:
        c = sig["currency"]
        lines.append(
            f"{sig['signal_ar']}\n"
            f"• السهم: {sig['name']} ({sig['symbol']}) [{sig['market']}]\n"
            f"• سبب الخروج: {sig['exit_reason']}\n"
            f"• دخول: {sig['entry_price']} {c} -> الحالي: {sig['price']} {c} ({sig['pnl_pct']:+.2f}%)\n"
            f"• الدرجة المركبة: {sig['composite']}/100 [{sig['band_ar']}] (فني: {sig['tech_score']} | أخبار: {sig['news_score']:+d})\n"
            f"• مدة الصفقة: {sig['candles_held']} شمعة (1H)\n"
            f"────────────────────"
        )

    for sig in entry_signals[:8]:
        c = sig["currency"]
        lines.append(
            f"{sig['signal_ar']}\n"
            f"• السهم: {sig['name']} ({sig['symbol']}) [{sig['market']}]\n"
            f"• الدرجة المركبة: {sig['composite']}/100 [{sig['band_ar']}] (فني: {sig['tech_score']} | أخبار: {sig['news_score']:+d})\n"
            f"• سعر الدخول (Entry): {sig['price']} {c}\n"
            f"• هدف البيع (TP +{TAKE_PROFIT_PCT:g}%): {sig['tp_price']} {c}\n"
            f"• وقف الخسارة (SL -{STOP_LOSS_PCT:g}%): {sig['sl_price']} {c}\n"
            f"• الخروج كمان لو الدرجة نزلت ≤ {EXIT_SCORE} أو بعد {MAX_HOLD_CANDLES} شمعة (1H)\n"
            f"• RSI(1H): {sig['rsi']} | TradingView: {sig['tv_rec']}\n"
            f"• الخبر: {sig['news_summary']}\n"
            f"• {sig['analog_text']}\n"
            f"────────────────────"
        )

    if not exit_signals and not entry_signals:
        lines.append(f"لا إشارات دخول أو خروج في هذه الجولة؛ {len(positions)} صفقة مفتوحة تحت المراقبة.\n")

    lines.append(band_summary(all_rows))
    lines.append("\nالفئات ترتيب مش ضمان، والقرار والتنفيذ على ثاندر عليك.")
    send_telegram_message("\n".join(lines))


if __name__ == "__main__":
    main()
