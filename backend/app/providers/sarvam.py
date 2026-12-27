from __future__ import annotations

import base64
import os
from typing import Any

import httpx

from backend.app.schemas.chat import LanguageCode

SARVAM_STT_URL = "https://api.sarvam.ai/speech-to-text"
SARVAM_TTS_URL = "https://api.sarvam.ai/text-to-speech"

BCP47_BY_LANG: dict[LanguageCode, str] = {
    "en": "en-IN",
    "hi": "hi-IN",
    "kn": "kn-IN",
    "te": "te-IN",
}
LANG_BY_BCP47: dict[str, LanguageCode] = {v: k for k, v in BCP47_BY_LANG.items()}

_tts_cache: dict[tuple[str, LanguageCode], tuple[bytes, str]] = {}


def clear_tts_cache() -> None:
    _tts_cache.clear()


class SarvamError(Exception):
    """Base error for Sarvam speech requests."""


class SarvamUnconfigured(SarvamError):
    pass


class SarvamRateLimited(SarvamError):
    pass


class SarvamTimeout(SarvamError):
    pass


class SarvamClient:
    def __init__(
        self,
        client: httpx.AsyncClient,
        *,
        api_key: str | None = None,
    ) -> None:
        self._client = client
        self._api_key = api_key if api_key is not None else os.getenv("SARVAM_API_KEY", "").strip()

    @property
    def is_configured(self) -> bool:
        return bool(self._api_key)

    async def transcribe(
        self,
        *,
        audio_bytes: bytes,
        filename: str,
        content_type: str,
        language: LanguageCode,
    ) -> tuple[str, LanguageCode]:
        if not self._api_key:
            raise SarvamUnconfigured("SARVAM_API_KEY is not configured.")
        if not audio_bytes:
            raise SarvamError("Audio recording is empty.")

        bcp47 = BCP47_BY_LANG[language]
        files = {
            "file": (filename or "recording.webm", audio_bytes, content_type or "audio/webm"),
        }
        data = {
            "model": "saaras:v4",
            "mode": "transcribe",
            "language_code": bcp47,
        }
        headers = {"api-subscription-key": self._api_key}

        try:
            response = await self._client.post(
                SARVAM_STT_URL, files=files, data=data, headers=headers
            )
        except httpx.TimeoutException as exc:
            raise SarvamTimeout("Speech-to-text request timed out.") from exc
        except httpx.RequestError as exc:
            raise SarvamError("Speech-to-text service could not be reached.") from exc

        if response.status_code == 429:
            raise SarvamRateLimited("Speech-to-text rate limit reached.")
        if not response.is_success:
            raise SarvamError(f"Speech-to-text failed with HTTP {response.status_code}.")

        try:
            payload: dict[str, Any] = response.json()
            transcript = str(payload.get("transcript") or "").strip()
            detected_code = str(payload.get("language_code") or bcp47)
            detected_lang: LanguageCode = LANG_BY_BCP47.get(detected_code, language)
        except (ValueError, TypeError) as exc:
            raise SarvamError("Speech-to-text returned an invalid response.") from exc

        return transcript, detected_lang

    async def synthesize(
        self, *, text: str, language: LanguageCode
    ) -> tuple[bytes, str]:
        clean_text = text.strip()
        if not clean_text:
            raise SarvamError("Text for speech synthesis cannot be empty.")

        cache_key = (clean_text, language)
        if cache_key in _tts_cache:
            return _tts_cache[cache_key]

        if not self._api_key:
            raise SarvamUnconfigured("SARVAM_API_KEY is not configured.")

        payload = {
            "text": clean_text[:2500],
            "language_code": BCP47_BY_LANG[language],
            "model": "bulbul:v4-flash",
            "output_audio_codec": "mp3",
            "enable_preprocessing": True,
        }
        headers = {
            "Content-Type": "application/json",
            "api-subscription-key": self._api_key,
        }

        try:
            response = await self._client.post(
                SARVAM_TTS_URL, json=payload, headers=headers
            )
        except httpx.TimeoutException as exc:
            raise SarvamTimeout("Text-to-speech request timed out.") from exc
        except httpx.RequestError as exc:
            raise SarvamError("Text-to-speech service could not be reached.") from exc

        if response.status_code == 429:
            raise SarvamRateLimited("Text-to-speech rate limit reached.")
        if not response.is_success:
            raise SarvamError(f"Text-to-speech failed with HTTP {response.status_code}.")

        try:
            body: dict[str, Any] = response.json()
            audios = body.get("audios") or []
            audio_bytes = base64.b64decode(audios[0])
        except (ValueError, IndexError, TypeError) as exc:
            raise SarvamError("Text-to-speech returned an invalid audio payload.") from exc

        result = (audio_bytes, "audio/mpeg")
        _tts_cache[cache_key] = result
        return result
