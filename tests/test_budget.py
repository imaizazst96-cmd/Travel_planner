"""Synthetic fixtures only: verify price evidence, arithmetic and graceful uncertainty."""
from unittest.mock import Mock, patch
import pytest
from tripmate.budget import verify_estimate, allocate_budget, price_range, cents
from tripmate.models import Source, Estimate, Research, Attraction, BudgetLine, BudgetResearch
from tripmate.state import RunState
from tripmate.workflow import research_budget_prices, sanitize_research
from tripmate.tools.itinerary_generator import make_plan
from tripmate.ui.export import budget_csv

def evidence(quote,title="Islamabad, Pakistan cost information",url="https://example.org/travel"):
    return {"S1":Source(id="S1",title=title,url=url,snippet=quote)}

def candidate(quote,basis,amount=1,currency="PKR"):
    return Estimate(amount=amount,currency=currency,source_ids=["S1"],quote=quote,basis=basis)

def test_source_range_overrides_llm_price(req):
    q="Rooms cost PKR 4,000–6,000 per room per night"
    out=verify_estimate(candidate(q,"room_night",999999),"room_per_night",req,evidence(q))
    assert (out.amount,out.min_amount,out.max_amount)==(5000,4000,6000)
    assert out.quote==q and "midpoint" in out.note
    p=make_plan(req,Research(room_per_night=out),None)
    line=p.budget_lines[0]
    assert (line.amount,line.low,line.high)==(10000,8000,12000)
    assert line.quotes==[q]

@pytest.mark.parametrize("quote,basis,source",[
    ("PKR 1,000 per room per night","room_night","PKR 8,000 per room per night"),
    ("USD 100 per room per night","room_night","USD 100 per room per night"),
    ("Room PKR 5,000","room_night","Room PKR 5,000"),
    ("PKR 3,000 per person per night","room_night","PKR 3,000 per person per night"),
    ("Room starting from PKR 2,000 per night","room_night","Room starting from PKR 2,000 per night"),
    ("Room PKR 5,000 per night or PKR 8,000 per night","room_night","Room PKR 5,000 per night or PKR 8,000 per night"),
])
def test_reject_unsubstantiated_or_ambiguous_price(req,quote,basis,source):
    assert verify_estimate(candidate(quote,basis),"room_per_night",req,evidence(source)) is None

def test_unrelated_location(req):
    q="Rooms PKR 4,000 per room per night"
    assert verify_estimate(candidate(q,"room_night"),"room_per_night",req,evidence(q,"Lahore Pakistan")) is None

def test_meals_and_roundtrip(req):
    q="PKR 300-500 per person per meal"
    food=verify_estimate(candidate(q,"food_person_meal"),"food_per_person_day",req,evidence(q))
    assert food.amount==1200 and food.min_amount==900 and food.max_amount==1500
    assert "3 meals/day" in food.note
    req=req.model_copy(update={"include_intercity":True,"transport":"By road"})
    q="Mingora to Islamabad bus fare PKR 1,500 per person one way"
    trip=verify_estimate(candidate(q,"intercity_person_oneway"),"intercity_per_person_roundtrip",req,evidence(q))
    assert trip.amount==3000
    assert "same return fare" in trip.note
    q2="Lahore to Islamabad bus fare PKR 1,500 per person one way"
    assert verify_estimate(candidate(q2,"intercity_person_oneway"),"intercity_per_person_roundtrip",req,evidence(q2)) is None

def test_vehicle_fuel_and_currency(req):
    q="Local taxi rental PKR 5,000 per car per day"
    assert not verify_estimate(candidate(q,"local_vehicle_day"),"local_transport_group_day",req,evidence(q))
    q+=" including fuel"
    assert verify_estimate(candidate(q,"local_vehicle_day"),"local_transport_group_day",req,evidence(q)).amount==5000
    assert price_range("Rs. 3,000-5,000 per room per night","PKR","Islamabad Pakistan")== (3000,5000)
    assert price_range("Rs 500","PKR","unknown")==None

def test_free_entry(req):
    q="Museum free admission"
    v=verify_estimate(candidate(q,"activity_free"),"activity",req,evidence(q),place="Museum")
    assert v and v.amount==0
    q="Museum free entry only for residents"
    assert not verify_estimate(candidate(q,"activity_free"),"activity",req,evidence(q),place="Museum")

def test_exact_unknown_allocation(req):
    req=req.model_copy(update={"budget":60000.13,"include_intercity":True})
    p=make_plan(req,Research(),None)
    a=p.allocation
    assert sum(cents(l.cap) for l in a.lines)==cents(req.budget)
    assert all(l.known_estimate is None for l in a.lines)
    assert "Provisional" in a.status
    assert abs(a.lines[-1].cap-6000.01)<.001
    assert p.remaining is None

def test_partial_over_budget_and_zero_recreation(req):
    def line(cat,value,complete=True):
        return BudgetLine(category=cat,amount=value,complete=complete,source_ids=["S1"] if value else [])
    lines=[line("Accommodation",10000),line("Food",None,False),
        line("Local transport",5000),line("Round-trip transport",None,False),line("Activities",0)]
    a=allocate_budget(req,lines)
    caps={l.category:l for l in a.lines}
    assert caps["Stay"].cap==10000
    assert caps["Recreation"].cap==0
    assert caps["Travel"].known_estimate==5000 and not caps["Travel"].complete
    assert caps["Food"].known_estimate is None and caps["Food"].cap>0
    assert sum(cents(l.cap) for l in a.lines)==cents(req.budget)
    a=allocate_budget(req.model_copy(update={"budget":10000}),lines)
    assert a.known_shortfall==5000 and a.lines[-1].cap==0
    assert sum(cents(l.cap) for l in a.lines)==1000000
    assert "exceed" in a.status

def test_one_day_and_export(req):
    p=make_plan(req.model_copy(update={"days":1}),Research(),None)
    assert p.allocation.lines[2].category=="Stay" and p.allocation.lines[2].cap==0
    assert "Spending allocation" in budget_csv(p)

def test_sanitize_discards_old_unsourced_estimate(req):
    state=RunState(req)
    state.sources=evidence("No price data")
    result=sanitize_research(Research(room_per_night=Estimate(amount=5000,currency="PKR",source_ids=["S1"])),state)
    assert result.room_per_night is None

def test_targeted_tavily_budget_research(req,settings):
    state=RunState(req)
    q="Rooms cost PKR 5,000 per room per night"
    response=Mock()
    response.json.return_value={"results":[{"title":"Islamabad Pakistan", "url":"https://example.org/hotel","content":q}]}
    output=BudgetResearch(room_per_night=candidate(q,"room_night",17))
    with patch("tripmate.tools.destination_search.requests.post",return_value=response) as http, patch("tripmate.workflow.run_task",return_value=output):
        research_budget_prices(settings,state)
    assert http.call_count==3
    assert state.budget_search_attempts==3 and state.search_attempts==0
    assert http.call_args.args[0]=="https://api.tavily.com/search"
    assert state.research.room_per_night.amount==5000
    assert state.research.food_per_person_day is None
    assert state.events[-1].tool=="price_evidence_validation"
