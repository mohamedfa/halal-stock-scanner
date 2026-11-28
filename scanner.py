#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
رادار الأسهم الحلال ومحرك إشارات ثاندر (EGX 33 Shariah & US Halal - Spot Only)
- يسحب مؤشرات TradingView في طلبين مجمعين (get_multiple_analysis).
- يحلل أخبار جميع الأسهم في طلب Gemini API واحد.
- يحفظ كل النتائج في data.json لتحديث موقع GitHub Pages تلقائياً.
- يرسل الإشارات القوية إلى تليجرام.
"""

from datetime import datetime, timezone, timedelta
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
]

US_HALAL_STOCKS = [
    {"symbol": "AVGO", "exchange": "NASDAQ", "sector": "أشباه الموصلات والذكاء الاصطناعي", "name": "Broadcom Inc. (برودكوم)", "query": "Broadcom AVGO stock AI"},
    {"symbol": "SPUS", "exchange": "AMEX",   "sector": "صندوق S&P 500 الشرعي", "name": "SP Funds S&P 500 Sharia ETF", "query": "SPUS ETF S&P 500"},
    {"symbol": "LLY",  "exchange": "NYSE",   "sector": "رعاية صحية وأدوية", "name": "Eli Lilly & Co. (إيلي ليلي)", "query": "Eli Lilly LLY stock"},
    {"symbol": "TSLA", "exchange": "NASDAQ", "sector": "سيارات كهربائية وطاقة", "name": "Tesla Inc. (تسلا)", "query": "Tesla TSLA stock"},
    {"symbol": "AAPL", "exchange": "NASDAQ", "sector": "تكنولوجيا وإلكترونيات", "name": "Apple Inc. (أبل)", "query": "Apple AAPL stock"},
    {"symbol": "NVDA", "exchange": "NASDAQ", "sector": "أشباه الموصلات والذكاء الاصطناعي", "name": "NVIDIA Corp. (إنفيديا)", "query": "NVIDIA NVDA stock"},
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
# 3. سحب الأخبار وتحليلها في طلب Gemini واحد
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
    output = {sym: local_keyword_sentiment(hl) for sym, hl in news_map.items()}
    stocks_with_news = {sym: hl for sym, hl in news_map.items() if hl}

    if not stocks_with_news or not GEMINI_API_KEY or not HAS_GENAI:
        return output

    lines = [f"{sym}: " + " | ".join(hl) for sym, hl in stocks_with_news.items()]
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
        print(f"[WARN] تعذر تحليل Gemini المجمع، تم استخدام المحلل المحلي: {exc}")

    return output


# ==============================================================================
# 4. بناء بيانات الموقع data.json وإرسال تقرير تليجرام
# ==============================================================================
def build_dashboard_and_signals(stocks: list[dict], tech_map: dict, news_results: dict, is_egypt: bool) -> tuple[list[dict], list[dict]]:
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

        news_score, news_summary = news_results.get(sym, (50, "لا توجد أخبار جديدة."))
        normalized_news = max(0, min(100, round((news_score + 100) / 2)))
        composite = round(ta["tech_score"] * TECH_WEIGHT + normalized_news * NEWS_WEIGHT)

        dashboard_rows.append({
            "ticker": sym,
            "code": f"{sym}.CA" if is_egypt else f"{item['exchange']}:{sym}",
            "name": item["name"],
            "market": market_code,
            "currency": currency,
            "sector": item["sector"],
            "price": ta["price"],
            "changeAbs": ta["changeAbs"],
            "changePct": ta["changePct"],
            "techScore": ta["tech_score"],
            "newsScore": news_score,
            "techSummary": ta["tech_summary"],
            "newsSummary": news_summary,
        })

        if composite >= 72:
            sig_type = "BUY"
            sig_ar = "🟢 شراء فوري (Buy Spot)"
        elif composite <= 42:
            sig_type = "SELL"
            sig_ar = "🔴 جني أرباح / بيع ما تملكه (لا تشترِ)"
        else:
            continue

        price = ta["price"]
        actionable_signals.append({
            "symbol": sym,
            "name": item["name"],
            "market": market_name,
            "currency": curr_ar,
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

    return dashboard_rows, actionable_signals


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

    egx_rows, egx_sigs = build_dashboard_and_signals(EGX33_SHARIAH_STOCKS, egx_tech, news_results, is_egypt=True)
    us_rows, us_sigs = build_dashboard_and_signals(US_HALAL_STOCKS, us_tech, news_results, is_egypt=False)

    all_rows = egx_rows + us_rows
    if all_rows:
        cairo_tz = timezone(timedelta(hours=2))
        now_cairo = datetime.now(cairo_tz).strftime("%Y-%m-%d %H:%M Cairo")
        with open("data.json", "w", encoding="utf-8") as f:
            json.dump({"updated_at": now_cairo, "stocks": all_rows}, f, ensure_ascii=False, indent=2)
        print(f"[OK] تم تحديث data.json ببيانات {len(all_rows)} سهماً بتاريخ {now_cairo}.")

    actionable_signals = sorted(egx_sigs + us_sigs, key=lambda x: x["composite"], reverse=True)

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
                elif pnl_pct >= 2.0 and st["techScore"] >= 70:
                    adv = f"🟢 استمر وارفع الوقف إلى {buy_p:.2f}"
                else:
                    adv = "🔵 احتفاظ ومراقبة"
                portfolio_lines.append(
                    f"• {sym} ({qty:g} سهم @ {buy_p:.2f} -> {cur_p:.2f} {c}) | {pnl_pct:+.2f}% ({pnl_val:+.2f} {c})\n  القرار: {adv}"
                )
        except Exception as exc:
            print(f"[WARN] تعذر قراءة portfolio.json: {exc}")

    if not actionable_signals and not portfolio_lines:
        send_telegram_message(
            "☪ رادار الأسهم الشرعية (ثاندر): لا توجد إشارات شراء أو بيع حاسمة في هذه الجولة؛ جميع الأسهم في منطقة المراقبة."
        )
        return

    lines = ["☪ تقرير إشارات الأسهم الشرعية الفورية (منصة ثاندر - Spot Only)\n"]
    if portfolio_lines:
        lines.append("💼 متابعة محفظتك الحالية وقراراتك:")
        lines.extend(portfolio_lines)
        lines.append("────────────────────")
    for sig in actionable_signals[:8]:
        c = sig["currency"]
        if sig["signal_type"] == "BUY":
            price_block = (
                f"• سعر الدخول (Entry): {sig['price']} {c}\n"
                f"• هدف البيع (TP +{TAKE_PROFIT_PCT}%): {sig['tp_price']} {c}\n"
                f"• وقف الخسارة (SL -{STOP_LOSS_PCT}%): {sig['sl_price']} {c}\n"
            )
        else:
            price_block = f"• السعر الحالي: {sig['price']} {c} (تنبيه خروج للمالك فقط)\n"

        lines.append(
            f"{sig['signal_ar']}\n"
            f"• السهم: {sig['name']} ({sig['symbol']}) [{sig['market']}]\n"
            f"• الدرجة المركبة: {sig['composite']}/100 (فني: {sig['tech_score']} | أخبار: {sig['news_score']})\n"
            f"{price_block}"
            f"• RSI(1H): {sig['rsi']} | TradingView: {sig['tv_rec']}\n"
            f"• الخبر: {sig['news_summary']}\n"
            f"────────────────────"
        )

    send_telegram_message("\n".join(lines))


if __name__ == "__main__":
    main()
