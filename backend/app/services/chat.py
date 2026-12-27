from __future__ import annotations

import re
import time as time_mod
from datetime import date, datetime, time, timedelta
from typing import Any
from uuid import uuid4
from zoneinfo import ZoneInfo

from backend.app.providers.gemini import GeminiClient, GeminiError
from backend.app.providers.open_meteo import (
    ForecastResult,
    GeocodingResult,
    OpenMeteoProvider,
    ProviderError,
    ProviderInvalidResponse,
    ProviderRateLimited,
    ProviderTimeout,
)
from backend.app.schemas.chat import (
    ChatRequest,
    ChatResponse,
    ChatServiceError,
    ConversationItem,
    Intent,
    LanguageCode,
    LocationInput,
    Period,
    ResolvedLocation,
    Source,
    WeatherData,
)
from backend.app.services.grounding import build_compact_facts, verify_numbers_grounded
from backend.app.services.templates import (
    GREETING_MESSAGES,
    IMD_URL,
    LOCATION_REQUIRED_MESSAGES,
    OFF_TOPIC_MESSAGES,
    RETRY_OR_SUGGESTION_MESSAGES,
    WARNING_MESSAGES,
    format_current_template,
    format_daily_template,
    format_precipitation_template,
)


WARNING_PATTERN = re.compile(
    r"\b(warning|warnings|alert|alerts|cyclone|storm warning|severe weather)\b",
    re.IGNORECASE,
)
PRECIPITATION_PATTERN = re.compile(
    r"\b(rain|raining|precipitation|umbrella|shower|showers|wet)\b",
    re.IGNORECASE,
)
CURRENT_PATTERN = re.compile(
    r"\b(now|currently|right now|current|at present)\b", re.IGNORECASE
)
PERIOD_PATTERN = re.compile(
    r"\b(today|tomorrow|this afternoon|tonight|this week|next week)\b",
    re.IGNORECASE,
)
GREETING_PATTERN = re.compile(
    r"^\s*(hi|hello|hey|namaste|namaskara|vanakkam|good\s+(?:morning|afternoon|evening))\s*[!?.]*\s*$",
    re.IGNORECASE,
)
NON_PLACE_PHRASES = {
    "the afternoon",
    "afternoon",
    "the morning",
    "morning",
    "the evening",
    "evening",
    "the week",
    "the weekend",
    "weekend",
    "this weekend",
    "next weekend",
    "the day after",
    "day after",
    "my area",
    "my location",
    "here",
    "there",
}
TIME_PREFIX_PATTERN = re.compile(r"^\d{1,2}(?::\d{2})?\s*(?:am|pm)\b", re.IGNORECASE)
NON_ASCII_SCRIPT_PATTERN = re.compile(r"[\u0900-\u097F\u0C80-\u0CFF\u0C00-\u0C7F]")

WEATHER_CODES = {
    0: "clear sky",
    1: "mainly clear",
    2: "partly cloudy",
    3: "overcast",
    45: "fog",
    48: "depositing rime fog",
    51: "light drizzle",
    53: "moderate drizzle",
    55: "dense drizzle",
    56: "light freezing drizzle",
    57: "dense freezing drizzle",
    61: "slight rain",
    63: "moderate rain",
    65: "heavy rain",
    66: "light freezing rain",
    67: "heavy freezing rain",
    71: "slight snow fall",
    73: "moderate snow fall",
    75: "heavy snow fall",
    77: "snow grains",
    80: "slight rain showers",
    81: "moderate rain showers",
    82: "violent rain showers",
    85: "slight snow showers",
    86: "heavy snow showers",
    95: "thunderstorm",
    96: "thunderstorm with slight hail",
    99: "thunderstorm with heavy hail",
}

CACHE_TTL_SECONDS = 600.0
_response_cache: dict[tuple[Any, ...], tuple[float, ChatResponse]] = {}


def clear_chat_cache() -> None:
    _response_cache.clear()


class ChatService:
    def __init__(
        self,
        provider: OpenMeteoProvider,
        gemini: GeminiClient | None = None,
    ) -> None:
        self._provider = provider
        self._gemini = gemini

    async def respond(
        self, request: ChatRequest, *, request_id: str | None = None
    ) -> ChatResponse:
        request_id = request_id or str(uuid4())
        ref_tz_name = (
            request.location.timezone
            if request.location and request.location.timezone
            else "Asia/Kolkata"
        )
        ref_tz = ZoneInfo(ref_tz_name)
        now = datetime.now(ref_tz)
        today_iso = now.date().isoformat()

        cache_key = _build_cache_key(request, today_iso)
        cached = _get_cached_response(cache_key)
        if cached is not None:
            return cached.model_copy(update={"request_id": request_id})

        # Step 1: Understand (Gemini JSON, or fallback parser)
        understanding = None
        gemini_failed = False
        if self._gemini is not None and self._gemini.is_configured:
            try:
                understanding = await self._gemini.understand_query(
                    message=request.message,
                    conversation_context=request.conversation_context,
                    today_iso=today_iso,
                    timezone_name=ref_tz_name,
                    selected_place_name=request.location.place_name if request.location else None,
                    ui_language=request.language,
                )
            except GeminiError:
                gemini_failed = True

        if understanding is not None:
            language: LanguageCode = understanding.language
            if understanding.intent == "official_warning":
                raise ChatServiceError(
                    422,
                    "UNSUPPORTED_REQUEST",
                    WARNING_MESSAGES[language],
                )
            if understanding.intent == "greeting":
                res = _non_weather_response(
                    request_id=request_id,
                    answer=GREETING_MESSAGES[language],
                    language=language,
                    request=request,
                    now=now,
                    label="Greeting",
                )
                _set_cached_response(cache_key, res)
                return res
            if not understanding.is_weather or understanding.intent == "off_topic":
                res = _non_weather_response(
                    request_id=request_id,
                    answer=OFF_TOPIC_MESSAGES[language],
                    language=language,
                    request=request,
                    now=now,
                    label="Off-topic",
                )
                _set_cached_response(cache_key, res)
                return res

            intent = Intent(understanding.intent)
            location = (
                LocationInput(place_name=understanding.place_english)
                if understanding.place_english
                else request.location or _location_from_context(request.conversation_context)
            )
            if location is None:
                raise ChatServiceError(
                    422,
                    "LOCATION_REQUIRED",
                    LOCATION_REQUIRED_MESSAGES[language],
                )
            resolved = await self._resolve_location(location)
            forecast_days = _forecast_days_for_dates(
                now.date(), understanding.start_date, understanding.end_date
            )
        else:
            # Deterministic fallback path
            language = _detect_script_language(request.message, request.language)
            if WARNING_PATTERN.search(request.message):
                raise ChatServiceError(
                    422,
                    "UNSUPPORTED_REQUEST",
                    WARNING_MESSAGES[language],
                )
            if GREETING_PATTERN.match(request.message):
                res = _non_weather_response(
                    request_id=request_id,
                    answer=GREETING_MESSAGES[language],
                    language=language,
                    request=request,
                    now=now,
                    label="Greeting",
                )
                _set_cached_response(cache_key, res)
                return res

            # If Gemini failed on non-English text and deterministic English parser cannot parse it
            if gemini_failed and language != "en" and not _has_english_weather_keywords(request.message):
                res = _non_weather_response(
                    request_id=request_id,
                    answer=RETRY_OR_SUGGESTION_MESSAGES[language],
                    language=language,
                    request=request,
                    now=now,
                    label="Retry",
                    limitations=["Language model temporarily unavailable."],
                )
                return res

            intent = _classify_intent(request.message)
            if intent is None:
                raise ChatServiceError(
                    422,
                    "UNSUPPORTED_REQUEST",
                    WARNING_MESSAGES[language],
                )
            location = (
                _location_from_message(request.message)
                or request.location
                or _location_from_context(request.conversation_context)
            )
            if location is None:
                raise ChatServiceError(
                    422,
                    "LOCATION_REQUIRED",
                    LOCATION_REQUIRED_MESSAGES[language],
                )
            resolved = await self._resolve_location(location)
            forecast_days = 16 if "next week" in request.message.lower() else 7

        # Step 2: Fetch Open-Meteo
        try:
            forecast = await self._provider.get_forecast(
                resolved.latitude,
                resolved.longitude,
                timezone_name=resolved.timezone,
                forecast_days=forecast_days,
            )
        except ProviderRateLimited as exc:
            raise ChatServiceError(429, "PROVIDER_RATE_LIMITED", str(exc)) from exc
        except ProviderTimeout as exc:
            raise ChatServiceError(504, "PROVIDER_TIMEOUT", str(exc)) from exc
        except ProviderInvalidResponse as exc:
            raise ChatServiceError(502, "PROVIDER_UNAVAILABLE", str(exc)) from exc
        except ProviderError as exc:
            raise ChatServiceError(502, "PROVIDER_UNAVAILABLE", str(exc)) from exc

        timezone = ZoneInfo(forecast.timezone)
        resolved.timezone = forecast.timezone
        local_now = datetime.now(timezone)

        if understanding is not None:
            period, start, end = _period_from_understanding(
                start_date_str=understanding.start_date,
                end_date_str=understanding.end_date,
                time_of_day=understanding.time_of_day,
                intent=intent,
                timezone=timezone,
                now=local_now,
            )
        else:
            period, start, end = _resolve_period(request.message, timezone, local_now)

        weather = _select_weather(forecast, intent, start, end, timezone)
        limitations: list[str] = []
        facts = build_compact_facts(
            location=resolved, intent=intent, period=period, weather=weather
        )

        # Step 3 & 4: Phrase with Gemini + numeric grounding check
        answer: str | None = None
        if self._gemini is not None and self._gemini.is_configured and not gemini_failed:
            try:
                candidate_answer = await self._gemini.phrase_answer(
                    message=request.message,
                    language=language,
                    facts=facts,
                )
                if verify_numbers_grounded(candidate_answer, facts):
                    answer = candidate_answer
            except GeminiError:
                answer = None

        # Step 5: Deterministic template fallback
        if answer is None:
            answer = _make_answer(resolved, intent, period, weather, limitations, language)

        response = ChatResponse(
            request_id=request_id,
            answer=answer,
            language=language,
            resolved_location=resolved,
            intent=intent,
            period=period,
            weather=weather,
            sources=[Source(retrieved_at=forecast.retrieved_at.isoformat())],
            limitations=limitations,
        )
        _set_cached_response(cache_key, response)
        return response

    async def _resolve_location(self, location: LocationInput) -> ResolvedLocation:
        if location.latitude is not None and location.longitude is not None:
            timezone = location.timezone or "auto"
            return ResolvedLocation(
                name=location.place_name or "Selected location",
                country=location.country,
                admin1=location.admin1,
                admin2=location.admin2,
                latitude=location.latitude,
                longitude=location.longitude,
                timezone=timezone,
            )

        try:
            results = await self._provider.search_places(location.place_name or "")
        except ProviderRateLimited as exc:
            raise ChatServiceError(429, "PROVIDER_RATE_LIMITED", str(exc)) from exc
        except ProviderTimeout as exc:
            raise ChatServiceError(504, "PROVIDER_TIMEOUT", str(exc)) from exc
        except ProviderError as exc:
            raise ChatServiceError(502, "PROVIDER_UNAVAILABLE", str(exc)) from exc

        if not results:
            raise ChatServiceError(
                404,
                "LOCATION_NOT_FOUND",
                "We could not find that place. Try a nearby city or add a region.",
            )

        place = _pick_geocoding_match(results, location)
        if place is None:
            raise ChatServiceError(
                409,
                "LOCATION_AMBIGUOUS",
                "Choose the matching place from the search results.",
                candidates=results,
            )

        return ResolvedLocation(
            name=place.name,
            country=place.country,
            admin1=place.admin1,
            admin2=place.admin2,
            latitude=place.latitude,
            longitude=place.longitude,
            timezone=place.timezone or "auto",
        )


def _build_cache_key(request: ChatRequest, today_iso: str) -> tuple[Any, ...]:
    context_key = tuple((item.role, item.content) for item in request.conversation_context[-6:])
    loc = request.location
    place_key = (
        (loc.place_name, round(loc.latitude, 3) if loc.latitude is not None else None, round(loc.longitude, 3) if loc.longitude is not None else None)
        if loc
        else None
    )
    return (request.message.strip().lower(), context_key, place_key, request.language, today_iso)


def _get_cached_response(key: tuple[Any, ...]) -> ChatResponse | None:
    entry = _response_cache.get(key)
    if entry is None:
        return None
    expires_at, response = entry
    if time_mod.monotonic() > expires_at:
        _response_cache.pop(key, None)
        return None
    return response


def _set_cached_response(key: tuple[Any, ...], response: ChatResponse) -> None:
    _response_cache[key] = (time_mod.monotonic() + CACHE_TTL_SECONDS, response)


def _non_weather_response(
    *,
    request_id: str,
    answer: str,
    language: LanguageCode,
    request: ChatRequest,
    now: datetime,
    label: str,
    limitations: list[str] | None = None,
) -> ChatResponse:
    loc = request.location
    resolved = ResolvedLocation(
        name=loc.place_name or "Weatherwise" if loc else "Weatherwise",
        country=loc.country if loc else None,
        admin1=loc.admin1 if loc else None,
        admin2=loc.admin2 if loc else None,
        latitude=loc.latitude if loc and loc.latitude is not None else 0.0,
        longitude=loc.longitude if loc and loc.longitude is not None else 0.0,
        timezone=loc.timezone if loc and loc.timezone else "UTC",
    )
    ts = now.replace(second=0, microsecond=0).isoformat()
    return ChatResponse(
        request_id=request_id,
        answer=answer,
        language=language,
        resolved_location=resolved,
        intent=Intent.GENERAL_WEATHER_SUMMARY,
        period=Period(start=ts, end=ts, label=label),
        weather=WeatherData(),
        sources=[],
        limitations=limitations or [],
    )


def _detect_script_language(message: str, fallback: LanguageCode) -> LanguageCode:
    if re.search(r"[\u0900-\u097F]", message):
        return "hi"
    if re.search(r"[\u0C80-\u0CFF]", message):
        return "kn"
    if re.search(r"[\u0C00-\u0C7F]", message):
        return "te"
    return fallback


def _has_english_weather_keywords(message: str) -> bool:
    if NON_ASCII_SCRIPT_PATTERN.search(message):
        return False
    return bool(
        CURRENT_PATTERN.search(message)
        or PRECIPITATION_PATTERN.search(message)
        or PERIOD_PATTERN.search(message)
        or "weather" in message.lower()
        or "forecast" in message.lower()
        or "temperature" in message.lower()
    )


def _location_from_context(context: list[ConversationItem]) -> LocationInput | None:
    for item in reversed(context):
        if item.role == "user":
            found = _location_from_message(item.content)
            if found is not None:
                return found
    return None


def _forecast_days_for_dates(
    today: date, start_str: str | None, end_str: str | None
) -> int:
    target_end = today + timedelta(days=6)
    for raw in (start_str, end_str):
        if raw:
            try:
                parsed = date.fromisoformat(raw)
                if parsed > target_end:
                    target_end = parsed
            except ValueError:
                pass
    delta = (target_end - today).days + 1
    return max(7, min(16, delta))


def _period_from_understanding(
    *,
    start_date_str: str | None,
    end_date_str: str | None,
    time_of_day: str | None,
    intent: Intent,
    timezone: ZoneInfo,
    now: datetime,
) -> tuple[Period, datetime, datetime]:
    today = now.date()
    try:
        start_day = date.fromisoformat(start_date_str) if start_date_str else today
    except ValueError:
        start_day = today
    if start_day < today:
        start_day = today
    if start_day > today + timedelta(days=15):
        start_day = today + timedelta(days=6)

    try:
        end_day = date.fromisoformat(end_date_str) if end_date_str else start_day
    except ValueError:
        end_day = start_day
    if end_day < start_day:
        end_day = start_day
    if end_day > today + timedelta(days=15):
        end_day = today + timedelta(days=15)

    if intent == Intent.CURRENT_WEATHER and start_day == today and time_of_day in (None, "now"):
        start = now.replace(second=0, microsecond=0)
        return Period(start=start.isoformat(), end=start.isoformat(), label="Current conditions"), start, start

    if start_day == end_day and time_of_day == "afternoon":
        start = datetime.combine(start_day, time(hour=12), timezone)
        end = datetime.combine(start_day, time(hour=18), timezone)
        label = "This afternoon" if start_day == today else f"{start_day.isoformat()} afternoon"
    elif start_day == end_day and time_of_day == "morning":
        start = datetime.combine(start_day, time(hour=6), timezone)
        end = datetime.combine(start_day, time(hour=12), timezone)
        label = "This morning" if start_day == today else f"{start_day.isoformat()} morning"
    elif start_day == end_day and time_of_day in ("evening", "night"):
        start = datetime.combine(start_day, time(hour=18), timezone)
        end = datetime.combine(start_day + timedelta(days=1), time(hour=6), timezone)
        label = "Tonight" if start_day == today else f"{start_day.isoformat()} night"
    else:
        start = datetime.combine(start_day, time.min, timezone)
        end = datetime.combine(end_day + timedelta(days=1), time.min, timezone)
        if start_day == end_day:
            if start_day == today:
                label = "Today"
            elif start_day == today + timedelta(days=1):
                label = "Tomorrow"
            else:
                label = start_day.isoformat()
        else:
            label = f"{start_day.isoformat()} to {end_day.isoformat()}"

    return Period(start=start.isoformat(), end=end.isoformat(), label=label), start, end


def _pick_geocoding_match(
    results: list[GeocodingResult], location: LocationInput
) -> GeocodingResult | None:
    if len(results) == 1:
        return results[0]

    query_name = (location.place_name or "").strip().lower()
    if not query_name:
        return None

    selected_country = (location.country or "").strip()
    exact_matches = [
        item
        for item in results
        if item.name.strip().lower() == query_name
        and (
            (selected_country and (item.country or "").strip().lower() == selected_country.lower())
            or (not selected_country and (item.country_code or "").upper() == "IN")
        )
    ]
    if len(exact_matches) == 1:
        return exact_matches[0]
    if len(exact_matches) > 1:
        ranked = sorted(
            exact_matches,
            key=lambda item: item.population if item.population is not None else -1,
            reverse=True,
        )
        top_pop = ranked[0].population or 0
        next_pop = ranked[1].population or 0
        if top_pop > 0 and (next_pop == 0 or top_pop >= 5 * next_pop):
            return ranked[0]
    return None


def _location_from_message(message: str) -> LocationInput | None:
    pattern = re.compile(
        r"\b(?:in|for|at)\s+(.+?)(?=\s+(?:right now|today|tomorrow|this afternoon|this morning|this evening|tonight|this week|next week|this weekend|next weekend|the weekend|now)\b|[?.!,]|$)",
        re.IGNORECASE,
    )
    for match in pattern.finditer(message):
        candidate = match.group(1).strip()
        if TIME_PREFIX_PATTERN.match(candidate):
            nested = pattern.search(candidate)
            if nested:
                candidate = nested.group(1).strip()
            else:
                continue
        if len(candidate) < 2 or candidate.lower() in NON_PLACE_PHRASES:
            continue
        return LocationInput(place_name=candidate)
    return None


def _classify_intent(message: str) -> Intent | None:
    if WARNING_PATTERN.search(message):
        return None
    if CURRENT_PATTERN.search(message):
        return Intent.CURRENT_WEATHER
    if PRECIPITATION_PATTERN.search(message):
        return Intent.PRECIPITATION_FORECAST
    if PERIOD_PATTERN.search(message):
        return Intent.WEATHER_FORECAST
    return Intent.GENERAL_WEATHER_SUMMARY


def _resolve_period(
    message: str, timezone: ZoneInfo, now: datetime
) -> tuple[Period, datetime, datetime]:
    lowered = message.lower()
    today = now.date()
    if "tomorrow" in lowered:
        day = today + timedelta(days=1)
        label = "Tomorrow"
        start = datetime.combine(day, time.min, timezone)
        end = start + timedelta(days=1)
    elif "this afternoon" in lowered:
        day = today
        label = "This afternoon"
        start = datetime.combine(day, time(hour=12), timezone)
        end = datetime.combine(day, time(hour=18), timezone)
    elif "tonight" in lowered:
        day = today
        label = "Tonight"
        start = datetime.combine(day, time(hour=18), timezone)
        end = datetime.combine(day + timedelta(days=1), time(hour=6), timezone)
    elif "next week" in lowered:
        days_until_next_monday = 7 - today.weekday()
        day = today + timedelta(days=days_until_next_monday)
        label = "Next week"
        start = datetime.combine(day, time.min, timezone)
        end = start + timedelta(days=7)
    elif "this week" in lowered:
        day = today
        label = "This week"
        start = datetime.combine(day, time.min, timezone)
        end = start + timedelta(days=7)
    elif "today" in lowered:
        day = today
        label = "Today"
        start = datetime.combine(day, time.min, timezone)
        end = start + timedelta(days=1)
    else:
        label = "Current conditions"
        start = now.replace(second=0, microsecond=0)
        end = start
    period = Period(start=start.isoformat(), end=end.isoformat(), label=label)
    return period, start, end


def _record_datetime(value: str, timezone: ZoneInfo) -> datetime:
    parsed = datetime.fromisoformat(value)
    return parsed.replace(tzinfo=timezone) if parsed.tzinfo is None else parsed


def _select_weather(
    forecast: ForecastResult,
    intent: Intent,
    start: datetime,
    end: datetime,
    timezone: ZoneInfo,
) -> WeatherData:
    current = forecast.current.model_dump() if forecast.current is not None else None
    hourly = [
        record.model_dump()
        for record in forecast.hourly
        if start <= _record_datetime(record.time, timezone) < end
    ]
    daily = [
        record.model_dump()
        for record in forecast.daily
        if start.date() <= _record_datetime(record.time, timezone).date() < end.date()
        or (end.date() == start.date() and _record_datetime(record.time, timezone).date() == start.date())
    ]
    if intent == Intent.CURRENT_WEATHER:
        return WeatherData(current=current)
    if intent == Intent.PRECIPITATION_FORECAST:
        return WeatherData(hourly=hourly, daily=daily if not hourly else [])
    return WeatherData(current=current, hourly=hourly, daily=daily)


def _make_answer(
    location: ResolvedLocation,
    intent: Intent,
    period: Period,
    weather: WeatherData,
    limitations: list[str],
    language: LanguageCode = "en",
) -> str:
    location_name = location.name
    if intent == Intent.CURRENT_WEATHER:
        if weather.current is None:
            limitations.append("Current conditions were not included in the provider response.")
            return f"Current conditions are unavailable for {location_name} right now."
        values = weather.current.get("values", {})
        units = weather.current.get("units", {})
        temperature = values.get("temperature_2m")
        code = values.get("weather_code")
        condition = WEATHER_CODES.get(int(code)) if code is not None else None
        humidity = values.get("relative_humidity_2m")
        if temperature is None and condition is None and humidity is None:
            limitations.append("The provider response did not include displayable current weather values.")
            return f"Open-Meteo did not return current weather details for {location_name}."
        return format_current_template(
            language,
            location_name,
            temperature,
            units.get("temperature_2m", "°C"),
            condition,
            humidity,
        )

    if intent == Intent.PRECIPITATION_FORECAST:
        records = weather.hourly
        probability = [
            row["values"].get("precipitation_probability")
            for row in records
            if row["values"].get("precipitation_probability") is not None
        ]
        amounts = [
            row["values"].get("precipitation")
            for row in records
            if row["values"].get("precipitation") is not None
        ]
        if probability:
            return format_precipitation_template(
                language,
                location_name,
                period.label,
                min(probability),
                max(probability),
                min(amounts) if amounts else None,
                max(amounts) if amounts else None,
            )
        limitations.append(f"Hourly precipitation data were not available for {period.label.lower()}.")
        return f"I couldn't find hourly precipitation details for {location_name} {period.label.lower()} in the available forecast."

    if weather.daily:
        if len(weather.daily) > 1:
            highs = [
                row["values"].get("temperature_2m_max")
                for row in weather.daily
                if row["values"].get("temperature_2m_max") is not None
            ]
            lows = [
                row["values"].get("temperature_2m_min")
                for row in weather.daily
                if row["values"].get("temperature_2m_min") is not None
            ]
            unit = weather.daily[0]["units"].get("temperature_2m_max", "°C")
            rain_days = sum(
                1 for row in weather.daily if (row["values"].get("precipitation_sum") or 0) > 0
            )
            return format_daily_template(
                language,
                location_name,
                len(weather.daily),
                weather.daily[0]["time"],
                weather.daily[-1]["time"],
                min(lows) if lows else None,
                max(highs) if highs else None,
                unit,
                rain_days,
            )

        record = weather.daily[0]
        values = record["values"]
        units = record["units"]
        high = values.get("temperature_2m_max")
        low = values.get("temperature_2m_min")
        code = values.get("weather_code")
        condition = WEATHER_CODES.get(int(code)) if code is not None else None
        if high is not None or low is not None or condition is not None:
            return format_daily_template(
                language,
                location_name,
                1,
                record["time"],
                record["time"],
                low,
                high,
                units.get("temperature_2m_max", "°C"),
                1 if (values.get("precipitation_sum") or 0) > 0 else 0,
                condition,
            )

    if weather.current is not None:
        values = weather.current.get("values", {})
        temperature = values.get("temperature_2m")
        if temperature is not None:
            unit = weather.current.get("units", {}).get("temperature_2m", "°C")
            limitations.append(f"Daily forecast details for {period.label.lower()} were unavailable; current conditions are shown instead.")
            return f"{location_name} is currently {temperature}{unit}. Open-Meteo did not return the requested daily forecast detail."
    limitations.append(f"Weather data were not available for {period.label.lower()}.")
    return f"I couldn't find weather data for {location_name} {period.label.lower()} in the available Open-Meteo forecast."
