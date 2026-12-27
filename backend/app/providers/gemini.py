from __future__ import annotations

import json
import os
from typing import Any, Literal

import httpx
from pydantic import BaseModel, ConfigDict, ValidationError

from backend.app.schemas.chat import ConversationItem, LanguageCode

GEMINI_BASE_URL = "https://generativelanguage.googleapis.com/v1beta/models"
DEFAULT_GEMINI_MODEL = "gemini-3.5-flash-lite"


class GeminiError(Exception):
    """Raised when Gemini is unconfigured, times out, or returns invalid output."""


class UnderstandingResult(BaseModel):
    model_config = ConfigDict(extra="ignore")

    is_weather: bool
    intent: Literal[
        "current_weather",
        "weather_forecast",
        "precipitation_forecast",
        "general_weather_summary",
        "greeting",
        "off_topic",
        "official_warning",
    ]
    place_english: str | None = None
    start_date: str | None = None
    end_date: str | None = None
    time_of_day: Literal[
        "now", "morning", "afternoon", "evening", "night", "all_day"
    ] | None = None
    language: LanguageCode = "en"


UNDERSTANDING_SCHEMA: dict[str, Any] = {
    "type": "OBJECT",
    "properties": {
        "is_weather": {"type": "BOOLEAN"},
        "intent": {
            "type": "STRING",
            "enum": [
                "current_weather",
                "weather_forecast",
                "precipitation_forecast",
                "general_weather_summary",
                "greeting",
                "off_topic",
                "official_warning",
            ],
        },
        "place_english": {"type": "STRING", "nullable": True},
        "start_date": {"type": "STRING", "nullable": True},
        "end_date": {"type": "STRING", "nullable": True},
        "time_of_day": {
            "type": "STRING",
            "nullable": True,
            "enum": ["now", "morning", "afternoon", "evening", "night", "all_day"],
        },
        "language": {"type": "STRING", "enum": ["en", "hi", "kn", "te"]},
    },
    "required": ["is_weather", "intent", "language"],
}

LANGUAGE_NAMES: dict[LanguageCode, str] = {
    "en": "English",
    "hi": "Hindi (Devanagari script)",
    "kn": "Kannada (Kannada script)",
    "te": "Telugu (Telugu script)",
}


class GeminiClient:
    def __init__(
        self,
        client: httpx.AsyncClient,
        *,
        api_key: str | None = None,
        model: str | None = None,
    ) -> None:
        self._client = client
        self._api_key = api_key if api_key is not None else os.getenv("GEMINI_API_KEY", "").strip()
        self._model = model or os.getenv("GEMINI_MODEL", DEFAULT_GEMINI_MODEL).strip() or DEFAULT_GEMINI_MODEL

    @property
    def is_configured(self) -> bool:
        return bool(self._api_key)

    async def understand_query(
        self,
        *,
        message: str,
        conversation_context: list[ConversationItem],
        today_iso: str,
        timezone_name: str,
        selected_place_name: str | None,
        ui_language: LanguageCode,
    ) -> UnderstandingResult:
        context_lines = [
            f"{item.role}: {item.content}" for item in conversation_context[-6:]
        ]
        prompt = (
            "You are a weather query parser for Weatherwise.\n"
            f"Today's date: {today_iso}\n"
            f"Reference timezone: {timezone_name}\n"
            f"UI selected language: {ui_language}\n"
            f"UI selected place name (if any, do not invent coordinates): {selected_place_name or 'None'}\n"
            f"Recent conversation:\n{chr(10).join(context_lines) if context_lines else 'None'}\n\n"
            "Extract structured fields for the latest user message.\n"
            "Rules:\n"
            "- Understand English, Hindi, Kannada, Telugu, and Romanized/code-mixed Indian languages.\n"
            "- Detect the user's language (en, hi, kn, te). If mixed Romanized Hindi/Kannada/Telugu, pick hi/kn/te if clear, else use UI language.\n"
            "- If the user asks for official weather warnings/alerts/cyclones, set intent='official_warning' and is_weather=true.\n"
            "- If it's a greeting (hi, hello, namaste, namaskara), set intent='greeting' and is_weather=false.\n"
            "- If unrelated to weather, set intent='off_topic' and is_weather=false.\n"
            "- Put any place named in the message (or carried over from a follow-up like 'and tomorrow?') into place_english in English spelling. Return null if no place is named or implied by follow-up.\n"
            "- Resolve start_date and end_date as YYYY-MM-DD relative to today's date.\n"
            f"Latest user message: {message}"
        )

        body = {
            "contents": [{"parts": [{"text": prompt}]}],
            "generationConfig": {
                "responseMimeType": "application/json",
                "responseSchema": UNDERSTANDING_SCHEMA,
            },
        }
        raw_text = await self._generate(body)
        try:
            data = json.loads(raw_text)
            return UnderstandingResult.model_validate(data)
        except (json.JSONDecodeError, ValidationError, TypeError) as exc:
            raise GeminiError("Gemini returned invalid structured JSON.") from exc

    async def phrase_answer(
        self,
        *,
        message: str,
        language: LanguageCode,
        facts: dict[str, Any],
    ) -> str:
        target_lang = LANGUAGE_NAMES[language]
        prompt = (
            f"Write a helpful weather answer in {target_lang} using ONLY the facts JSON below.\n"
            "Rules:\n"
            "- Keep it to 2-3 short sentences.\n"
            "- Always use ASCII digits 0-9 for numbers.\n"
            "- NEVER invent or extrapolate any number not present in the facts JSON.\n"
            "- If the user asks for advice (umbrella, clothing, travel), base it strictly on the forecast numbers in the facts.\n"
            "- Mention Open-Meteo as the forecast source briefly.\n\n"
            f"User question: {message}\n"
            f"Facts JSON:\n{json.dumps(facts, ensure_ascii=False)}"
        )
        body = {"contents": [{"parts": [{"text": prompt}]}]}
        text = (await self._generate(body)).strip()
        if not text:
            raise GeminiError("Gemini returned an empty answer.")
        return text

    async def _generate(self, body: dict[str, Any]) -> str:
        if not self._api_key:
            raise GeminiError("GEMINI_API_KEY is not configured.")

        url = f"{GEMINI_BASE_URL}/{self._model}:generateContent"
        headers = {
            "Content-Type": "application/json",
            "x-goog-api-key": self._api_key,
        }

        last_exc: Exception | None = None
        for attempt in range(2):
            try:
                response = await self._client.post(url, json=body, headers=headers)
                if response.status_code in (429, 500, 502, 503, 504):
                    last_exc = GeminiError(f"Gemini returned HTTP {response.status_code}.")
                    if attempt == 0 and response.status_code != 429:
                        continue
                    raise last_exc
                if not response.is_success:
                    raise GeminiError(f"Gemini returned HTTP {response.status_code}.")
                payload = response.json()
                candidates = payload.get("candidates") or []
                parts = candidates[0]["content"]["parts"]
                return str(parts[0]["text"])
            except (httpx.TimeoutException, httpx.RequestError) as exc:
                last_exc = exc
                if attempt == 0:
                    continue
                raise GeminiError("Gemini request failed or timed out.") from exc
            except (KeyError, IndexError, TypeError, ValueError) as exc:
                raise GeminiError("Gemini response had an unexpected format.") from exc

        raise GeminiError("Gemini request failed.") from last_exc
