"""Real Open-Meteo daily forecast at destination and mapped attractions."""
from datetime import date, datetime, timezone, timedelta
from time import perf_counter
import requests
from crewai.tools import BaseTool
from pydantic import BaseModel, Field, PrivateAttr
from tripmate.models import Weather, DayWeather
from tripmate.state import RunState
from tripmate.config import Settings

DAILY="temperature_2m_max,temperature_2m_min,precipitation_probability_max,weather_code,wind_speed_10m_max,snowfall_sum,precipitation_sum"

def description(code):
    if code is None: return "Unknown"
    if code == 0: return "Clear"
    if code in (1,2,3): return {1:"Mostly clear",2:"Partly cloudy",3:"Overcast"}[code]
    if code in (45,48): return "Fog"
    if code in (56,57,66,67): return "Freezing precipitation"
    if code in (51,53,55): return "Drizzle"
    if code in (61,63,65,80,81,82): return "Rain"
    if code in (71,73,75,77,85,86): return "Snow"
    if code in (95,96,99): return "Thunderstorm"
    return f"Weather code {code}"

def parse_forecast(data,location,lat,lon,start,end):
    daily=data["daily"]
    def at(k,i):
        values=daily.get(k) or []
        return values[i] if i<len(values) else None
    days=[]
    for i, day in enumerate(daily["time"]):
        if start.isoformat()<=day<=end.isoformat():
            code=at("weather_code",i)
            days.append(DayWeather(date=day,condition=description(code),code=code,
                high=at("temperature_2m_max",i),low=at("temperature_2m_min",i),
                rain_probability=at("precipitation_probability_max",i),wind_kmh=at("wind_speed_10m_max",i),
                snowfall_cm=at("snowfall_sum",i),precipitation_mm=at("precipitation_sum",i)))
    requested=(end-start).days+1
    covered=sum(d.available for d in days)
    status="available" if covered==requested else "partial" if covered else "unavailable"
    msg=f"{covered} of {requested} requested days have usable Open-Meteo forecasts."
    if covered<requested: msg+=" Other days are unavailable; check nearer departure."
    return Weather(status=status,location=location,latitude=lat,longitude=lon,
                   timezone=data.get("timezone",""),days=days,message=msg,
                   retrieved_at=datetime.now(timezone.utc).isoformat())

def _forecast_params(lat,lon):
    return {"latitude":lat,"longitude":lon,"timezone":"auto","forecast_days":16,"daily":DAILY,
            "temperature_unit":"celsius","wind_speed_unit":"kmh"}

def lookup_weather(settings,location,start,end,point=None):
    """Used by both the weather agent and the conversational assistant."""
    stamp=datetime.now(timezone.utc).isoformat()
    try:
        if point is not None:
            loc,lat,lon=point.name,point.latitude,point.longitude
        else:
            parts=[p.strip() for p in location.split(",") if p.strip()]
            if not parts:
                return Weather(status="unavailable",message="A city or town is required.",retrieved_at=stamp)
            city=parts[0]
            geo=requests.get("https://geocoding-api.open-meteo.com/v1/search",
                params={"name":city,"count":10,"language":"en","format":"json"},timeout=settings.timeout)
            geo.raise_for_status()
            matches=geo.json().get("results") or []
            if len(parts)>1:
                region=parts[-1].casefold()
                matches=[m for m in matches if region in {str(m.get(k,"")).casefold() for k in
                    ("country","country_code","admin1","admin2","admin3","admin4")}]
            if not matches:
                return Weather(status="unavailable",message="Location not resolved. Use a specific town or city and country.",retrieved_at=stamp)
            exact=[m for m in matches if str(m.get("name","")).casefold()==city.casefold()]
            matches=exact or matches
            if len({(m.get("country_code"),m.get("admin1")) for m in matches})>1:
                options=", ".join(f"{m.get('name')}, {m.get('admin1','')}, {m.get('country','')}" for m in matches[:4])
                return Weather(status="ambiguous",message=f"Ambiguous location; specify: {options}",retrieved_at=stamp)
            m=matches[0]
            loc=f"{m['name']}, {m.get('country','')}".strip(", ")
            lat,lon=m["latitude"],m["longitude"]
        res=requests.get("https://api.open-meteo.com/v1/forecast",
                         params=_forecast_params(lat,lon),timeout=settings.timeout)
        res.raise_for_status()
        return parse_forecast(res.json(),loc,lat,lon,start,end)
    except (requests.RequestException,ValueError,KeyError,TypeError,AttributeError):
        return Weather(status="error",message="Open-Meteo request failed; no forecast used.",retrieved_at=stamp)

def lookup_place_forecasts(settings,points,start,end):
    """Batch geocoded points in a single genuine API request, not guessed weather."""
    if not points: return {}
    keys=list(points)
    locs=[points[k] for k in keys]
    try:
        params=_forecast_params(",".join(str(p.latitude) for p in locs),",".join(str(p.longitude) for p in locs))
        res=requests.get("https://api.open-meteo.com/v1/forecast",params=params,timeout=settings.timeout)
        res.raise_for_status()
        result=res.json()
        rows=result if isinstance(result,list) else [result]
        # Do not misassociate different sites if the provider response is malformed.
        if len(rows)!=len(locs): raise ValueError("Forecast point count differs")
        out={}
        for key,p,row in zip(keys,locs,rows):
            # Open-Meteo returns coordinates of forecast grid cells, not exact requested pins.
            # Responses normally follow input order; reject clearly mismatched cells.
            if row.get("latitude") is not None and abs(float(row["latitude"])-p.latitude)>0.4: continue
            if row.get("longitude") is not None and abs(float(row["longitude"])-p.longitude)>0.4: continue
            out[key]=parse_forecast(row,p.name,p.latitude,p.longitude,start,end)
        return out
    except (requests.RequestException,ValueError,KeyError,TypeError,AttributeError):
        return {}

class WeatherArgs(BaseModel):
    location: str = Field(min_length=2,max_length=120,description="City or town, country; use validated trip destination")

class WeatherCheckerTool(BaseTool):
    name: str="weather_checker_tool"
    description: str="Fetch genuine daily Open-Meteo forecasts covering trip dates at the destination and mapped attraction coordinates."
    args_schema: type[BaseModel]=WeatherArgs
    _settings: Settings=PrivateAttr()
    _state: RunState=PrivateAttr()

    def __init__(self,settings,state,**kwargs):
        super().__init__(**kwargs)
        self._settings,self._state=settings,state

    def _run(self,location: str) -> str:
        state,start=self._state,perf_counter()
        req=state.request
        if req is None: return '{"error":"Trip dates required."}'
        if state.weather is not None and state.weather.status in ("available","partial"):
            state.record("Weather Specialist",self.name,"cached",perf_counter()-start,"Reused forecast for this trip",location)
            return state.weather.model_dump_json()
        report=lookup_weather(self._settings,req.destination,req.start_date,req.end_date,state.destination_place)
        state.weather=report
        if state.mapped_places:
            state.place_weather=lookup_place_forecasts(self._settings,state.mapped_places,req.start_date,req.end_date)
        covered=sum(w.status in ("available","partial") for w in state.place_weather.values())
        status="completed" if report.status in ("available","partial") or covered else "failed" if report.status=="error" else "unavailable"
        summary=report.message+(f" Site forecasts: {covered}/{len(state.mapped_places)} mapped places." if state.mapped_places else "")
        state.record("Weather Specialist",self.name,status,perf_counter()-start,summary,location)
        return report.model_dump_json()
