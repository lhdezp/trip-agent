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
- SQLite (standard library) for analysis history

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
| `API_SECRET` | Bearer token for the REST API and password for the web UI. Empty disables auth. |
| `ALLOWED_ORIGINS` | Comma-separated origins allowed to call the API cross-site (standalone UI). Empty disables CORS. |

## Run

```bash
python main.py api        # REST on http://localhost:8000
python main.py telegram   # Telegram long polling
```

## Web UI

Open `http://localhost:8000/`. The page is served by the same FastAPI app and does
not need a build step.

1. Enter `API_SECRET` on the login page.
2. Upload a load board screenshot (PNG, JPEG or WebP, up to 10 MB).
3. Share the browser location or type a city and state manually.
4. Run the analysis and review the structured report.

Fuel is estimated with a fixed 5 MPG. Prices are computed as
`round5(rate × total miles) + accessorials`, where the default rates are $2.50
(green), $2.25 (yellow) and $2.00 (red) per total mile, plus $75 per extra stop
and $100 for liftgate. Each level also reports the driver share (30% of the
price) and the owner net (price − driver share − cost floor); the net is `null`
when no diesel price is available. Market data is displayed for context only and
is not used in the price calculation.

The login sets a signed `HttpOnly` cookie valid for 7 days. It is stateless: the
server signs the expiry with a key derived from `API_SECRET`, so changing the secret
invalidates every session. Five failed attempts per IP within five minutes are
rejected. The limiter is in memory, so it is per process and resets on restart.

Geolocation requires HTTPS (or `localhost`). Use the manual city/state field when the
page is served over plain HTTP. Behind a reverse proxy, forward the original scheme
(`X-Forwarded-Proto`) and trust forwarded headers so the cookie is marked `Secure` on
HTTPS deployments.

`GET /health`, `GET /info` and `GET /docs` are public. `POST /analyze` accepts the
session cookie in addition to `Authorization: Bearer` and `X-API-Key`, so existing
API clients keep working unchanged. If `API_SECRET` is empty, authentication is
disabled and the UI opens directly.

## Standalone UI (Vercel)

The `trip-agent-page` repository is a standalone copy of this UI, built as plain
HTML/CSS/JS for any static host. Because it runs on a different origin, the API
must allow it via `ALLOWED_ORIGINS` (CORS). It authenticates by sending
`API_SECRET` as `Authorization: Bearer` — no cookies are involved. Both UIs work
side by side.

## REST API

`POST /analyze` with a JSON body:

```json
{
  "images_base64": ["<base64 screenshot>"],
  "location": "Dallas, TX"
}
```

`location` also accepts `{"lat": 32.77, "lon": -96.79}`. Alternatively send a raw
`image/*` body with a `?location=Dallas,TX` query parameter.

Every `/analyze` response includes an `analysis_id` (or `null` if persistence
failed). `GET /history?limit=20` lists recent stored analyses and
`GET /analyses/{id}` returns the full stored response. Only the structured
result and the input location are stored, never the screenshot.

`GET /health` reports which providers are configured. `GET /info` lists the available
endpoints and the UI/login paths.

## Telegram

Send the screenshot, then `/location Dallas, TX` (or share the location
attachment). The analysis is sent automatically once all inputs are available.
Fuel uses a fixed 5 MPG and the per-mile rates come from the environment, so the
bot exposes no pricing commands. Commands: `/location`, `/reset`, `/reset all`
and `/help`.

## Pipeline

`extract -> geocode -> routes -> fuel_market -> weather -> calculate -> analyze -> persist -> render`

Every node delegates external calls to `app/tools/*` and the numeric work to
`app/tools/calc.py`. Gemini never produces the numbers: it only interprets data and
writes the qualitative sections. The Telegram text is rendered from the same structured
response that the REST API returns.

## Known limitations

- Geoapify reports toll presence only, not toll cost. Toll cost is reported as unavailable.
- Haversine distances are flagged as approximate and never presented as road distance.
- EIA state coverage falls back to PADD or national data, and the real coverage is reported.
- Freight Data Watch lane matching is best effort; unmatched data is reported as national context.
- Analyses are stored in SQLite; screenshots are not kept.
