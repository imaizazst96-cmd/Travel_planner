from unittest.mock import Mock,patch
from datetime import timedelta
from tripmate.models import Attraction,Estimate,Research,Weather,DayWeather
from tripmate.state import RunState
from tripmate.tools.destination_search import DestinationSearchTool
from tripmate.tools.weather_checker import WeatherCheckerTool
from tripmate.tools.itinerary_generator import make_plan,ItineraryGeneratorTool
from tripmate.ui.export import pdf_bytes,budget_csv

def response(data):
    r=Mock(); r.json.return_value=data; return r

def test_tavily_executes_and_caches(req,settings):
    state=RunState(req)
    t=DestinationSearchTool(settings,state)
    with patch("tripmate.tools.destination_search.requests.post",return_value=response({"results":[{"title":"Museum","url":"https://example.org/m","content":"Information"}]})) as post:
        assert "Museum" in t.run(query="attractions")
        assert "Museum" in t.run(query="attractions")
        assert post.call_count==1
        assert post.call_args.args[0]=="https://api.tavily.com/search"
        assert len(state.sources)==1
        assert [e.status for e in state.events]==["completed","cached"]

def test_tavily_failure(req,settings):
    import requests
    state=RunState(req)
    with patch("tripmate.tools.destination_search.requests.post",side_effect=requests.Timeout):
        t=DestinationSearchTool(settings,state)
        assert "error" in t.run(query="attractions")
    assert state.events[-1].status=="failed" and not state.sources

def test_weather_actual_and_partial(req,settings):
    state=RunState(req)
    geo={"results":[{"name":"Islamabad","country":"Pakistan","country_code":"PK","latitude":33.7,"longitude":73.1}]}
    weather={"timezone":"Asia/Karachi","daily":{"time":[str(req.start_date)],"temperature_2m_max":[23],"temperature_2m_min":[10],
        "precipitation_probability_max":[70],"weather_code":[61],"wind_speed_10m_max":[12]}}
    with patch("tripmate.tools.weather_checker.requests.get",side_effect=[response(geo),response(weather)]) as get:
        WeatherCheckerTool(settings,state).run(location=req.destination)
        assert get.call_count==2
        assert get.call_args.kwargs["params"]["forecast_days"]==16
    assert state.weather.status=="partial"
    assert state.weather.days[0].unfavorable
    assert state.weather.days[0].high==23

def test_weather_outside_window(req,settings):
    state=RunState(req)
    geo={"results":[{"name":"Islamabad","country":"Pakistan","latitude":33,"longitude":73}]}
    with patch("tripmate.tools.weather_checker.requests.get",side_effect=[response(geo),response({"daily":{"time":[]}})]):
        WeatherCheckerTool(settings,state).run(location=req.destination)
    assert state.weather.status=="unavailable" and not state.weather.days

def test_weather_location_ambiguous(req,settings):
    req=req.model_copy(update={"destination":"Springfield"})
    state=RunState(req)
    geo={"results":[{"name":"Springfield","country_code":"US","admin1":"Illinois"},{"name":"Springfield","country_code":"US","admin1":"Missouri"}]}
    with patch("tripmate.tools.weather_checker.requests.get",return_value=response(geo)):
        WeatherCheckerTool(settings,state).run(location=req.destination)
    assert state.weather.status=="ambiguous"

def sample_research():
    def cost(x): return Estimate(amount=x,currency="PKR",source_ids=["S1"])
    return Research(attractions=[Attraction(name="Museum",setting="indoor",source_ids=["S1"],cost_per_person=cost(100)),
                                 Attraction(name="Park",setting="outdoor",source_ids=["S1"],cost_per_person=cost(0),interests=["Nature"])],
                    room_per_night=cost(3000),food_per_person_day=cost(1000),local_transport_group_day=cost(500))

def test_scheduler_and_budget(req):
    weather=Weather(status="partial",days=[DayWeather(date=req.start_date,condition="Rain",rain_probability=90)])
    plan=make_plan(req,sample_research(),weather)
    assert plan.known_subtotal==6000+6000+1500+200
    assert plan.known_total==15070
    assert plan.remaining==34930
    assert sum(d.known_cost for d in plan.days)==plan.known_subtotal
    assert any(s.name=="Museum" for s in plan.days[0].slots)
    assert not any(s.name=="Park" for s in plan.days[0].slots)
    for day in plan.days:
        assert all(a.end<=b.start for a,b in zip(day.slots,day.slots[1:]))
    assert pdf_bytes(plan,[]).startswith(b"%PDF")
    assert "15070" in budget_csv(plan)

def test_unknown_costs_are_not_zero(req):
    state=RunState(req)
    ItineraryGeneratorTool(state).run(strategy="preferences")
    assert state.plan.incomplete and state.plan.remaining is None
    assert state.plan.budget_lines[0].amount is None
    assert state.events[-1].status=="completed"

def test_foreign_currency_excluded(req):
    research=sample_research()
    research.room_per_night.currency="USD"
    p=make_plan(req,research,None)
    assert p.incomplete and p.budget_lines[0].amount is None

def test_insufficient_budget(req):
    p=make_plan(req.model_copy(update={"budget":100}),sample_research(),None)
    assert p.known_total>100 and p.status=="Known costs exceed budget"
