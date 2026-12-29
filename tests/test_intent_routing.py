"""Regression for comprehensive trip request mistaken for a weather query."""
from pathlib import Path
from unittest.mock import patch
import pytest
from tripmate import chat, workflow
from tripmate.models import Intake, ChatReply, Weather, Research, Attraction, MapPlace, Source
from tripmate.state import RunState
from tripmate.tools.itinerary_generator import ItineraryGeneratorTool

COMPREHENSIVE="""We are a group of four friends planning a 7-day holiday from Mingora, Swat, to Gilgit-Baltistan from January 5 to January 11, 2027.
Our total combined budget is PKR 120,000, including round-trip road transportation, accommodation, food, local transportation and recreational activities.
We want to explore Gilgit, Hunza, Karimabad, Attabad Lake and other nearby tourist attractions. We prefer natural scenery, historical places, photography and local food.
Please prepare a comprehensive travel plan considering the following requirements:
Search the internet for famous tourist attractions and winter accessibility. Retrieve actual weather forecasts for every day of our trip. Avoid outdoor activities during snowfall. Arrange attractions geographically, account for departure and return, find source-backed prices, arrange two budget-friendly hotel rooms, divide our budget into expenses, provide a day-by-day itinerary with interactive map, and include references."""

@pytest.mark.parametrize("question,expected",[
    (COMPREHENSIVE,"plan"),
    ("Plan a 7-day trip from Swat to Gilgit and check the weather, budget and map.","plan"),
    ("I want to go on holidays to Gilgit. Plan me the trip; check snowfall.","plan"),
    ("Give me a day-by-day itinerary with forecast.","plan"),
    ("Plan my holidays in Switzerland.","plan"),
    ("What is the weather in Gilgit tomorrow?","weather"),
    ("Will it snow in Kalam during the next five days?","weather"),
    ("What is the weather for my trip?","weather"),
    ("Give me five famous places in Swat.","search"),
    ("What is the total cost of my saved trip?","search"),
    ("Recommend five places in Swat and check the weather for tomorrow.","mixed"),
])
def test_intent(question,expected):
    assert chat.classify_intent(question)==expected

def test_comprehensive_does_not_call_weather_only(settings):
    with patch.object(chat,"_weather_answer") as weather,patch.object(chat,"_search_answer") as search:
        a=chat.answer_question(settings,COMPREHENSIVE)
    assert a.planning_prompt==COMPREHENSIVE
    assert not weather.called and not search.called
    assert a.weather is None

def test_mixed_returns_both(settings,req):
    web=chat.Answer(ChatReply(answer="Five actual test locations"),RunState())
    web.state.record("Destination Explorer","destination_search_tool","completed",0,"mock")
    w=Weather(status="unavailable",location="Swat")
    forecast=chat.Answer(ChatReply(answer="Forecast unavailable"),RunState(),w,req.start_date,req.end_date)
    forecast.state.record("Weather Specialist","weather_checker_tool","unavailable",0,"mock")
    with patch.object(chat,"_search_answer",return_value=web) as search,patch.object(chat,"_weather_answer",return_value=forecast) as weather:
        a=chat.answer_question(settings,"Recommend five places in Swat and check the weather for tomorrow.")
    assert search.called and weather.called
    assert "Five actual test locations" in a.reply.answer and "Forecast unavailable" in a.reply.answer
    assert a.weather==w and len(a.state.events)==2

def test_chat_submission_transfers_full_prompt_and_confirmation(req,monkeypatch):
    from streamlit.testing.v1 import AppTest
    monkeypatch.setenv("GROQ_API_KEY","mock_groq")
    monkeypatch.setenv("TAVILY_API_KEY","mock_tavily")
    req=req.model_copy(update={"destination":"Gilgit, Pakistan","travelers":4,"rooms":2,"days":7,"budget":120000,"include_intercity":True,"notes":"Visit Hunza, Karimabad and Attabad Lake; winter access."})
    state=RunState(req)
    state.sources["S1"]=Source(id="S1",title="Test museum",url="https://example.org/museum",snippet="Test fixture")
    state.research=Research(attractions=[Attraction(name="Museum",setting="indoor",source_ids=["S1"])])
    state.mapped_places["museum"]=MapPlace(name="Museum",latitude=35.9,longitude=74.3,address="Test fixture only")
    state.weather=Weather(status="unavailable",message="Mock forecast unavailable")
    ItineraryGeneratorTool(state).run(strategy="preferences")
    app=AppTest.from_file(Path(__file__).resolve().parents[1]/"app.py",default_timeout=30)
    with patch.object(workflow,"understand",return_value=Intake(request=req)) as understand,patch.object(workflow,"plan_trip",return_value=state) as plan:
        app.run()
        assert not app.exception
        app.chat_input[0].set_value(COMPREHENSIVE).run()
        assert not app.exception, app.exception
        assert app.radio(key="main_page").value=="Plan a trip"
        assert app.text_area(key="trip_request_text").value==COMPREHENSIVE
        understand.assert_called_once()
        assert understand.call_args.args[1]==COMPREHENSIVE
        assert not plan.called
        app.button(key="plan_btn").click().run()
        assert not app.exception,app.exception
        plan.assert_called_once()
        assert plan.call_args.args[1].budget==120000
        assert plan.call_args.args[1].rooms==2
        assert {tab.label for tab in app.tabs}>={"Itinerary","Weather","Map","Budget","Discover","Packing"}
