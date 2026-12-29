from unittest.mock import patch
from tripmate import workflow
from tripmate.agents import create_agent
from tripmate.models import Research,Attraction,Source,Weather
from tripmate.state import RunState
from tripmate.tools.itinerary_generator import ItineraryGeneratorTool
from tripmate.tools.destination_search import DestinationSearchTool
from tripmate.tools.weather_checker import WeatherCheckerTool

def test_groq_agent_initialization(settings):
    for role in ("coordinator","research","weather","planner"):
        a=create_agent(role,settings)
        assert "gpt-oss-20b" in a.llm.model

def test_source_filter(req):
    state=RunState(req)
    state.sources["S1"]=Source(id="S1",title="Good",url="https://example.org",snippet="Good is a test attraction.")
    r=Research(attractions=[Attraction(name="Good",source_ids=["S1"]),Attraction(name="Invented",source_ids=["S99"])])
    assert [a.name for a in workflow.sanitize_research(r,state).attractions]==["Good"]

def test_workflow_recovery(req,settings):
    calls=[]
    def fake_task(settings,role,description,expected,tools=None,schema=None):
        calls.append(role)
        if role=="research":
            return Research()
        return "Done"
    def search(self,query):
        self._state.sources["S1"]=Source(id="S1",title="Test",url="https://example.org",snippet="Example")
        self._state.record("Destination Explorer",self.name,"completed",.1,"Mock test result")
        return "{}"
    def weather(self,location):
        self._state.weather=Weather(status="unavailable",message="No test forecast")
        self._state.record("Weather Specialist",self.name,"unavailable",.1,"No test forecast")
        return self._state.weather.model_dump_json()
    with patch.object(workflow,"run_task",side_effect=fake_task),patch.object(DestinationSearchTool,"_run",search),patch.object(WeatherCheckerTool,"_run",weather),patch.object(workflow,"research_budget_prices") as price_research:
        state=workflow.plan_trip(settings,req)
    price_research.assert_called_once()
    assert calls==["coordinator","research","research","weather","planner"]
    assert state.plan and len(state.plan.days)==3
    assert all(e.recovery for e in state.events)
    assert {e.tool for e in state.events}=={"destination_search_tool","weather_checker_tool","itinerary_generator_tool"}

def test_streamlit_home():
    from streamlit.testing.v1 import AppTest
    from pathlib import Path
    app=AppTest.from_file(Path(__file__).resolve().parents[1] / "app.py",default_timeout=30).run()
    assert not app.exception

def test_streamlit_results_dashboard(req):
    from pathlib import Path
    from streamlit.testing.v1 import AppTest
    from tripmate.models import DayWeather,Estimate
    state=RunState(req)
    state.sources["S1"]=Source(id="S1",title="Example attraction",url="https://example.org",snippet="Test only")
    state.research=Research(attractions=[Attraction(name="Museum test",setting="indoor",source_ids=["S1"],cost_per_person=Estimate(amount=100,currency="PKR",source_ids=["S1"]))])
    state.weather=Weather(status="partial",days=[DayWeather(date=req.start_date,condition="Rain",high=20,low=10,rain_probability=80)])
    ItineraryGeneratorTool(state).run(strategy="preferences")
    app=AppTest.from_file(Path(__file__).resolve().parents[1]/"app.py",default_timeout=30)
    app.session_state["result"]=state
    app.run()
    assert not app.exception
    assert any("Your trip to" in h.value for h in app.header)
