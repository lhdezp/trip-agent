# Truck Load Analyzer

Analyzes US load board screenshots and returns a structured decision support report:
load data, routing, diesel cost, market context, weather alerts, negotiation levels,
traffic light and data quality.

## Stack

- Python 3.13, LangGraph for the pipeline
- Google Gemini for screenshot extraction and the final interpretation
- Geoapify for geocoding and routing
- EIA for weekly diesel prices
- Freight Data Watch for market context
- NWS for active weather alerts
- FastAPI (REST) and aiogram (Telegram)

## Setup

```bash
uv sync
```

Required environment variables are read from `.env`:

| Variable | Purpose |
| --- | --- |
| `GEMINI_API_KEY` / `GOOGLE_API_KEY` | Gemini access |
| `GEMINI_MODEL` | Vision model name |
| `GEOAPIFY_API_KEY` | Geocoding and routing |
| `EIA_API_KEY` | Diesel prices |
| `FREIGHT_DATAWATCH_API_KEY` | Market data (optional, degrades gracefully) |
| `TELEGRAM_BOT_TOKEN` | Telegram bot |
| `TELEGRAM_ALLOWED_USERS` | Optional comma-separated user IDs |
| `API_SECRET` | Optional bearer token for the REST API |

## Run

```bash
python main.py api        # REST on http://localhost:8000
python main.py telegram   # Telegram long polling
```

## REST API

`POST /analyze` with a JSON body:

```json
{
  "images_base64": ["<base64 screenshot>"],
  "mpg": 6.5,
  "location": "Dallas, TX"
}
```

`location` also accepts `{"lat": 32.77, "lon": -96.79}`. Alternatively send a raw
`image/*` body with `?mpg=6.5&location=Dallas,TX` query parameters.

`GET /health` reports which providers are configured.

## Telegram

Send the screenshot, then `/mpg 6.5` and `/location Dallas, TX` (or share the location
attachment). The analysis is sent automatically once all three inputs are available.

## Pipeline

`extract -> geocode -> routes -> fuel_market -> weather -> calculate -> analyze -> render`

Every node delegates external calls to `app/tools/*` and the numeric work to
`app/tools/calc.py`. Gemini never produces the numbers: it only interprets data and
writes the qualitative sections. The Telegram text is rendered from the same structured
response that the REST API returns.

## Known limitations

- Geoapify reports toll presence only, not toll cost. Toll cost is reported as unavailable.
- Haversine distances are flagged as approximate and never presented as road distance.
- EIA state coverage falls back to PADD or national data, and the real coverage is reported.
- Freight Data Watch lane matching is best effort; unmatched data is reported as national context.
- `DATABASE_URL` is ignored: this version does not persist analyses.
