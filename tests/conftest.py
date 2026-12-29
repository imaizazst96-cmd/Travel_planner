import os
os.environ["LITELLM_LOCAL_MODEL_COST_MAP"]="True"
os.environ["OTEL_SDK_DISABLED"]="true"
os.environ["CREWAI_DISABLE_TELEMETRY"]="true"
import pytest
from datetime import date,timedelta
from tripmate.models import TravelRequest
from tripmate.config import Settings
@pytest.fixture
def req():
    return TravelRequest(origin="Mingora",destination="Islamabad, Pakistan",start_date=date.today()+timedelta(days=1),
                         days=3,travelers=2,budget=50000,currency="PKR",interests=["Nature"],include_intercity=False)
@pytest.fixture
def settings(): return Settings("test_groq","test_tavily",max_search_calls=2)
