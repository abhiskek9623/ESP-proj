"""Evaluate the 40-question dataset in backend/tests/questions.json against the real Gemini API."""
from __future__ import annotations

import asyncio
import json
import os
import sys
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import httpx
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from backend.app.providers.gemini import GeminiClient


QUESTIONS_PATH = ROOT / "backend" / "tests" / "questions.json"


async def main() -> int:
    load_dotenv(ROOT / ".env")
    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    if not api_key:
        print("ERROR: GEMINI_API_KEY is not set in .env or environment.")
        return 2

    questions = json.loads(QUESTIONS_PATH.read_text(encoding="utf-8"))
    tz = ZoneInfo("Asia/Kolkata")
    today = datetime.now(tz).date()
    today_iso = today.isoformat()
    tomorrow_iso = (today + timedelta(days=1)).isoformat()

    passed = 0
    async with httpx.AsyncClient(timeout=8.0) as http_client:
        gemini = GeminiClient(http_client, api_key=api_key)
        for q in questions:
            try:
                res = await gemini.understand_query(
                    message=q["message"],
                    conversation_context=[],
                    today_iso=today_iso,
                    timezone_name="Asia/Kolkata",
                    selected_place_name=None,
                    ui_language=q["language"],
                )
            except Exception as exc:
                print(f"[FAIL] {q['id']}: {exc}")
                continue

            intent_ok = res.intent == q["expected_intent"]
            exp_place = q["expected_place"]
            place_ok = (
                (exp_place is None and not res.place_english)
                or (
                    exp_place is not None
                    and res.place_english is not None
                    and exp_place.lower() in res.place_english.lower()
                )
            )
            exp_date = q["expected_date"]
            date_ok = True
            if exp_date == "today":
                date_ok = res.start_date in (None, today_iso)
            elif exp_date == "tomorrow":
                date_ok = res.start_date == tomorrow_iso
            elif exp_date == "this_week":
                date_ok = res.end_date is not None and res.end_date >= tomorrow_iso

            if intent_ok and place_ok and date_ok:
                passed += 1
                print(f"[PASS] {q['id']}")
            else:
                print(
                    f"[FAIL] {q['id']}: got intent={res.intent} place={res.place_english} "
                    f"dates={res.start_date}..{res.end_date} (expected {q['expected_intent']}, {exp_place}, {exp_date})"
                )

    print(f"\nScore: {passed}/{len(questions)} (target: 36+)")
    return 0 if passed >= 36 else 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
