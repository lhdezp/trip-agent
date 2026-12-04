from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # AI
    ai_provider: str = "gemini"
    gemini_api_key: str = ""
    google_api_key: str = ""
    gemini_model: str = "gemini-3.1-flash-lite"
    gemini_timeout_seconds: int = 60
    max_images_per_analysis: int = 6

    # Maps
    maps_provider: str = "geoapify"
    geoapify_api_key: str = ""

    # Fuel
    eia_api_key: str = ""

    # Market
    market_provider: str = "freight_datawatch"
    freight_datawatch_api_key: str = ""
    freight_datawatch_base_url: str = "https://app.freightdatawatch.com/api/v1"

    # Weather
    weather_provider: str = "nws"
    nws_user_agent: str = "trip-agent/0.1 (trip-agent@example.com)"

    # Interfaces
    api_secret: str = ""
    telegram_bot_token: str = ""
    telegram_allowed_users: str = ""
    # Comma-separated list of origins allowed to call the API cross-site
    # (e.g. the static UI hosted on Vercel). Empty disables CORS.
    allowed_origins: str = ""

    # SQLite file for finished analyses.
    database_path: str = "data/analyses.db"

    # Negotiation rates in USD per total mile. Each level is
    # round5(rate x total miles) plus flat accessorials.
    green_rate: float = 2.50
    yellow_rate: float = 2.25
    red_rate: float = 2.00

    # Flat accessorials added to every price level.
    extra_stop_fee: float = 75.0
    liftgate_fee: float = 100.0

    # Conditional surcharges folded into every price level.
    heavy_surcharge_per_mile: float = 0.10
    direct_fee: float = 50.0

    # Fixed operating cost per mile (driver, maintenance, insurance, truck).
    # Added to the diesel cost to build the cost floor. Zero keeps the old behavior.
    fixed_cost_per_mile: float = 0.0

    # Fixed fuel efficiency used for every calculation.
    assumed_mpg: float = 5.0

    # Declared operating assumptions, only used when a provider value is missing.
    average_speed_mph: float = 55.0
    max_drive_hours_per_day: float = 11.0

    http_timeout_seconds: float = 30.0

    @property
    def gemini_key(self) -> str:
        return self.gemini_api_key or self.google_api_key

    @property
    def allowed_telegram_users(self) -> set[int]:
        users: set[int] = set()
        for raw in self.telegram_allowed_users.split(","):
            value = raw.strip()
            if value.lstrip("-").isdigit():
                users.add(int(value))
        return users


@lru_cache
def get_settings() -> Settings:
    return Settings()
