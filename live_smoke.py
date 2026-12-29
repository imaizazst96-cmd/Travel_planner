"""Optional LIVE smoke test. Consumes actual API quota; never runs in CI."""
import os
os.environ.setdefault("LITELLM_LOCAL_MODEL_COST_MAP","True")
os.environ.setdefault("OTEL_SDK_DISABLED","true")
import sys
from datetime import date,timedelta
from tripmate.config import Settings
from tripmate.models import TravelRequest
from tripmate.workflow import plan_trip
from tripmate.state import RunState
from tripmate.tools.destination_search import DestinationSearchTool
from tripmate.tools.weather_checker import WeatherCheckerTool

s=Settings.load()
if s.missing():
    raise SystemExit("Set both keys in .env.")
r=TravelRequest(origin="Mingora, Pakistan",destination="Islamabad, Pakistan",start_date=date.today()+timedelta(days=1),
                days=2,travelers=2,budget=50000,currency="PKR",include_intercity=False)
if "--crew" in sys.argv:
    state=plan_trip(s,r,lambda a,b:print(a,b))
    print("Plan available:",bool(state.plan))
else:
    state=RunState(r)
    DestinationSearchTool(s,state).run(query="top tourist attractions")
    WeatherCheckerTool(s,state).run(location=r.destination)
for event in state.events:
    print(event.tool,event.status,event.summary,"recovery:",event.recovery)
required={"destination_search_tool","weather_checker_tool"}|({"itinerary_generator_tool"} if "--crew" in sys.argv else set())
passed={e.tool for e in state.events if e.status=="completed"}
raise SystemExit(0 if required<=passed else 1)
