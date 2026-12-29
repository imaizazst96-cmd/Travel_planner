"""Shared validated contracts for the agents and deterministic planner."""
from datetime import date, timedelta
from typing import Literal
from urllib.parse import urlparse
from pydantic import BaseModel, Field, model_validator, field_validator

Currency = Literal["PKR", "USD", "EUR", "GBP", "AED", "SAR", "CAD", "AUD", "TRY", "INR", "JPY", "CNY"]

class TravelRequest(BaseModel):
    origin: str = Field(min_length=1, max_length=120)
    destination: str = Field(min_length=2, max_length=120, description="City or town, country or region")
    start_date: date
    days: int = Field(ge=1, le=14)
    travelers: int = Field(ge=1, le=20)
    budget: float = Field(gt=0, le=1e10, allow_inf_nan=False)
    currency: Currency
    interests: list[str] = Field(default_factory=list, max_length=12)
    pace: Literal["Relaxed", "Balanced", "Packed"] = "Balanced"
    accommodation: Literal["Budget", "Standard", "Premium", "Luxury"] = "Standard"
    transport: str = Field(default="Flexible", max_length=100)
    notes: str = Field(default="", max_length=1000)
    include_intercity: bool = True
    rooms: int | None = Field(default=None, ge=1, le=20)
    
    @property
    def end_date(self) -> date:
        return self.start_date + timedelta(days=self.days-1)

    @model_validator(mode="after")
    def valid_dates(self):
        if self.start_date < date.today():
            raise ValueError("Start date cannot be in the past.")
        if not self.origin.strip() or not self.destination.strip():
            raise ValueError("Origin and destination are required.")
        return self

class Intake(BaseModel):
    request: TravelRequest | None = None
    missing: list[str] = Field(default_factory=list)
    question: str = ""
    assumptions: list[str] = Field(default_factory=list, max_length=10)
    # Runtime metadata, set by the application rather than trusted from the LLM.
    execution: Literal["crewai", "groq_json"] = "crewai"

    @model_validator(mode="after")
    def require_request_or_clarification(self):
        if self.request is None and not (self.missing or self.question.strip()):
            raise ValueError("A request or clarification is required.")
        return self

class Source(BaseModel):
    id: str
    title: str
    url: str
    snippet: str
    @field_validator("url")
    @classmethod
    def safe_url(cls, v):
        p = urlparse(v)
        if p.scheme not in ("http", "https") or not p.netloc or p.username or p.password:
            raise ValueError("Invalid web URL")
        return v

class Estimate(BaseModel):
    amount: float = Field(ge=0, le=1e10, allow_inf_nan=False)
    currency: str = Field(min_length=3, max_length=3)
    source_ids: list[str] = Field(min_length=1, max_length=4)
    note: str = Field(default="", max_length=300)
    # Exact text from one retrieved source and its original price unit.
    quote: str = Field(default="", max_length=500)
    basis: str = Field(default="", max_length=80)
    min_amount: float | None = Field(default=None, ge=0, le=1e10, allow_inf_nan=False)
    max_amount: float | None = Field(default=None, ge=0, le=1e10, allow_inf_nan=False)

class Attraction(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    description: str = Field(default="", max_length=400)
    interests: list[str] = Field(default_factory=list, max_length=8)
    setting: Literal["indoor", "outdoor", "mixed", "unknown"] = "unknown"
    area: str = Field(default="", max_length=100)
    minutes: int = Field(default=90, ge=30, le=480)
    duration_note: str = "Planning estimate"
    opens: str | None = Field(default=None, pattern=r"^(?:[01][0-9]|2[0-3]):[0-5][0-9]$")
    closes: str | None = Field(default=None, pattern=r"^(?:[01][0-9]|2[0-3]):[0-5][0-9]$")
    cost_per_person: Estimate | None = None
    source_ids: list[str] = Field(min_length=1, max_length=4)

class Research(BaseModel):
    attractions: list[Attraction] = Field(default_factory=list, max_length=30)
    room_per_night: Estimate | None = None
    food_per_person_day: Estimate | None = None
    local_transport_group_day: Estimate | None = None
    intercity_per_person_roundtrip: Estimate | None = None
    accommodation_notes: list[str] = Field(default_factory=list, max_length=6)
    transport_notes: list[str] = Field(default_factory=list, max_length=6)
    food_notes: list[str] = Field(default_factory=list, max_length=6)

class ActivityQuote(BaseModel):
    name: str
    estimate: Estimate

class BudgetResearch(BaseModel):
    room_per_night: Estimate | None = None
    food_per_person_day: Estimate | None = None
    local_transport_group_day: Estimate | None = None
    intercity_per_person_roundtrip: Estimate | None = None
    activity_fees: list[ActivityQuote] = Field(default_factory=list,max_length=15)

class MapPlace(BaseModel):
    """Coordinates come only from a geocoding API, never from an LLM."""
    name: str
    latitude: float = Field(ge=-90, le=90, allow_inf_nan=False)
    longitude: float = Field(ge=-180, le=180, allow_inf_nan=False)
    address: str
    osm_url: str | None = None
    kind: str = ""
    source: str = "OpenStreetMap / Nominatim"

class ChatPlace(BaseModel):
    name: str
    area: str = ""
    description: str = ""
    source_ids: list[str] = Field(default_factory=list, max_length=4)

class ChatReply(BaseModel):
    answer: str = Field(min_length=1, max_length=6000)
    source_ids: list[str] = Field(default_factory=list, max_length=16)
    places: list[ChatPlace] = Field(default_factory=list, max_length=12)
    destination: str = Field(default="", max_length=120)

class DayWeather(BaseModel):
    date: date
    condition: str
    high: float | None = None
    low: float | None = None
    rain_probability: float | None = None
    wind_kmh: float | None = None
    code: int | None = None
    snowfall_cm: float | None = None
    precipitation_mm: float | None = None

    @property
    def available(self):
        return self.code is not None and self.high is not None and self.low is not None

    @property
    def snow_or_ice(self):
        return ((self.snowfall_cm or 0) > 0 or self.code in (56,57,66,67,71,73,75,77,85,86)
                or (self.low is not None and self.low <= 0 and (self.precipitation_mm or 0)>0))

    @property
    def unfavorable(self):
        return (self.snow_or_ice or (self.rain_probability or 0) >= 60 or (self.wind_kmh or 0) >= 40
                or self.code in (45,48) or (self.code is not None and self.code >= 51)
                or (self.high is not None and self.high >= 38))

class Weather(BaseModel):
    status: Literal["available", "partial", "unavailable", "ambiguous", "error"]
    location: str = ""
    latitude: float | None = None
    longitude: float | None = None
    timezone: str = ""
    days: list[DayWeather] = Field(default_factory=list)
    message: str = ""
    retrieved_at: str = ""

class Slot(BaseModel):
    start: str
    end: str
    name: str
    description: str = ""
    setting: str = ""
    cost: float | None = None
    source_ids: list[str] = Field(default_factory=list)
    weather_note: str = ""
    map_place: MapPlace | None = None
    cost_quote: str = ""
    cost_low: float | None = None
    cost_high: float | None = None

class DailyPlan(BaseModel):
    date: date
    slots: list[Slot]
    known_cost: float
    unknown_costs: list[str]
    weather_note: str
    alternatives: list[str] = Field(default_factory=list)

class BudgetLine(BaseModel):
    category: str
    amount: float | None = None
    note: str = ""
    source_ids: list[str] = Field(default_factory=list)
    complete: bool = True
    low: float | None = None
    high: float | None = None
    quotes: list[str] = Field(default_factory=list)

class BudgetAllocationLine(BaseModel):
    category: str
    cap: float
    known_estimate: float | None = None
    estimate_low: float | None = None
    estimate_high: float | None = None
    complete: bool = False
    basis: str
    source_ids: list[str] = Field(default_factory=list)

class BudgetAllocation(BaseModel):
    total_budget: float
    lines: list[BudgetAllocationLine]
    known_estimate: float
    known_shortfall: float
    status: str
    notes: list[str]

class Plan(BaseModel):
    request: TravelRequest
    days: list[DailyPlan]
    budget_lines: list[BudgetLine]
    known_subtotal: float
    contingency: float
    known_total: float
    remaining: float | None
    incomplete: bool
    status: str
    warnings: list[str]
    packing: list[str]
    allocation: BudgetAllocation | None = None

class ToolEvent(BaseModel):
    agent: str
    tool: str
    status: Literal["completed", "failed", "unavailable", "cached"]
    duration_seconds: float
    summary: str
    input_summary: str = ""
    recovery: bool = False
