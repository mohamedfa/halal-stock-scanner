#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
بوابة الجلسات: بتتأكد إن السكانر بيشتغل جوّه ساعات التداول بس، ومرة واحدة لكل سلوت.

الجدول بيبعث محاولات بتوقيت UTC. البوابة بتحسب جلسة القاهرة من zoneinfo،
وتحفظ وقت كل فترة تشغيل في state/last_slots.json قبل إرسال التقرير.

الاستخدام:
  python3 slot_gate.py            # يعرض القرار من غير ما يكتب حاجة
  python3 slot_gate.py --claim    # ياخد السلوت ويكتبه في ملف الحالة (اللي بيستخدمه الوركفلو)
  python3 slot_gate.py --now 2026-12-15T10:20 --claim   # للتجربة بوقت ثابت
"""

import json
import os
import sys
from datetime import datetime, timedelta

try:
    from zoneinfo import ZoneInfo
    CAIRO = ZoneInfo("Africa/Cairo")
except Exception:  # احتياط لو المنطقة الزمنية مش متاحة
    from datetime import timezone as _tz
    CAIRO = _tz(timedelta(hours=2))

# مواعيد الجلسات والسلوتات بتوقيت القاهرة. weekday: الإثنين = 0 ... الأحد = 6.
MARKETS = {
    "EGX33": {
        "label": "البورصة المصرية",
        "days": {6, 0, 1, 2, 3},          # الأحد - الخميس
        "open": (10, 0),
        "close": (14, 30),
        "slots": [(10, 15), (12, 15), (14, 0)],
    },
    "US_HALAL": {
        "label": "السوق الأمريكي",
        "days": {0, 1, 2, 3, 4},          # الإثنين - الجمعة
        "open": (16, 30),
        "close": (23, 0),
        "slots": [(17, 0), (20, 0), (22, 30)],
    },
}

STATE_PATH = os.getenv("SLOT_STATE_FILE", "state/last_slots.json")


def load_state(path: str) -> dict:
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        if not isinstance(data, dict):
            raise ValueError("Invalid scanner slot state")
        return data
    except FileNotFoundError:
        return {}


def save_state(path: str, state: dict) -> None:
    folder = os.path.dirname(path)
    if folder:
        os.makedirs(folder, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, indent=2, sort_keys=True)
    print(f"[OK] اتسجلت السلوتات في {path}: {state}")


def pick_slot(now: datetime, cfg: dict):
    """يرجع (slot_id, سبب التخطي). slot_id = None معناها مفيش تشغيل دلوقتي."""
    if now.weekday() not in cfg["days"]:
        return None, f"مش يوم تداول ({cfg['label']})"
    hhmm = (now.hour, now.minute)
    if not (cfg["open"] <= hhmm < cfg["close"]):
        return None, f"بره ساعات التداول ({cfg['label']}: {cfg['open'][0]:02d}:{cfg['open'][1]:02d}-{cfg['close'][0]:02d}:{cfg['close'][1]:02d} القاهرة)"
    started = [s for s in cfg["slots"] if s <= hhmm]
    if not started:
        return None, f"لسه قبل أول سلوت ({cfg['label']})"
    slot = max(started)
    return f"{now.date().isoformat()}T{slot[0]:02d}:{slot[1]:02d}", None


def main() -> int:
    claim = "--claim" in sys.argv
    now_arg = None
    if "--now" in sys.argv:
        now_arg = sys.argv[sys.argv.index("--now") + 1]
    now = datetime.fromisoformat(now_arg).replace(tzinfo=CAIRO) if now_arg else datetime.now(CAIRO)

    state = load_state(STATE_PATH)
    claimed = []
    skipped = []

    print(f"[INFO] الوقت دلوقتي: {now:%Y-%m-%d %H:%M} القاهرة ({now:%A})")
    for market, cfg in MARKETS.items():
        slot_id, why = pick_slot(now, cfg)
        if slot_id is None:
            skipped.append(f"{market}: {why}")
            continue
        if state.get(market) == slot_id:
            skipped.append(f"{market}: السلوت {slot_id} اشتغل خلاص")
            continue
        claimed.append((market, slot_id))
        state[market] = slot_id

    for line in skipped:
        print(f"[SKIP] {line}")
    for market, slot_id in claimed:
        print(f"[RUN ] {market}: سلوت {slot_id}")

    run = bool(claimed)
    if claim and run:
        save_state(STATE_PATH, state)
    elif run:
        print("[INFO] من غير --claim: مفيش أي كتابة في ملف الحالة.")

    github_output = os.getenv("GITHUB_OUTPUT")
    if github_output:
        with open(github_output, "a", encoding="utf-8") as f:
            f.write(f"run={'true' if run else 'false'}\n")
            f.write("markets=" + ",".join(m for m, _ in claimed) + "\n")
            f.write("slots=" + ";".join(f"{m}={s}" for m, s in claimed) + "\n")

    if not run:
        print("[INFO] مفيش تشغيل في الجولة دي، والسكانر مش هيشتغل.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
