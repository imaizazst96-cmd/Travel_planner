"""Open-Meteo geocoding and daily forecast; no guessed weather."""
from datetime import datetime, timezone
from time import perf_counter
import requests
from crewai.tools import BaseTool
from pydantic import BaseModel, Field, PrivateAttr
from tripmate.models import Weather, DayWeather
from tripmate.state import RunState
from tripmate.config import Settings

def description(code):
    if code is None: return "Unknown"
    if code == 0: return "Clear"
    if code in (1,2,3): return {1:"Mostly clear",2:"Partly cloudy",3:"Overcast"}[code]
    if code in (45,48): return "Fog"
    if code in (51,53,55,56,57): return "Drizzle"
    if code in (61,63,65,66,67,80,81,82): return "Rain"
    if code in (71,73,75,77,85,86): return "Snow"
    if code in (95,96,99): return "Thunderstorm"
    return f"Weather code {code}"

class WeatherArgs(BaseModel):
    location: str = Field(min_length=2, max_length=120, description="City or town, country; use the requested destination or its confirmed nearby locality")

class WeatherCheckerTool(BaseTool):
    name: str = "weather_checker_tool"
    description: str = "Fetch genuine Open-Meteo daily forecast for the validated trip dates. Supply the destination city/locality with country."
    args_schema: type[BaseModel] = WeatherArgs
    _settings: Settings = PrivateAttr()
    _state: RunState = PrivateAttr()
    def __init__(self, settings, state, **kwargs):
        super().__init__(**kwargs)
        self._settings, self._state = settings, state

    def _run(self, location: str) -> str:
        state, start = self._state, perf_counter()
        req = state.request
        stamp = datetime.now(timezone.utc).isoformat()
        def finish(report):
            state.weather = report
            status = ("completed" if report.status in ("available","partial") else
                      "failed" if report.status == "error" else "unavailable")
            state.record("Weather Specialist", self.name, status, perf_counter()-start,
                         report.message or f"{len(report.days)} forecast days", location)
            return report.model_dump_json()
        if state.weather is not None and state.weather.status in ("available", "partial"):
            state.record("Weather Specialist", self.name, "cached", perf_counter()-start,
                         "Reused forecast for this trip", location)
            return state.weather.model_dump_json()
        try:
            # Use the validated destination, not a model-invented substitute.
            parts = [p.strip() for p in req.destination.split(",") if p.strip()]
            city = parts[0]
            geo = requests.get("https://geocoding-api.open-meteo.com/v1/search",
                    params={"name":city,"count":10,"language":"en","format":"json"},
                    timeout=self._settings.timeout)
            geo.raise_for_status()
            matches = geo.json().get("results") or []
            if len(parts)>1:
                region = parts[-1].casefold()
                matches = [m for m in matches if region in {
                    str(m.get(k,"")).casefold() for k in ("country","country_code","admin1","admin2","admin3")}]
            if not matches:
                return finish(Weather(status="unavailable", message="Location not resolved. Try a city or town, country (for example Karimabad, Pakistan).", retrieved_at=stamp))
            exact = [m for m in matches if str(m.get("name","")).casefold()==city.casefold()]
            matches = exact or matches
            if len({(m.get("country_code"),m.get("admin1")) for m in matches})>1:
                options = ", ".join(f"{m.get('name')}, {m.get('admin1','')}, {m.get('country','')}" for m in matches[:4])
                return finish(Weather(status="ambiguous",message=f"Ambiguous location; refine destination: {options}",retrieved_at=stamp))
            m = matches[0]
            loc = f"{m['name']}, {m.get('country','')}".strip(", ")
            lat, lon = m["latitude"], m["longitude"]
            res = requests.get("https://api.open-meteo.com/v1/forecast",
                    params={"latitude":lat,"longitude":lon,"timezone":"auto","forecast_days":16,
                    "daily":"temperature_2m_max,temperature_2m_min,precipitation_probability_max,weather_code,wind_speed_10m_max",
                    "temperature_unit":"celsius","wind_speed_unit":"kmh"},
                    timeout=self._settings.timeout)
            res.raise_for_status()
            data = res.json()
            d = data["daily"]
            def at(k,i):
                values = d.get(k) or []
                return values[i] if i<len(values) else None
            days=[]
            for i, day in enumerate(d["time"]):
                if req.start_date.isoformat() <= day <= req.end_date.isoformat():
                    code=at("weather_code",i)
                    days.append(DayWeather(date=day, condition=description(code), code=code,
                        high=at("temperature_2m_max",i), low=at("temperature_2m_min",i),
                        rain_probability=at("precipitation_probability_max",i), wind_kmh=at("wind_speed_10m_max",i)))
            status = "available" if len(days)==req.days else "partial" if days else "unavailable"
            msg = f"{len(days)} of {req.days} requested days covered by Open-Meteo." if days else "Travel dates are outside the available daily forecast."
            return finish(Weather(status=status,location=loc,latitude=lat,longitude=lon,
                      timezone=data.get("timezone",""),days=days,message=msg,retrieved_at=stamp))
        except (requests.RequestException, ValueError, KeyError, TypeError, AttributeError):
            return finish(Weather(status="error",message="Open-Meteo request failed; no forecast used.",retrieved_at=stamp))
