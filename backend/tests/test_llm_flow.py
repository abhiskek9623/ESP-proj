import asyncio
import json
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import httpx
import pytest
from fastapi.testclient import TestClient

from backend.app.main import app
from backend.app.providers.gemini import GeminiClient
from backend.app.providers.open_meteo import OpenMeteoProvider
from backend.app.services.chat import clear_chat_cache
from backend.app.services.grounding import verify_numbers_grounded


FIXTURES = Path(__file__).parent / "fixtures"
QUESTIONS_PATH = Path(__file__).parent / "questions.json"


def load_fixture(name: str) -> dict:
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


@pytest.fixture(autouse=True)
def reset_cache():
    clear_chat_cache()
    yield
    clear_chat_cache()


def test_questions_json_has_40_questions_10_per_language():
    questions = json.loads(QUESTIONS_PATH.read_text(encoding="utf-8"))
    assert len(questions) == 40
    counts = {"en": 0, "hi": 0, "kn": 0, "te": 0}
    for item in questions:
        counts[item["language"]] += 1
        assert item["message"]
        assert item["expected_intent"]
    assert counts == {"en": 10, "hi": 10, "kn": 10, "te": 10}


def test_gemini_flow_answers_and_never_sends_coordinates():
    geocoding = load_fixture("open_meteo_geocoding_bengaluru.json")
    forecast = load_fixture("open_meteo_forecast_bengaluru.json")
    gemini_prompts: list[str] = []

    async def om_handler(request):
        if "geocoding-api" in request.url.host:
            return httpx.Response(200, json=geocoding)
        return httpx.Response(200, json=forecast)

    async def gemini_handler(request):
        payload = json.loads(request.content.decode("utf-8"))
        prompt_text = payload["contents"][0]["parts"][0]["text"]
        gemini_prompts.append(prompt_text)
        # Ensure generationConfig never sets temperature, top_p, or top_k
        gen_cfg = payload.get("generationConfig", {})
        assert "temperature" not in gen_cfg
        assert "topP" not in gen_cfg
        assert "topK" not in gen_cfg

        if "responseSchema" in gen_cfg:
            return httpx.Response(
                200,
                json={
                    "candidates": [
                        {
                            "content": {
                                "parts": [
                                    {
                                        "text": json.dumps(
                                            {
                                                "is_weather": True,
                                                "intent": "current_weather",
                                                "place_english": None,
                                                "start_date": None,
                                                "end_date": None,
                                                "time_of_day": "now",
                                                "language": "hi",
                                            }
                                        )
                                    }
                                ]
                            }
                        }
                    ]
                },
            )
        return httpx.Response(
            200,
            json={
                "candidates": [
                    {
                        "content": {
                            "parts": [
                                {
                                    "text": "बेंगलुरु में अभी तापमान 21.6 °C है। स्रोत: Open-Meteo।"
                                }
                            ]
                        }
                    }
                ]
            },
        )

    om_client = httpx.AsyncClient(transport=httpx.MockTransport(om_handler))
    gem_client = httpx.AsyncClient(transport=httpx.MockTransport(gemini_handler))
    with TestClient(app) as client:
        client.app.state.open_meteo = OpenMeteoProvider(om_client)
        client.app.state.gemini = GeminiClient(gem_client, api_key="test-key")
        response = client.post(
            "/api/v1/chat",
            json={
                "message": "अभी मौसम कैसा है?",
                "language": "hi",
                "location": {
                    "latitude": 12.97194,
                    "longitude": 77.59369,
                    "place_name": "Bengaluru",
                    "timezone": "Asia/Kolkata",
                },
            },
        )
    asyncio.run(om_client.aclose())
    asyncio.run(gem_client.aclose())

    assert response.status_code == 200
    body = response.json()
    assert body["language"] == "hi"
    assert "21.6" in body["answer"]
    # Verify coordinates were NEVER sent to Gemini
    for prompt in gemini_prompts:
        assert "12.97194" not in prompt
        assert "77.59369" not in prompt


def test_invented_numbers_in_gemini_answer_trigger_template_fallback():
    forecast = load_fixture("open_meteo_forecast_bengaluru.json")

    async def om_handler(request):
        return httpx.Response(200, json=forecast)

    async def gemini_handler(request):
        payload = json.loads(request.content.decode("utf-8"))
        if "responseSchema" in payload.get("generationConfig", {}):
            return httpx.Response(
                200,
                json={
                    "candidates": [
                        {
                            "content": {
                                "parts": [
                                    {
                                        "text": json.dumps(
                                            {
                                                "is_weather": True,
                                                "intent": "current_weather",
                                                "place_english": None,
                                                "start_date": None,
                                                "end_date": None,
                                                "time_of_day": "now",
                                                "language": "en",
                                            }
                                        )
                                    }
                                ]
                            }
                        }
                    ]
                },
            )
        # Hallucinated temperature 48.5 not in Open-Meteo data!
        return httpx.Response(
            200,
            json={
                "candidates": [
                    {
                        "content": {
                            "parts": [
                                {"text": "Bengaluru is 48.5 °C right now."}
                            ]
                        }
                    }
                ]
            },
        )

    om_client = httpx.AsyncClient(transport=httpx.MockTransport(om_handler))
    gem_client = httpx.AsyncClient(transport=httpx.MockTransport(gemini_handler))
    with TestClient(app) as client:
        client.app.state.open_meteo = OpenMeteoProvider(om_client)
        client.app.state.gemini = GeminiClient(gem_client, api_key="test-key")
        response = client.post(
            "/api/v1/chat",
            json={
                "message": "Weather now?",
                "location": {
                    "latitude": 12.97194,
                    "longitude": 77.59369,
                    "place_name": "Bengaluru",
                    "timezone": "Asia/Kolkata",
                },
            },
        )
    asyncio.run(om_client.aclose())
    asyncio.run(gem_client.aclose())

    assert response.status_code == 200
    answer = response.json()["answer"]
    assert "48.5" not in answer
    assert "21.6" in answer


def test_off_topic_and_greeting_do_not_call_open_meteo():
    async def om_handler(request):
        raise AssertionError("Open-Meteo should not be called for greetings or off-topic")

    async def gemini_handler(request):
        payload = json.loads(request.content.decode("utf-8"))
        text = payload["contents"][0]["parts"][0]["text"]
        intent = "greeting" if "Hello" in text else "off_topic"
        return httpx.Response(
            200,
            json={
                "candidates": [
                    {
                        "content": {
                            "parts": [
                                {
                                    "text": json.dumps(
                                        {
                                            "is_weather": False,
                                            "intent": intent,
                                            "place_english": None,
                                            "start_date": None,
                                            "end_date": None,
                                            "time_of_day": None,
                                            "language": "en",
                                        }
                                    )
                                }
                            ]
                        }
                    }
                ]
            },
        )

    om_client = httpx.AsyncClient(transport=httpx.MockTransport(om_handler))
    gem_client = httpx.AsyncClient(transport=httpx.MockTransport(gemini_handler))
    with TestClient(app) as client:
        client.app.state.open_meteo = OpenMeteoProvider(om_client)
        client.app.state.gemini = GeminiClient(gem_client, api_key="test-key")
        greet = client.post("/api/v1/chat", json={"message": "Hello!"})
        off_topic = client.post("/api/v1/chat", json={"message": "Tell me a joke"})
    asyncio.run(om_client.aclose())
    asyncio.run(gem_client.aclose())

    assert greet.status_code == 200
    assert "weather" in greet.json()["answer"].lower()
    assert off_topic.status_code == 200
    assert "only answer weather" in off_topic.json()["answer"].lower()


def test_follow_up_keeps_place_from_conversation_context():
    geocoding = load_fixture("open_meteo_geocoding_bengaluru.json")
    forecast = load_fixture("open_meteo_forecast_bengaluru.json")
    local_today = datetime.now(ZoneInfo("Asia/Kolkata")).date()
    tomorrow = (local_today + timedelta(days=1)).isoformat()
    forecast["daily"]["time"] = [local_today.isoformat(), tomorrow]

    async def om_handler(request):
        if "geocoding-api" in request.url.host:
            assert request.url.params["name"] == "Bengaluru"
            return httpx.Response(200, json=geocoding)
        return httpx.Response(200, json=forecast)

    om_client = httpx.AsyncClient(transport=httpx.MockTransport(om_handler))
    with TestClient(app) as client:
        client.app.state.open_meteo = OpenMeteoProvider(om_client)
        client.app.state.gemini = None
        response = client.post(
            "/api/v1/chat",
            json={
                "message": "and tomorrow?",
                "conversation_context": [
                    {"role": "user", "content": "What's the weather in Bengaluru?"},
                    {"role": "assistant", "content": "Bengaluru is 21.6 °C."},
                ],
            },
        )
    asyncio.run(om_client.aclose())

    assert response.status_code == 200
    assert response.json()["resolved_location"]["name"] == "Bengaluru"
    assert response.json()["period"]["label"] == "Tomorrow"


def test_gemini_failure_falls_back_gracefully():
    forecast = load_fixture("open_meteo_forecast_bengaluru.json")

    async def om_handler(request):
        return httpx.Response(200, json=forecast)

    async def gemini_handler(request):
        return httpx.Response(503)

    om_client = httpx.AsyncClient(transport=httpx.MockTransport(om_handler))
    gem_client = httpx.AsyncClient(transport=httpx.MockTransport(gemini_handler))
    with TestClient(app) as client:
        client.app.state.open_meteo = OpenMeteoProvider(om_client)
        client.app.state.gemini = GeminiClient(gem_client, api_key="test-key")
        # English fallback succeeds with Open-Meteo data
        en_res = client.post(
            "/api/v1/chat",
            json={
                "message": "What's the weather now?",
                "location": {
                    "latitude": 12.97194,
                    "longitude": 77.59369,
                    "place_name": "Bengaluru",
                    "timezone": "Asia/Kolkata",
                },
            },
        )
        # Non-English unparseable text returns retry/suggestion message in Kannada
        kn_res = client.post(
            "/api/v1/chat",
            json={"message": "ನಾಳೆ ಮೈಸೂರಿನಲ್ಲಿ ಮಳೆ ಬರುತ್ತದೆಯೇ?", "language": "kn"},
        )
    asyncio.run(om_client.aclose())
    asyncio.run(gem_client.aclose())

    assert en_res.status_code == 200
    assert "21.6" in en_res.json()["answer"]
    assert kn_res.status_code == 200
    assert "ಸಲಹೆ" in kn_res.json()["answer"]


def test_verify_numbers_grounded_helper():
    facts = {"current": {"values": {"temperature_2m": 21.6, "relative_humidity_2m": 62}}}
    assert verify_numbers_grounded("It is 21.6°C and 62% humidity.", facts) is True
    assert verify_numbers_grounded("It is about 22°C.", facts) is True
    assert verify_numbers_grounded("It is 45°C.", facts) is False
