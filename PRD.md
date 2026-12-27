# PRD: Weatherwise V2

## Goal
Anyone can ask about weather by typing or speaking in English, Hindi, Kannada or Telugu, and get a correct answer in the same language, as text and voice.

## Users
People in India, mostly on phones: students, commuters, farmers, travellers.

## Features
**Chat**
- Current weather and forecasts up to 7 days: rain, temperature, humidity, wind, UV, sunrise, sunset.
- Understands native script and mixed speech (e.g. "kal Mysuru mein baarish hogi?").
- Follow-ups work: "and tomorrow?" keeps the same place.
- A place named in the question beats the selected location. No selection is needed if a place is named.
- Weather advice (umbrella, clothing, travel) based only on forecast data.
- Off-topic: politely say it only handles weather. Greetings get a greeting.
- Official warnings are not provided: say so and link https://mausam.imd.gov.in

**Voice**
- Language selector: EN / हिन्दी / ಕನ್ನಡ / తెలుగు (saved on device).
- Mic button: record, show transcript in the input, user confirms and sends.
- Speaker button on every answer, plus an "auto speak" toggle (off by default).
- If the mic or voice fails, typing still works and a clear message is shown.

**Frontend**
- Mobile first (360px up), then tablet and desktop. No horizontal scroll.
- On phones: location and language at top, chat fills the screen, input stays at bottom.
- Weather card: current conditions, next 24 hours, 7 days.
- Keep the current calm green style; add dark mode and weather icons.
- All UI text translated into the 4 languages.
- Fonts: Noto Sans (Devanagari, Kannada, Telugu) with the current Latin font.
- Loading, empty and error states. Keyboard and screen reader friendly.

## Quality targets
- 100% of numbers in answers come from Open-Meteo.
- At least 90% correct on a 40-question test set (10 per language).
- Text answer under 5 s on normal 4G.
- LLM or voice outage never breaks the app.

## Out of scope
Login, payments, database, native mobile app, official alerts.
