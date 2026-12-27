# Tasks (do in order, one phase per request)

## Phase 1: Fix existing bugs
- [x] `npm ci` fails: set `@types/node` to `^22` and update the lock file.
- [x] `/locations/search` and `/weather` return 500 on provider errors (a Pydantic model is passed as HTTPException detail). Return the standard error shape.
- [x] "in Bangalore right now" extracts the place "Bangalore right".
- [x] "at 5 pm in Mysuru" extracts "5 pm in Mysuru"; "for the weekend" extracts "the weekend".
- [x] Any place with 2+ geocoding matches is "ambiguous". Parse `population`; auto-pick an exact name match in the selected country (default IN) if it is the only one or 5x bigger than the next. Else ask.
- [x] "This week" answers only the first day.
- [x] `globals.css` sets Arial on body, overriding the loaded font.
**Done when:** each bug has a test and all checks pass.

## Phase 2: LLM
- [x] Build the answer flow in TECH.md.
**Done when:** `backend/tests/questions.json` has 40 questions (10 per language) with expected intent, place and date; tests cover invented numbers, off-topic, follow-ups and Gemini failure. Add a script that runs the 40 against the real API and prints the score (target 36+).

## Phase 3: Voice
- [x] STT and TTS endpoints, mic and speaker buttons, fallbacks.
**Done when:** works in all 4 languages; denied mic, long audio and Sarvam failure show clear messages.

## Phase 4: Frontend
- [x] Implement the Frontend section of PRD.md.
**Done when:** correct at 360, 768 and 1280px, light and dark, all 4 languages.

## Phase 5: Release
Deploy, update README and `.env.example`, delete the outdated docs.
**Done when:** the live HTTPS site passes the manual test below on an Android phone and a laptop.

## Manual test (in each language)
1. Speak "Will it rain tomorrow in Mysuru?"
2. Ask "and the day after?"
3. Play the answer aloud.
4. Compare numbers with the weather card.
5. Turn off internet: a clear error appears, no crash.
