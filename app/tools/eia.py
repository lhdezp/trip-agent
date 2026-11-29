import logging

from app.config import Settings
from app.models import FuelPrice, FuelResult
from app.tools._http import ProviderError, request_json

logger = logging.getLogger("trip_agent.eia")

EIA_URL = "https://api.eia.gov/v2/petroleum/pri/gnd/data/"
NATIONAL_SERIES = "EMD_EPD2D_PTE_NUS_DPG"

STATE_CODES = {
    "ALABAMA": "AL", "ALASKA": "AK", "ARIZONA": "AZ", "ARKANSAS": "AR",
    "CALIFORNIA": "CA", "COLORADO": "CO", "CONNECTICUT": "CT", "DELAWARE": "DE",
    "DISTRICT OF COLUMBIA": "DC", "FLORIDA": "FL", "GEORGIA": "GA", "HAWAII": "HI",
    "IDAHO": "ID", "ILLINOIS": "IL", "INDIANA": "IN", "IOWA": "IA", "KANSAS": "KS",
    "KENTUCKY": "KY", "LOUISIANA": "LA", "MAINE": "ME", "MARYLAND": "MD",
    "MASSACHUSETTS": "MA", "MICHIGAN": "MI", "MINNESOTA": "MN", "MISSISSIPPI": "MS",
    "MISSOURI": "MO", "MONTANA": "MT", "NEBRASKA": "NE", "NEVADA": "NV",
    "NEW HAMPSHIRE": "NH", "NEW JERSEY": "NJ", "NEW MEXICO": "NM", "NEW YORK": "NY",
    "NORTH CAROLINA": "NC", "NORTH DAKOTA": "ND", "OHIO": "OH", "OKLAHOMA": "OK",
    "OREGON": "OR", "PENNSYLVANIA": "PA", "RHODE ISLAND": "RI", "SOUTH CAROLINA": "SC",
    "SOUTH DAKOTA": "SD", "TENNESSEE": "TN", "TEXAS": "TX", "UTAH": "UT",
    "VERMONT": "VT", "VIRGINIA": "VA", "WASHINGTON": "WA", "WEST VIRGINIA": "WV",
    "WISCONSIN": "WI", "WYOMING": "WY",
}

STATE_TO_PADD = {
    "CT": "R1X", "ME": "R1X", "MA": "R1X", "NH": "R1X", "RI": "R1X", "VT": "R1X",
    "DE": "R1Y", "DC": "R1Y", "MD": "R1Y", "NJ": "R1Y", "NY": "R1Y", "PA": "R1Y",
    "FL": "R1Z", "GA": "R1Z", "NC": "R1Z", "SC": "R1Z", "VA": "R1Z", "WV": "R1Z",
    "IL": "R20", "IN": "R20", "IA": "R20", "KS": "R20", "KY": "R20", "MI": "R20",
    "MN": "R20", "MO": "R20", "NE": "R20", "ND": "R20", "OH": "R20", "OK": "R20",
    "SD": "R20", "TN": "R20", "WI": "R20",
    "AL": "R30", "AR": "R30", "LA": "R30", "MS": "R30", "NM": "R30", "TX": "R30",
    "CO": "R40", "ID": "R40", "MT": "R40", "UT": "R40", "WY": "R40",
    "AK": "R5XCA", "AZ": "R5XCA", "CA": "R50", "HI": "R5XCA", "NV": "R5XCA",
    "OR": "R5XCA", "WA": "R5XCA",
}


def normalize_state(value: str | None) -> str | None:
    if not value:
        return None
    cleaned = value.strip().upper()
    if len(cleaned) == 2:
        return cleaned
    return STATE_CODES.get(cleaned)


async def _latest_series(series: str, settings: Settings) -> dict | None:
    params = {
        "api_key": settings.eia_api_key,
        "frequency": "weekly",
        "data[0]": "value",
        "facets[series][]": series,
        "sort[0][column]": "period",
        "sort[0][direction]": "desc",
        "length": 1,
    }
    payload = await request_json(
        "GET",
        EIA_URL,
        params=params,
        timeout=settings.http_timeout_seconds,
    )
    rows = (payload.get("response") or {}).get("data") or []
    return rows[0] if rows else None


def _to_float(value: object) -> float | None:
    try:
        return float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None


async def diesel_prices(
    locations: list[tuple[str, str | None]],
    settings: Settings,
) -> FuelResult:
    if not settings.eia_api_key:
        logger.warning("EIA: API key not configured")
        return FuelResult(error="EIA_API_KEY no está configurada")

    prices: list[FuelPrice] = []
    errors: list[str] = []

    for label, state in locations:
        code = normalize_state(state)
        candidates: list[tuple[str, str]] = []
        if code:
            candidates.append((f"EMD_EPD2D_PTE_S{code}_DPG", "state"))
            padd = STATE_TO_PADD.get(code)
            if padd:
                candidates.append((f"EMD_EPD2D_PTE_{padd}_DPG", "padd"))
        candidates.append((NATIONAL_SERIES, "national"))

        entry: FuelPrice | None = None
        for series, coverage in candidates:
            try:
                row = await _latest_series(series, settings)
            except ProviderError as exc:
                errors.append(f"{label}: {exc}")
                continue
            if not row:
                continue
            price = _to_float(row.get("value"))
            if price is None:
                continue
            entry = FuelPrice(
                location=label,
                state=code or state,
                price_per_gallon=price,
                period=row.get("period"),
                series=series,
                coverage=coverage,  # type: ignore[arg-type]
            )
            break

        if entry is None:
            errors.append(f"{label}: no diesel price available")
        prices.append(entry or FuelPrice(location=label, state=code or state))

    usable = [p for p in prices if p.price_per_gallon is not None]
    local = [p for p in usable if p.coverage in ("state", "padd")]
    chosen = local or usable

    if errors:
        logger.warning("EIA: %d error(s): %s", len(errors), "; ".join(errors))

    if not usable:
        logger.warning("EIA: no usable diesel price found")

    used_price = None
    used_coverage = "unavailable"
    used_period = None
    if chosen:
        used_price = round(sum(p.price_per_gallon or 0 for p in chosen) / len(chosen), 3)
        coverage_rank = {"state": 3, "padd": 2, "national": 1}
        used_coverage = min(
            (p.coverage for p in chosen),
            key=lambda c: coverage_rank.get(c, 0),
        )
        used_period = max((p.period or "" for p in chosen), default=None) or None

    return FuelResult(
        prices=prices,
        used_price_per_gallon=used_price,
        used_coverage=used_coverage,  # type: ignore[arg-type]
        used_period=used_period,
        error="; ".join(errors) if errors and not usable else None,
    )
