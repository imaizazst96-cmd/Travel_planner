"""Offline regressions for actual Q&A retrieval, mapped points and weather safety."""
from datetime import date,timedelta
from unittest.mock import patch,Mock
import json
from tripmate import chat,geo
from tripmate.models import ChatReply,ChatPlace,MapPlace,Attraction,Research,Weather,DayWeather,Source
from tripmate.tools.destination_search import DestinationSearchTool
from tripmate.tools.weather_checker import lookup_place_forecasts
from tripmate.tools.itinerary_generator import make_plan,ItineraryGeneratorTool
from tripmate.ui.weather import weather_rows
from tripmate.ui.maps import directions_link
from tripmate.state import RunState

def response(data):
    r=Mock()
    r.json.return_value=data
    return r

NAMES=["Malam Jabba","Kalam","Mahodand Lake","Marghazar","Fizagat Park"]
def fake_results():
    return {"results":[{"title":n,"url":f"https://example.org/{i}","content":f"{n} is an attraction in Swat."}
                       for i,n in enumerate(NAMES,1)]}
def fake_answer():
    return ChatReply(answer="Five researched places in Swat [S1] [S2] [S3] [S4] [S5]",
                     destination="Swat, Pakistan",source_ids=[f"S{i}" for i in range(1,6)],
                     places=[ChatPlace(name=n,area="Swat",description="Test evidence",source_ids=[f"S{i}"]) for i,n in enumerate(NAMES,1)])

def test_search_question_without_trip_form(settings):
    # Actual local CrewAI kickoff and real BaseTool logic, with ONLY provider
    # calls mocked; the search API response is deliberately synthetic test data.
    import litellm
    calls=[]
    def completion(**kwargs):
        calls.append(kwargs)
        if len(calls)==1:
            assert kwargs.get("tools"), "Travel question agent must have the real destination search tool"
            return litellm.ModelResponse(choices=[{"message":{"role":"assistant","content":None,
                "tool_calls":[{"id":"call_1","type":"function","function":{"name":"destination_search_tool",
                "arguments":json.dumps({"query":"five famous tourist attractions Swat Pakistan"})}}]},"finish_reason":"tool_calls","index":0}],
                model="openai/gpt-oss-20b",usage={"prompt_tokens":100,"completion_tokens":20,"total_tokens":120})
        return litellm.ModelResponse(choices=[{"message":{"role":"assistant","content":"Final Answer: "+fake_answer().model_dump_json()},
            "finish_reason":"stop","index":0}],model="openai/gpt-oss-20b",usage={"prompt_tokens":200,"completion_tokens":60,"total_tokens":260})
    with patch.object(litellm,"completion",side_effect=completion),patch("tripmate.tools.destination_search.requests.post",return_value=response(fake_results())) as post:
        ans=chat.answer_question(settings,"Give me 5 famous places of Swat")
    assert post.called
    assert post.call_args.args[0]=="https://api.tavily.com/search"
    assert ans.state.request is None
    assert len(ans.reply.places)==5
    assert ans.state.events[0].tool=="destination_search_tool"
    assert not ans.state.events[0].recovery
    assert len(ans.state.sources)==5

def test_chat_recovery_if_agent_skips_tool(settings):
    with patch.object(chat,"run_task",return_value=fake_answer()),patch("tripmate.tools.destination_search.requests.post",return_value=response(fake_results())) as post,patch.object(chat,"groq_json",return_value=fake_answer()) as synthesis:
        ans=chat.answer_question(settings,"Give me 5 famous places of Swat")
    assert post.called and synthesis.called
    assert ans.state.events[0].recovery
    assert len(ans.reply.places)==5

def test_search_failure_not_fake_answer(settings):
    import requests
    with patch.object(chat,"run_task",side_effect=ValueError("failed")),patch("tripmate.tools.destination_search.requests.post",side_effect=requests.Timeout):
        ans=chat.answer_question(settings,"Give me 5 famous places of Swat")
    assert not ans.reply.places and not ans.state.sources
    assert "could not retrieve" in ans.reply.answer

def test_fabricated_sources_are_filtered():
    state=RunState()
    state.sources["S1"]=Source(id="S1",title="Test",url="https://example.org",snippet="Test")
    ans=chat.sanitize_reply(fake_answer(),state)
    assert len(ans.places)==1 and ans.source_ids==["S1"]

def test_geocode_requires_exact_name_and_region():
    item={"name":"Malam Jabba","lat":"34.8","lon":"72.5","display_name":"Malam Jabba, Swat, Pakistan","osm_type":"node","osm_id":123}
    with patch.object(geo,"_get",return_value=[item]):
        result=geo.geocode_place("Malam Jabba","Swat","Swat, Pakistan")
        assert result.latitude==34.8 and result.osm_url.endswith("/node/123")
        assert geo.geocode_place("Other Place","Swat","Swat, Pakistan") is None
        assert geo.geocode_place("Malam Jabba","London","London, UK") is None
    with patch.object(geo,"_get",return_value=[item,{**item,"lat":"35.2"}]):
        assert geo.geocode_place("Malam Jabba","Swat","Swat, Pakistan") is None

def test_batch_weather_and_snow_avoided(req,settings):
    p1=MapPlace(name="Snowy hill",latitude=33.7,longitude=73.1,address="Test")
    p2=MapPlace(name="Museum",latitude=33.71,longitude=73.11,address="Test")
    points={"snowy hill":p1,"museum":p2}
    d=str(req.start_date)
    clear={"time":[d],"temperature_2m_max":[10],"temperature_2m_min":[2],"weather_code":[0],
           "snowfall_sum":[0],"precipitation_probability_max":[0],"wind_speed_10m_max":[8],"precipitation_sum":[0]}
    snow={**clear,"weather_code":[71],"snowfall_sum":[4],"temperature_2m_min":[-3]}
    with patch("tripmate.tools.weather_checker.requests.get",return_value=response([{"daily":snow},{"daily":clear}])) as get:
        forecasts=lookup_place_forecasts(settings,points,req.start_date,req.end_date)
    assert get.call_count==1
    assert get.call_args.kwargs["params"]["latitude"]=="33.7,33.71"
    assert forecasts["snowy hill"].days[0].snow_or_ice
    base=Weather(status="partial",days=[DayWeather(date=req.start_date,condition="Clear",code=0,high=9,low=2)])
    research=Research(attractions=[Attraction(name="Snowy hill",setting="outdoor",source_ids=["S1"]),
                                  Attraction(name="Museum",setting="indoor",source_ids=["S1"])])
    plan=make_plan(req,research,base,place_weather=forecasts,mapped_places=points)
    assert not any(s.name=="Snowy hill" for s in plan.days[0].slots)
    assert any(s.name=="Museum" and s.map_place for s in plan.days[0].slots)
    assert len(weather_rows(base,req.start_date,req.end_date))==req.days
    assert weather_rows(base,req.start_date,req.end_date)[1]["Forecast"]=="Unavailable"
    assert "Snow/ice" in weather_rows(forecasts["snowy hill"],req.start_date,req.end_date)[0]["Activity advice"]
    assert "google.com/maps/dir/" in directions_link([p1,p2])

def test_chat_forecast_routes_to_open_meteo(settings,req):
    w=Weather(status="available",location="Islamabad",days=[DayWeather(date=req.start_date,condition="Snow",code=71,high=1,low=-2,snowfall_cm=2)])
    query=chat.WeatherQuestion(location="Islamabad, Pakistan",start_date=req.start_date,end_date=req.start_date)
    with patch.object(chat,"run_task",return_value=query),patch.object(chat,"lookup_weather",return_value=w) as lookup:
        ans=chat.answer_question(settings,"Weather in Islamabad tomorrow?")
    assert lookup.called and ans.weather==w
    assert ans.state.events[0].tool=="weather_checker_tool"

def test_chat_home_and_map_dashboard(req):
    from pathlib import Path
    from streamlit.testing.v1 import AppTest
    path=Path(__file__).resolve().parents[1]/"app.py"
    home=AppTest.from_file(path,default_timeout=30).run()
    assert not home.exception and any(h.value=="Ask TripMate" for h in home.header)
    state=RunState(req)
    state.mapped_places["museum"]=MapPlace(name="Museum",latitude=33.7,longitude=73.1,address="Test")
    state.research=Research(attractions=[Attraction(name="Museum",source_ids=["S1"],setting="indoor")])
    state.weather=Weather(status="unavailable")
    ItineraryGeneratorTool(state).run(strategy="preferences")
    app=AppTest.from_file(path,default_timeout=30)
    app.session_state["result"]=state
    app.run()
    assert not app.exception
