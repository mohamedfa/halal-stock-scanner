#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
رادار الأسهم الحلال ومحرك إشارات ثاندر (EGX 33 Shariah & US Halal - Spot Only)
الإصدار المحدّث:
- سحب مؤشرات TradingView في طلبين مجمعين فقط (get_multiple_analysis) لمنع خطأ 429.
- تجميع أخبار الأسهم في طلب واحد لـ Gemini API لتفادي حد الـ 5 طلبات/دقيقة في الباقة المجانية.
- إصلاح وتنقية توكن تليجرام تلقائياً.
"""

import json
import os
import re
import urllib.parse
import xml.etree.ElementTree as ET
import requests
from tradingview_ta import get_multiple_analysis, Interval

try:
    from google import genai
    HAS_GENAI = True
except ImportError:
    HAS_GENAI = False

# ==============================================================================
# 1. القائمة البيضاء المغلقة للأسهم المتوافقة مع الشريعة (Long / Spot Only)
# ==============================================================================
EGX33_SHARIAH_STOCKS = [
    {"symbol": "EGAS", "exchange": "EGX", "name": "غاز مصر", "query": "غاز مصر EGAS سهم"},
    {"symbol": "PHDC", "exchange": "EGX", "name": "بالم هيلز للتعمير", "query": "بالم هيلز PHDC سهم"},
    {"symbol": "AMOC", "exchange": "EGX", "name": "الإسكندرية للزيوت المعدنية أموك", "query": "أموك AMOC سهم"},
    {"symbol": "FAIT", "exchange": "EGX", "name": "بنك فيصل الإسلامي المصري", "query": "بنك فيصل الإسلامي FAIT"},
    {"symbol": "MPCO", "exchange": "EGX", "name": "المنصورة للدواجن", "query": "المنصورة للدواجن MPCO"},
    {"symbol": "ATQA", "exchange": "EGX", "name": "مصر الوطنية للصلب عتاقة", "query": "حديد عتاقة ATQA"},
    {"symbol": "ORWE", "exchange": "EGX", "name": "النساجون الشرقيون", "query": "النساجون الشرقيون ORWE"},
    {"symbol": "ETEL", "exchange": "EGX", "name": "المصرية للاتصالات", "query": "المصرية للاتصالات ETEL"},
    {"symbol": "EFIH", "exchange": "EGX", "name": "إي فاينانس", "query": "إي فاينانس EFIH سهم"},
    {"symbol": "EFID", "exchange": "EGX", "name": "إيديتا للصناعات الغذائية", "query": "إيديتا EFID سهم"},
    {"symbol": "ARCC", "exchange": "EGX", "name": "العربية للأسمنت", "query": "العربية للأسمنت ARCC"},
    {"symbol": "ORAS", "exchange": "EGX", "name": "أوراسكوم كونستراكشون", "query": "أوراسكوم كونستراكشون ORAS"},
    {"symbol": "ETRS", "exchange": "EGX", "name": "إيجيترانس", "query": "إيجيترانس ETRS سهم"},
    {"symbol": "ORHD", "exchange": "EGX", "name": "أوراسكوم للتنمية مصر", "query": "أوراسكوم للتنمية ORHD"},
    {"symbol": "MTIE", "exchange": "EGX", "name": "إم إم جروب MTI", "query": "إم إم جروب MTIE"},
    {"symbol": "ACGC", "exchange": "EGX", "name": "العربية لحليج الأقطان", "query": "العربية لحليج الأقطان ACGC"},
    {"symbol": "OCDI", "exchange": "EGX", "name": "سوديك", "query": "سوديك OCDI سهم"},
    {"symbol": "SKPC", "exchange": "EGX", "name": "سيدي كرير للبتروكيماويات", "query": "سيدي كرير SKPC سهم"},
]

US_HALAL_STOCKS = [
    {"symbol": "AVGO", "exchange": "NASDAQ", "name": "Broadcom Inc.", "query": "Broadcom AVGO stock AI"},
    {"symbol": "SPUS", "exchange": "AMEX",   "name": "SP Funds S&P 500 Sharia ETF", "query": "SPUS ETF S&P 500"},
    {"symbol": "LLY",  "exchange": "NYSE",   "name": "Eli Lilly & Co.", "query": "Eli Lilly LLY stock"},
    {"symbol": "TSLA", "exchange": "NASDAQ", "name": "Tesla Inc.", "query": "Tesla TSLA stock"},
    {"symbol": "AAPL", "exchange": "NASDAQ", "name": "Apple Inc.", "query": "Apple AAPL stock"},
    {"symbol": "NVDA", "exchange": "NASDAQ", "name": "NVIDIA Corp.", "query": "NVIDIA NVDA stock"},
]

TECH_WEIGHT = float(os.getenv("TECH_WEIGHT", "0.55"))
NEWS_WEIGHT = float(os.getenv("NEWS_WEIGHT", "0.45"))
TAKE_PROFIT_PCT = float(os.getenv("TAKE_PROFIT_PCT", "4.5"))
STOP_LOSS_PCT = float(os.getenv("STOP_LOSS_PCT", "2.0"))

GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "").strip()
TG_BOT_TOKEN = os.getenv("TG_BOT_TOKEN", "").strip()
if TG_BOT_TOKEN.lower().startswith("bot"):
    TG_BOT_TOKEN = TG_BOT_TOKEN[3:].strip()
TG_CHAT_ID = os.getenv("TG_CHAT_ID", "").strip()


# ==============================================================================
# 2. سحب المؤشرات الفنية في طلب واحد لكل سوق (لمنع خطأ 429)
# ==============================================================================
def fetch_market_technicals(stocks: list[dict], screener: str) -> dict[str, dict]:
    """يسحب مؤشرات كل أسهم السوق في طلب HTTP واحد عبر get_multiple_analysis."""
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
            print(f"[WARN] لا توجد بيانات TradingView حالياً لـ {key}")
            continue

        ind = analysis.indicators
        close_price = float(ind.get("close") or 0.0)
        if close_price <= 0:
            continue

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

        results[s["symbol"]] = {
            "price": round(close_price, 2),
            "rsi": round(rsi, 1),
            "tv_rec": rec,
            "tech_score": max(5, min(98, int(tech_score))),
        }

    return results


# ==============================================================================
# 3. سحب الأخبار من Google News RSS وتحليلها في طلب واحد بـ Gemini
# ==============================================================================
def fetch_latest_news_rss(search_query: str, lang: str = "ar", country: str = "EG", max_items: int = 2) -> list[str]:
    encoded_q = urllib.parse.quote(search_query)
    hl = f"{lang}-{country}" if lang == "en" else "ar"
    ceid = f"{country}:{lang}"
    rss_url = f"https://news.google.com/rss/search?q={encoded_q}&hl={hl}&gl={country}&ceid={ceid}"

    headlines = []
    try:
        resp = requests.get(rss_url, timeout=10, headers={"User-Agent": "Mozilla/5.0"})
        if resp.status_code == 200:
            root = ET.fromstring(resp.content)
            for item in root.findall(".//item")[:max_items]:
                title_el = item.find("title")
                if title_el is not None and title_el.text:
                    headlines.append(title_el.text.strip())
    except Exception:
        pass
    return headlines


def local_keyword_sentiment(headlines: list[str]) -> tuple[int, str]:
    if not headlines:
        return 50, "لا توجد أخبار طارئة اليوم؛ الاعتماد على المؤشرات الفنية."

    joined = " ".join(headlines).lower()
    pos_words = [
        "ارتفاع", "نمو", "أرباح", "توزيعات", "توسع", "قفزة", "إيجابي", "عقود", "صعود",
        "surge", "growth", "beat", "bullish", "upgrade", "record", "rally", "gain"
    ]
    neg_words = [
        "تراجع", "انخفاض", "خسائر", "تحقيق", "هبوط", "ضغوط", "سلبي", "إيقاف",
        "drop", "fall", "investigation", "risk", "downgrade", "miss", "loss", "selloff"
    ]

    score = 50
    for w in pos_words:
        if w in joined:
            score += 12
    for w in neg_words:
        if w in joined:
            score -= 15

    return max(-90, min(95, score)), headlines[0][:140]


def batch_analyze_news_with_gemini(news_map: dict[str, list[str]]) -> dict[str, tuple[int, str]]:
    """يحلل أخبار جميع الأسهم في طلب واحد فقط لتجنب تجاوز حد 5 طلبات/دقيقة في Gemini المجاني."""
    output = {sym: local_keyword_sentiment(hl) for sym, hl in news_map.items()}
    stocks_with_news = {sym: hl for sym, hl in news_map.items() if hl}

    if not stocks_with_news or not GEMINI_API_KEY or not HAS_GENAI:
        return output

    lines = []
    for sym, hl in stocks_with_news.items():
        lines.append(f"{sym}: " + " | ".join(hl))

    prompt = (
        "أنت محلل مالي للأسهم الشرعية (تداول فوري Spot فقط).\n"
        "قيّم أثر الأخبار التالية لكل سهم من حيث الزخم القصير، وأرجع JSON فقط بهذا الشكل:\n"
        '{"SYMBOL": {"score": 75, "summary": "ملخص قصير بالعربية"}}\n'
        "حيث score رقم صحيح من -100 إلى 100.\n\n"
        + "\n".join(lines)
    )

    try:
        client = genai.Client(api_key=GEMINI_API_KEY)
        resp = client.models.generate_content(model="gemini-2.5-flash", contents=prompt)
        raw_text = (resp.text or "").strip()
        match = re.search(r"\{.*\}", raw_text, re.DOTALL)
        if match:
            parsed = json.loads(match.group(0))
            for sym, val in parsed.items():
                if sym in output and isinstance(val, dict):
                    sc = int(val.get("score", output[sym][0]))
                    sm = str(val.get("summary", output[sym][1])).strip()
                    output[sym] = (max(-100, min(100, sc)), sm or output[sym][1])
            print("[OK] تم تحليل أخبار جميع الأسهم في طلب Gemini واحد بنجاح.")
    except Exception as exc:
        print(f"[WARN] تعذر تحليل Gemini المجمع، تم استخدام المحلل المحلي بنجاح: {exc}")

    return output


# ==============================================================================
# 4. دمج النتائج وإرسال تقرير تليجرام
# ==============================================================================
def build_signals(stocks: list[dict], tech_map: dict, news_results: dict, is_egypt: bool) -> list[dict]:
    currency = "ج.م" if is_egypt else "$"
    market_name = "EGX 33 Shariah" if is_egypt else "US Halal (AAOIFI)"
    signals = []

    for item in stocks:
        sym = item["symbol"]
        ta = tech_map.get(sym)
        if not ta:
            continue

        news_score, news_summary = news_results.get(sym, (50, ""))
        normalized_news = max(0, min(100, round((news_score + 100) / 2)))
        composite = round(ta["tech_score"] * TECH_WEIGHT + normalized_news * NEWS_WEIGHT)

        if composite >= 72:
            sig_type = "BUY"
            sig_ar = "🟢 شراء فوري (Buy Spot)"
        elif composite <= 42:
            sig_type = "SELL"
            sig_ar = "🔴 جني أرباح / بيع ما تملكه"
        else:
            continue

        price = ta["price"]
        signals.append({
            "symbol": sym,
            "name": item["name"],
            "market": market_name,
            "currency": currency,
            "price": price,
            "tp_price": round(price * (1 + TAKE_PROFIT_PCT / 100.0), 2),
            "sl_price": round(price * (1 - STOP_LOSS_PCT / 100.0), 2),
            "rsi": ta["rsi"],
            "tv_rec": ta["tv_rec"],
            "tech_score": ta["tech_score"],
            "news_score": news_score,
            "news_summary": news_summary,
            "composite": composite,
            "signal_type": sig_type,
            "signal_ar": sig_ar,
        })
    return signals


def send_telegram_message(text: str) -> None:
    if not TG_BOT_TOKEN or not TG_CHAT_ID:
        print("[INFO] لم يتم ضبط TG_BOT_TOKEN أو TG_CHAT_ID.")
        print(text)
        return

    url = f"https://api.telegram.org/bot{TG_BOT_TOKEN}/sendMessage"
    try:
        resp = requests.post(url, json={"chat_id": TG_CHAT_ID, "text": text}, timeout=12)
        if resp.status_code == 200:
            print("[OK] تم إرسال تنبيه الإشارات إلى تليجرام بنجاح.")
        else:
            print(f"[ERROR] فشل إرسال تليجرام: {resp.text}")
    except Exception as exc:
        print(f"[ERROR] خطأ أثناء الاتصال بتليجرام: {exc}")


def main() -> None:
    print("=== 1. سحب المؤشرات الفنية لمصر وأمريكا (طلبان فقط) ===")
    egx_tech = fetch_market_technicals(EGX33_SHARIAH_STOCKS, screener="egypt")
    us_tech = fetch_market_technicals(US_HALAL_STOCKS, screener="america")

    print("=== 2. سحب الأخبار وتحليلها في طلب Gemini واحد ===")
    news_map = {}
    for s in EGX33_SHARIAH_STOCKS:
        news_map[s["symbol"]] = fetch_latest_news_rss(s["query"], lang="ar", country="EG")
    for s in US_HALAL_STOCKS:
        news_map[s["symbol"]] = fetch_latest_news_rss(s["query"], lang="en", country="US")

    news_results = batch_analyze_news_with_gemini(news_map)

    actionable_signals = (
        build_signals(EGX33_SHARIAH_STOCKS, egx_tech, news_results, is_egypt=True)
        + build_signals(US_HALAL_STOCKS, us_tech, news_results, is_egypt=False)
    )
    actionable_signals.sort(key=lambda x: x["composite"], reverse=True)

    if not actionable_signals:
        send_telegram_message(
            "☪ رادار الأسهم الشرعية (ثاندر): لا توجد إشارات شراء أو بيع حاسمة في هذه الجولة؛ جميع الأسهم في منطقة المراقبة."
        )
        return

    lines = ["☪ تقرير إشارات الأسهم الشرعية الفورية (منصة ثاندر - Spot Only)\n"]
    for sig in actionable_signals[:8]:
        c = sig["currency"]
        lines.append(
            f"{sig['signal_ar']}\n"
            f"• السهم: {sig['name']} ({sig['symbol']}) [{sig['market']}]\n"
            f"• الدرجة المركبة: {sig['composite']}/100 (فني: {sig['tech_score']} | أخبار: {sig['news_score']})\n"
            f"• سعر الدخول (Entry): {sig['price']} {c}\n"
            f"• هدف البيع (TP +{TAKE_PROFIT_PCT}%): {sig['tp_price']} {c}\n"
            f"• وقف الخسارة (SL -{STOP_LOSS_PCT}%): {sig['sl_price']} {c}\n"
            f"• RSI(1H): {sig['rsi']} | TradingView: {sig['tv_rec']}\n"
            f"• الخبر: {sig['news_summary']}\n"
            f"────────────────────"
        )

    send_telegram_message("\n".join(lines))


if __name__ == "__main__":
    main()
