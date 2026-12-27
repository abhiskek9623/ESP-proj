# Deployment & Release Checklist (Group B)

This checklist documents the environment configuration, security hardening,
Open-Meteo compliance, accessibility verification, and rollback procedures
for Weatherwise V1.

## 1. Environment Variables

### Backend (`/.env.example`)
| Variable | Default | Purpose |
|---|---|---|
| `WEATHER_CORS_ORIGINS` | `http://localhost:3000` | Comma-separated allowed frontend origins for CORS. Set to exact `https://` origin(s) in production. |
| `WEATHER_TRUSTED_HOSTS` | *(unset)* | Optional comma-separated allowed `Host` header values (`TrustedHostMiddleware`). |
| `WEATHER_FORCE_HTTPS` | `false` | Set `true` to enforce `HTTPSRedirectMiddleware` if TLS termination is not handled by an upstream reverse proxy. |
| `WEATHER_MAX_REQUEST_BYTES` | `32768` | Maximum request body size in bytes (`413 PAYLOAD_TOO_LARGE` if exceeded). |
| `WEATHER_RATE_LIMIT_PER_MINUTE` | `60` | Per-client-IP sliding-window limit per minute for `/api/v1/*` routes (excluding `/api/v1/health`). Set `0` to disable. |

### Frontend (`/frontend/.env.example`)
| Variable | Default | Purpose |
|---|---|---|
| `NEXT_PUBLIC_WEATHER_API_URL` | `http://localhost:8000/api/v1` | Public base URL of the FastAPI backend. Must use `https://` in production. |

## 2. Security, CORS, HTTPS, and Secret Handling

- **CORS:** `allow_credentials=False`, `allow_methods=["GET", "POST"]`, `allow_headers=["Content-Type", "Accept"]`. Never use `*` in production.
- **HTTPS & Security Headers:**
  - Terminate TLS at the reverse proxy/CDN in production and set `WEATHER_FORCE_HTTPS=true` only when the app directly handles HTTP traffic.
  - Backend responses include `X-Content-Type-Options: nosniff`, `Referrer-Policy: strict-origin-when-cross-origin`, `X-Frame-Options: DENY`, and `X-Request-ID`.
- **Request Limits:**
  - Chat messages are bounded to `1–1000` chars; conversation context to `12` items; place search queries to `2–100` chars.
  - Request bodies larger than `WEATHER_MAX_REQUEST_BYTES` return HTTP `413`.
  - Per-IP rate limiting returns HTTP `429` with `Retry-After` and standard `ChatError` JSON.
- **Secret Handling:**
  - `.gitignore` excludes `.env` and `.env.*` (except `.env.example`).
  - No LLM or paid weather API keys are stored in `frontend/` (`NEXT_PUBLIC_*` is public). Any future API keys must remain server-side only and never appear in logs or error responses.

## 3. Open-Meteo Terms, Quotas, Attribution, and Privacy

- **Terms & Quotas:**
  - Open-Meteo's free public API is strictly for **non-commercial use** and enforces fair-use rate limits (commonly 10,000 calls/day, 5,000/hour, 600/minute).
  - Any commercial deployment **must** upgrade to a paid Open-Meteo API plan and configure server-side credentials.
  - Backend handles upstream HTTP `429` with controlled `PROVIDER_RATE_LIMITED` errors without aggressive retry loops.
- **Attribution:**
  - Visible Open-Meteo attribution with link (`https://open-meteo.com/`) is rendered in the UI header, chat source metadata, forecast disclaimer, and page footer, and included in `sources[]` in API responses.
- **Privacy:**
  - Browser geolocation is requested **only** when the user clicks "Use my location".
  - Coordinates are sent only for the active forecast/chat request and are not persisted in a database or localStorage.
- **Scope Limitations:**
  - V1 provides model-based forecasts only and **does not** provide official government weather warnings or alerts.

## 4. CI Verification Commands

Run locally or via `.github/workflows/ci.yml`:
- **Backend:** `python -m pytest backend/tests -q`
- **Frontend lint:** `cd frontend && npm run lint`
- **Frontend tests:** `cd frontend && npm test`
- **Frontend build:** `cd frontend && npm run build`

## 5. Deployment & Rollback Procedure

1. **Pre-deploy:** Verify CI passes (`pytest`, `npm run lint`, `npm test`, `npm run build`) and confirm production env vars (`WEATHER_CORS_ORIGINS`, `NEXT_PUBLIC_WEATHER_API_URL`, `WEATHER_TRUSTED_HOSTS`).
2. **Deploy & Health Check:**
   - Start backend (`uvicorn backend.app.main:app --host 0.0.0.0 --port 8000`) and verify `GET /api/v1/health` returns `200 {"status":"ok"}`.
   - Start frontend (`npm run start`) and verify location search, geolocation fallback, and chat response rendering.
3. **Rollback:**
   - If health checks fail, `5xx` rates spike, or Open-Meteo rate-limiting impacts users, immediately redeploy the previous known-good container/build artifact and revert environment variable changes.
   - Verify `/api/v1/health` returns `200` after rollback.
