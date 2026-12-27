# Technical design

## Answer flow (accuracy)
1. **Understand** (Gemini, JSON output): `is_weather, intent, place_english, start_date, end_date, time_of_day, language`. Send message, recent context, today's date and timezone. Validate with Pydantic.
2. **Fetch** (backend code): geocode, then Open-Meteo. Backend validates dates.
3. **Phrase** (Gemini): answer in the user's language using ONLY a compact facts JSON. 2-3 sentences, digits 0-9.
4. **Check** (code): every number in the answer must exist in the facts (allow rounding, dates and times). Otherwise use a template.
5. **Fallback**: if Gemini fails or hits quota, use the existing parser and templates (4 languages). The parser is English only, so for other languages ask the user to retry or use the suggestion buttons.

## LLM
- `GEMINI_API_KEY`, `GEMINI_MODEL=gemini-3.5-flash-lite` (alternative: `gemini-3.8-flash`).
- Do not set temperature, top_p or top_k.
- Timeout 8 s, one retry. Cache repeated questions for 10 min (key: message, context, place, language, date).
- Never send GPS coordinates to the LLM.

## Voice
- Primary: Sarvam through the backend. STT `saaras:v4`, TTS `bulbul:v4-flash`. Key: `SARVAM_API_KEY`.
- Languages: `en-IN, hi-IN, kn-IN, te-IN`.
- Record with `MediaRecorder`, max 25 s. Verify the accepted audio formats in Sarvam docs.
- Fallback without key or credits: browser Web Speech API, only where the browser supports that language.
- Cache TTS audio for identical text. Do not store user recordings.

## API (under /api/v1)
- `POST /chat`: add `language` (`en|hi|kn|te`) to request and response. Use `conversation_context` (currently ignored).
- `POST /speech/stt`: multipart `audio`, `language` → `{text, language}`
- `POST /speech/tts`: `{text, language}` → audio
- All errors: `{request_id, error:{code, message}}`

## Required backend changes
- Request limit is 32 KB for everything: allow 2 MB for `/speech/stt` only. Add `python-multipart`.
- Stricter rate limit on speech and chat routes to protect credits.
- Load `.env` locally.

## Frontend structure
Split `page.tsx` into `components/` (Chat, Composer, MicButton, LocationPicker, WeatherCard, LanguageSelect), `hooks/` (useChat, useRecorder, useSpeech) and `i18n/`.

## Deploy
Frontend on Vercel, backend on Render or similar, HTTPS (required for mic). Set CORS to the frontend URL. Show Open-Meteo attribution. Its free API is for non-commercial use.
