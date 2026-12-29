"""Offline regression of the observed tool-use failure and unpriced PDF."""
from unittest.mock import Mock, patch
from tripmate import workflow
from tripmate.budget import extract_price, has_known_prices
from tripmate.models import Source, Research, Attraction, Weather, DayWeather, MapPlace
from tripmate.state import RunState
from tripmate.tools.destination_search import DestinationSearchTool
from tripmate.tools.itinerary_generator import make_plan
from tripmate.ui.export import plain_text,budget_csv

def response(results):
    r=Mock();r.json.return_value={"results":results};return r

def source(sid,title,quote):
    return Source(id=sid,title=title,url="https://example.org/"+sid,snippet=quote)

def test_tool_call_failure_recovery_without_formatter(req,settings):
    state=RunState(req)
    data=source("S1","Museum, Islamabad","Museum in Islamabad is an indoor attraction.")
    def task(settings,role,desc,expected,tools=None,schema=None):
        if tools: 
            assert schema is None
            state.sources[data.id]=data
            state.search_attempts=1
            raise ValueError("tool_use_failed")
        assert schema is Research
        return Research(attractions=[Attraction(name="Museum",setting="indoor",source_ids=["S1"]),Attraction(name="Fake",source_ids=["S1"])])
    with patch.object(workflow,"run_task",side_effect=task) as task_mock,patch.object(DestinationSearchTool,"_run",return_value="{}"):
        workflow.research_destination(settings,state)
    assert [x.name for x in state.research.attractions]==["Museum"]
    assert task_mock.call_count==2
    assert not state.notices
    assert state.events[-1].tool=="research_recovery"

def test_raw_page_budget_quotes_without_llm(req,settings):
    state=RunState(req)
    room="Budget hotel rooms cost PKR 4,000–6,000 per room per night."
    meal="Meal for one costs PKR 300–500."
    local="Local taxi rental is PKR 3,000 per car per day including fuel."
    def fake_http(url,**kwargs):
        q=kwargs["json"]["query"]
        assert kwargs["json"]["include_raw_content"]=="text"
        raw=room if "room price" in q else meal if "meal for one" in q else local
        return response([{"title":"Islamabad, Pakistan travel costs","url":"https://example.org/"+str(len(state.sources)),"content":"See rates on our page.","raw_content":raw}])
    with patch("tripmate.tools.destination_search.requests.post",side_effect=fake_http) as post,patch.object(workflow,"run_task",side_effect=AssertionError("AI unnecessary with verified data")) as llm:
        workflow.research_budget_prices(settings,state)
    assert post.call_count==3
    assert state.research.room_per_night.amount==5000
    assert state.research.food_per_person_day.amount==1200
    assert state.research.local_transport_group_day.amount==3000
    assert not llm.called
    assert state.research.food_per_person_day.quote==meal

def test_wrong_route_and_unrelated_activity(req):
    req=req.model_copy(update={"include_intercity":True,"transport":"Road"})
    sources={"S1":source("S1","Mingora and Islamabad travel information","Lahore to Islamabad bus fare PKR 1,500 per person one way. Mingora is scenic.")}
    # A page with both origins in its title can be ambiguous. The quote
    # must explicitly name the correct route for deterministic extraction.
    sources["S1"]=source("S1","Pakistan travel information","Lahore to Islamabad bus fare PKR 1,500 per person one way. Mingora is scenic.")
    assert extract_price("intercity_per_person_roundtrip",req,sources) is None
    sources["S1"]=source("S1","Islamabad sightseeing","Museum entry PKR 100 per person. Park admission PKR 50 per person.")
    fee=extract_price("activity",req,sources,"Park")
    assert fee.amount==50
    assert extract_price("activity",req,sources,"Unknown place") is None

def test_unknown_export_not_zero(req):
    p=make_plan(req,Research(),None)
    assert not has_known_prices(p)
    assert "Known estimated total: Not established" in plain_text(p)
    assert "Known total,UNKNOWN" in budget_csv(p)

def test_remote_unmapped_holds_and_unverified_transfer(req):
    req=req.model_copy(update={"include_intercity":True,"transport":"Road","days":4})
    research=Research(attractions=[Attraction(name="Local museum",setting="indoor",source_ids=["S1"]),
        Attraction(name="Remote park",setting="outdoor",source_ids=["S1"]),
        Attraction(name="Unmapped place",setting="indoor",source_ids=["S1"]),
        Attraction(name="High pass",description="High-altitude trek",setting="outdoor",source_ids=["S1"])])
    base=MapPlace(name="Islamabad",latitude=33.7,longitude=73.1,address="Test")
    points={"local museum":MapPlace(name="Local museum",latitude=33.71,longitude=73.11,address="Test"),
            "remote park":MapPlace(name="Remote park",latitude=36,longitude=75,address="Test"),
            "high pass":MapPlace(name="High pass",latitude=33.8,longitude=73.2,address="Test")}
    weather=Weather(status="partial",location="Islamabad",latitude=33.7,longitude=73.1,days=[DayWeather(date=req.start_date,condition="Cold",low=-1,high=5,code=0)])
    p=make_plan(req,research,weather,mapped_places=points,destination_place=base,mapping_attempted=True)
    names=[slot.name for day in p.days for slot in day.slots]
    assert "Local museum" in names
    assert all(n not in names for n in ("Remote park","Unmapped place","High pass"))
    assert not any(slot.setting for slot in p.days[0].slots+p.days[-1].slots)
    assert any("Remote park" in note and "Unmapped place" in note for note in p.warnings)

def test_dashboard_repeated_source_url_and_unpriced_display(req):
    from pathlib import Path
    from streamlit.testing.v1 import AppTest
    from tripmate.tools.itinerary_generator import ItineraryGeneratorTool
    state=RunState(req)
    state.sources={"S1":Source(id="S1",title="Budget guide",url="https://example.org/same",snippet="General travel information."),
                   "S2":Source(id="S2",title="Budget guide",url="https://example.org/same",snippet="No usable price quote.")}
    state.weather=Weather(status="unavailable")
    ItineraryGeneratorTool(state).run()
    app=AppTest.from_file(Path(__file__).resolve().parents[1]/"app.py",default_timeout=30)
    app.session_state["result"]=state
    app.run()
    assert not app.exception
    assert any(metric.value=="Not established" for metric in app.metric)
