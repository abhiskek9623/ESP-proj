# Agent rules (read first)

Project: Weatherwise, a multilingual voice weather chatbot.
Stack: Next.js 16 (`frontend/`), FastAPI (`backend/`), Open-Meteo, Gemini, Sarvam AI.

## Read only
This file, `PRD.md`, `TECH.md`, and the current phase in `TASKS.md`.
Do NOT read the old docs (`WEATHER_CHATBOT_*.md`, `docs/`, `progress.md`). They are outdated.

## Rules
1. Extend the existing code. Do not rewrite or change the stack.
2. One phase at a time. Stop after each and wait for my approval.
3. Before writing Next.js code, follow `frontend/AGENTS.md`.
4. For Gemini and Sarvam, check the current official docs. Never guess endpoints or parameters.
5. API keys stay in backend `.env`. Never in frontend code or git.
6. The LLM must never invent weather data.
7. Add tests for every change. Mock all external APIs.
8. A phase is done only when all of these pass:
   - `python -m pytest backend/tests -q`
   - in `frontend/`: `npm ci && npm run lint && npm test && npm run build`
9. Keep replies short: files changed, test result, what I must do.
