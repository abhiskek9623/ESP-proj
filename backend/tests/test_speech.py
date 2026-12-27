import asyncio
import base64

import httpx
import pytest
from fastapi.testclient import TestClient

from backend.app.main import app
from backend.app.providers.sarvam import SarvamClient, clear_tts_cache


@pytest.fixture(autouse=True)
def reset_tts_cache():
    clear_tts_cache()
    yield
    clear_tts_cache()


@pytest.mark.parametrize(
    ("lang", "expected_bcp47"),
    [("en", "en-IN"), ("hi", "hi-IN"), ("kn", "kn-IN"), ("te", "te-IN")],
)
def test_stt_transcribes_in_all_4_languages(lang, expected_bcp47):
    async def handler(request):
        assert request.headers["api-subscription-key"] == "sarvam-key"
        return httpx.Response(
            200,
            json={"transcript": "Bengaluru weather", "language_code": expected_bcp47},
        )

    sarvam_http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    with TestClient(app) as client:
        client.app.state.sarvam = SarvamClient(sarvam_http, api_key="sarvam-key")
        res = client.post(
            "/api/v1/speech/stt",
            data={"language": lang},
            files={"audio": ("clip.webm", b"fake-audio-bytes", "audio/webm")},
        )
    asyncio.run(sarvam_http.aclose())

    assert res.status_code == 200
    assert res.json() == {"text": "Bengaluru weather", "language": lang}


def test_stt_allows_up_to_2mb_and_rejects_over_2mb():
    async def handler(request):
        return httpx.Response(
            200, json={"transcript": "ok", "language_code": "en-IN"}
        )

    sarvam_http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    with TestClient(app) as client:
        client.app.state.sarvam = SarvamClient(sarvam_http, api_key="sarvam-key")
        ok_res = client.post(
            "/api/v1/speech/stt",
            data={"language": "en"},
            files={"audio": ("clip.webm", b"a" * 100_000, "audio/webm")},
        )
        too_big = client.post(
            "/api/v1/speech/stt",
            data={"language": "en"},
            files={"audio": ("clip.webm", b"a" * (2 * 1024 * 1024 + 1), "audio/webm")},
        )
    asyncio.run(sarvam_http.aclose())

    assert ok_res.status_code == 200
    assert too_big.status_code == 413
    assert too_big.json()["error"]["code"] == "PAYLOAD_TOO_LARGE"


def test_tts_synthesizes_and_caches_audio():
    call_count = 0
    raw_audio = b"ID3-fake-mp3"

    async def handler(request):
        nonlocal call_count
        call_count += 1
        return httpx.Response(
            200,
            json={"audios": [base64.b64encode(raw_audio).decode("ascii")]},
        )

    sarvam_http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    with TestClient(app) as client:
        client.app.state.sarvam = SarvamClient(sarvam_http, api_key="sarvam-key")
        res1 = client.post(
            "/api/v1/speech/tts",
            json={"text": "It is 22°C in Mysuru.", "language": "en"},
        )
        res2 = client.post(
            "/api/v1/speech/tts",
            json={"text": "It is 22°C in Mysuru.", "language": "en"},
        )
    asyncio.run(sarvam_http.aclose())

    assert res1.status_code == 200
    assert res1.content == raw_audio
    assert res2.status_code == 200
    assert res2.content == raw_audio
    assert call_count == 1


def test_speech_returns_standard_error_when_unconfigured_or_failed():
    async def handler(request):
        return httpx.Response(502)

    sarvam_http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    with TestClient(app) as client:
        client.app.state.sarvam = SarvamClient(sarvam_http, api_key="")
        unconf = client.post(
            "/api/v1/speech/tts", json={"text": "Hello", "language": "hi"}
        )
        client.app.state.sarvam = SarvamClient(sarvam_http, api_key="sarvam-key")
        failed = client.post(
            "/api/v1/speech/stt",
            data={"language": "te"},
            files={"audio": ("clip.webm", b"abc", "audio/webm")},
        )
    asyncio.run(sarvam_http.aclose())

    assert unconf.status_code == 503
    assert unconf.json()["error"]["code"] == "SPEECH_UNAVAILABLE"
    assert failed.status_code == 502
    assert failed.json()["error"]["code"] == "SPEECH_FAILED"
