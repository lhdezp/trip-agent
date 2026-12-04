from typing import Literal, TypedDict

from pydantic import BaseModel, Field

Status = Literal["green", "yellow", "red", "unknown"]
Coverage = Literal["state", "padd", "national", "lane", "unavailable"]
Recommendation = Literal["accept", "negotiate", "reject"]


class Stop(BaseModel):
    type: Literal["pickup", "delivery"] = "pickup"
    city: str | None = None
    state: str | None = None
    zip: str | None = None
    window_start: str | None = None
    window_end: str | None = None
    window_text: str | None = None
    notes: str | None = None


class Evidence(BaseModel):
    field: str
    quote: str


class BrokerPhrase(BaseModel):
    en: str
    es: str


class LoadData(BaseModel):
    stops: list[Stop] = Field(default_factory=list)
    loaded_miles: float | None = None
    deadhead_miles: float | None = None
    total_miles: float | None = None
    weight_lbs: float | None = None
    pieces: int | None = None
    equipment_type: str | None = None
    driver_type: Literal["solo", "team", "unknown"] = "unknown"
    direct: bool | None = None
    liftgate: bool | None = None
    pallet_jack: bool | None = None
    pickup_count: int | None = None
    drop_count: int | None = None
    posted_rate: float | None = None
    broker: str | None = None
    post_id: str | None = None
    notes: str | None = None
    missing_fields: list[str] = Field(default_factory=list)
    # Literal text each extracted value was read from.
    evidence: list[Evidence] = Field(default_factory=list)


class LocationInput(BaseModel):
    text: str | None = None
    lat: float | None = None
    lon: float | None = None


class Coordinates(BaseModel):
    lat: float
    lon: float


class GeocodedLocation(BaseModel):
    label: str
    lat: float | None = None
    lon: float | None = None
    city: str | None = None
    state: str | None = None
    postcode: str | None = None
    confidence: float | None = None
    source: Literal["provided", "geoapify", "unavailable"] = "unavailable"
    error: str | None = None


class RouteSegment(BaseModel):
    from_label: str
    to_label: str
    distance_miles: float | None = None
    duration_seconds: float | None = None
    toll: bool | None = None
    method: Literal["road", "haversine", "unavailable"] = "unavailable"
    provider: str | None = None
    error: str | None = None


class RoutesResult(BaseModel):
    deadhead: RouteSegment
    loaded: RouteSegment
    traffic_link: str | None = None
    sample_points: list[Coordinates] = Field(default_factory=list)
    sample_source: Literal["route_geometry", "endpoints", "unavailable"] = "unavailable"


class FuelPrice(BaseModel):
    location: str
    state: str | None = None
    price_per_gallon: float | None = None
    period: str | None = None
    series: str | None = None
    coverage: Coverage = "unavailable"


class FuelResult(BaseModel):
    prices: list[FuelPrice] = Field(default_factory=list)
    used_price_per_gallon: float | None = None
    used_coverage: Coverage = "unavailable"
    used_period: str | None = None
    error: str | None = None


class MarketLane(BaseModel):
    origin: str | None = None
    destination: str | None = None
    rate_per_mile: float | None = None
    change_7d: str | None = None


class MarketResult(BaseModel):
    available: bool = False
    coverage: Literal["lane", "national", "unavailable"] = "unavailable"
    headline: str | None = None
    takeaways: list[str] = Field(default_factory=list)
    sentiment: str | None = None
    matched_lane: MarketLane | None = None
    reference_rate_per_mile: float | None = None
    updated_at: str | None = None
    error: str | None = None


class WeatherAlert(BaseModel):
    event: str
    severity: str | None = None
    area: str | None = None
    effective: str | None = None
    expires: str | None = None
    description: str | None = None
    matched_points: list[str] = Field(default_factory=list)


class WeatherResult(BaseModel):
    alerts: list[WeatherAlert] = Field(default_factory=list)
    points_checked: int = 0
    coverage: Literal["route", "endpoints", "unavailable"] = "unavailable"
    error: str | None = None


class PriceLevel(BaseModel):
    label: Literal["green", "yellow", "red"]
    total_price: float | None = None
    rate_per_total_mile: float | None = None
    rate_per_loaded_mile: float | None = None
    driver_pay: float | None = None
    owner_net: float | None = None
    owner_net_note: str | None = None


class Calculations(BaseModel):
    mpg: float
    computed_at: str | None = None
    deadhead_miles: float | None = None
    loaded_miles: float | None = None
    total_miles: float | None = None
    loaded_share: float | None = None
    deadhead_hours: float | None = None
    arrival_at: str | None = None
    transit_hours: float | None = None
    transit_hours_basis: Literal["road", "estimated", "unavailable"] = "unavailable"
    fuel_gallons: float | None = None
    fuel_cost: float | None = None
    fuel_cost_per_mile: float | None = None
    toll_cost: float | None = None
    toll_present: bool | None = None
    toll_cost_note: str | None = None
    extra_stops: int = 0
    extra_stops_cost: float | None = None
    liftgate_cost: float | None = None
    heavy_surcharge: float | None = None
    direct_surcharge: float | None = None
    surcharge_total: float | None = None
    accessorial_total: float | None = None
    cost_floor: float | None = None
    break_even_rpm_total: float | None = None
    posted_rate: float | None = None
    posted_rpm_total: float | None = None
    posted_rpm_loaded: float | None = None
    posted_level: Literal["green", "yellow", "red"] | None = None
    below_minimum: bool | None = None
    margin_vs_cost: float | None = None
    weight_class: Literal["light", "normal", "heavy", "unknown"] = "unknown"
    price_levels: list[PriceLevel] = Field(default_factory=list)
    recommended_ask: float | None = None
    appointment_status: Literal["ok", "at_risk", "expired", "unknown"] = "unknown"
    appointment_note: str | None = None
    distance_basis: Literal["road", "mixed", "approximate", "unavailable"] = "unavailable"
    unavailable: list[str] = Field(default_factory=list)
    assumptions: list[str] = Field(default_factory=list)


class DataIssue(BaseModel):
    source: str
    status: Literal["failed", "partial", "approximate", "missing"]
    detail: str
    impact: str | None = None


class DataQuality(BaseModel):
    failed_sources: list[str] = Field(default_factory=list)
    missing_data: list[str] = Field(default_factory=list)
    affected_analysis: list[str] = Field(default_factory=list)
    approximations: list[str] = Field(default_factory=list)
    coverage_notes: list[str] = Field(default_factory=list)


# --- Gemini output schemas -------------------------------------------------


class NegotiationDraft(BaseModel):
    recommended_level: Literal["green", "yellow", "red"]
    rationale: list[str]
    broker_phrases: list[BrokerPhrase]


class TrafficLightDraft(BaseModel):
    factor: str
    status: Status
    reason: str


class AnalysisDraft(BaseModel):
    recommendation: Recommendation
    summary: str
    negotiation: NegotiationDraft
    traffic_light: list[TrafficLightDraft]
    alerts: list[str]
    risks: list[str]
    weather_note: str


# --- Final response --------------------------------------------------------


class Negotiation(BaseModel):
    green: PriceLevel | None = None
    yellow: PriceLevel | None = None
    red: PriceLevel | None = None
    recommended_level: Literal["green", "yellow", "red"] | None = None
    recommended_ask: float | None = None
    rationale: list[str] = Field(default_factory=list)
    broker_phrases: list[BrokerPhrase] = Field(default_factory=list)
    basis: str = "rate-based"


class WeatherTraffic(BaseModel):
    alerts: list[WeatherAlert] = Field(default_factory=list)
    traffic_link: str | None = None
    note: str = ""
    coverage: Literal["route", "endpoints", "unavailable"] = "unavailable"


class AnalysisResponse(BaseModel):
    interface: Literal["rest", "telegram"]
    analysis_id: str | None = None
    # Price the user chose to offer, when supplied with the request.
    offered_price: float | None = None
    offered_rpm_total: float | None = None
    load: LoadData
    geocoding: list[GeocodedLocation] = Field(default_factory=list)
    routes: RoutesResult
    fuel: FuelResult
    market: MarketResult
    calculations: Calculations
    negotiation: Negotiation
    traffic_light: list[TrafficLightDraft] = Field(default_factory=list)
    alerts: list[str] = Field(default_factory=list)
    risks: list[str] = Field(default_factory=list)
    weather: WeatherTraffic
    summary: str
    recommendation: Recommendation
    data_quality: DataQuality


class AnalysisState(TypedDict, total=False):
    interface: str
    images: list[bytes]
    image_mime_types: list[str]
    current_location: dict
    offered_price: float
    load: LoadData
    current: GeocodedLocation
    origin: GeocodedLocation
    destination: GeocodedLocation
    geocoding: list[GeocodedLocation]
    routes: RoutesResult
    fuel: FuelResult
    market: MarketResult
    weather: WeatherResult
    calculations: Calculations
    draft: AnalysisDraft
    issues: list[DataIssue]
    response: AnalysisResponse
    output: dict | str
    error: str | None
