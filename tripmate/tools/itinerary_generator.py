"""Deterministic scheduling and accounting. No network calls or LLM."""
from datetime import timedelta
from math import ceil
from decimal import Decimal, ROUND_HALF_UP
from time import perf_counter
from pydantic import BaseModel, Field, PrivateAttr
from crewai.tools import BaseTool
from tripmate.models import Plan, DailyPlan, Slot, BudgetLine, TravelRequest, Research, Weather
from tripmate.state import RunState

def money(x):
    return float(Decimal(str(x)).quantize(Decimal("0.01"),rounding=ROUND_HALF_UP))

def minute(text):
    h,m=map(int,text.split(":"))
    return 60*h+m

def clock(n):
    return f"{n//60:02d}:{n%60:02d}"

def make_plan(req: TravelRequest, research: Research, weather: Weather | None, strategy="preferences") -> Plan:
    warnings=["All prices are estimates from destination research, not booking quotes.",
              "Travel buffers are planning assumptions (30 minutes), not verified route times. Check opening days and hours before visiting."]
    if req.include_intercity:
        warnings.append("Intercity/international transport cost covers an estimated round trip only; arrival and departure timing must be confirmed.")
    else:
        warnings.append("Travel to and from the destination is excluded from the budget.")
    def estimate(obj):
        return obj.amount if obj and obj.currency.upper()==req.currency else None
    rooms=req.rooms or ceil(req.travelers/2)
    nights=req.days-1
    lodging=estimate(research.room_per_night)
    food=estimate(research.food_per_person_day)
    local=estimate(research.local_transport_group_day)
    intercity=estimate(research.intercity_per_person_roundtrip) if req.include_intercity else 0.0
    weather_by_day={w.date:w for w in (weather.days if weather else [])}
    available=list({a.name.casefold():a for a in research.attractions}.values())
    interests={s.casefold() for s in req.interests}
    days=[]
    activity_sum=0.0
    activity_unknown=False
    cap={"Relaxed":2,"Balanced":3,"Packed":4}[req.pace]
    for i in range(req.days):
        day=req.start_date+timedelta(days=i)
        w=weather_by_day.get(day)
        bad=bool(w and w.unfavorable)
        # Unfavorable weather excludes exposed outdoor activity, under known forecast.
        def ranking(a):
            affinity=len(interests & {x.casefold() for x in a.interests})
            cost=estimate(a.cost_per_person)
            return (-int(bad and a.setting=="indoor"), -affinity if strategy!="economical" else 0,
                    cost is None, cost if strategy=="economical" and cost is not None else 0,
                    -affinity, a.name.casefold())
        picked=[]
        slots=[]
        unknown=[]
        known=0.0
        blocks=[(9*60,12*60),(13*60,17*60),(17*60+30,20*60)]
        if req.include_intercity and req.days>1:
            if i==0:
                blocks=blocks[1:]
                slots.append(Slot(start="09:00",end="12:00",name="Arrival / transfer buffer",description="Placeholder; confirm actual journey and check-in.",cost=None))
            if i==req.days-1:
                blocks=blocks[:1]
        last_area=""
        for start,end in blocks:
            cursor=start
            while len(picked)<cap and cursor<end:
                candidates=sorted((a for a in available if a not in picked and (not bad or a.setting=="indoor")),
                    key=lambda a:(ranking(a)[:2], int(bool(last_area) and a.area!=last_area), ranking(a)[2:]))
                chosen=None
                for a in candidates:
                    begin=max(cursor,minute(a.opens)) if a.opens else cursor
                    close=min(end,minute(a.closes)) if a.closes else end
                    if begin+a.minutes<=close:
                        chosen=(a,begin); break
                if not chosen: break
                a,begin=chosen
                unit=estimate(a.cost_per_person)
                cost=None if unit is None else money(unit*req.travelers)
                if cost is None:
                    activity_unknown=True
                    unknown.append(f"Activity: {a.name}")
                else:
                    activity_sum=money(activity_sum+cost)
                    known=money(known+cost)
                slots.append(Slot(start=clock(begin),end=clock(begin+a.minutes),name=a.name,
                    description=a.description,setting=a.setting,cost=cost,source_ids=a.source_ids))
                picked.append(a)
                cursor=begin+a.minutes+30
                last_area=a.area
        available=[a for a in available if a not in picked]
        if not picked:
            slots.append(Slot(start="13:00" if i==0 and req.include_intercity and req.days>1 else "09:00",
                              end="14:00" if i==0 and req.include_intercity and req.days>1 else "10:00",
                              name="Free time / rest",description="No suitable researched attraction could be scheduled.",cost=0))
        if i!=req.days-1 or not req.include_intercity or req.days==1:
            slots.append(Slot(start="12:00",end="13:00",name="Lunch & rest",description="Meals included separately in the budget."))
        if req.include_intercity and req.days>1 and i==req.days-1:
            slots.append(Slot(start="13:00",end="20:00",name="Departure / transfer buffer",description="Placeholder; confirm travel time and departure.",cost=None))
        for label, amount, mult in [
            ("Accommodation",lodging,rooms if i<nights else 0),
            ("Food",food,req.travelers),
            ("Local transportation",local,1),
            ("Round-trip transportation",intercity,req.travelers if i==0 and req.include_intercity else 0)]:
            if mult==0: continue
            if amount is None: unknown.append(label)
            else: known=money(known+money(amount*mult))
        alt=[a.name for a in available if a.setting=="indoor" and a.name not in [p.name for p in picked]][:2]
        note=(f"{w.condition}; indoor options prioritized due to forecast." if bad else w.condition) if w else "Forecast unavailable for this date; verify nearer departure."
        days.append(DailyPlan(date=day,slots=sorted(slots,key=lambda s:s.start),known_cost=known,
            unknown_costs=unknown,weather_note=note,alternatives=alt))
    def line(category, obj, quantity, note):
        value=estimate(obj)
        return BudgetLine(category=category,amount=0 if quantity==0 else None if value is None else money(value*quantity),
                          note=note,source_ids=obj.source_ids if obj and value is not None else [])
    lines=[
        line("Accommodation",research.room_per_night,rooms*nights,f"{rooms} room(s) × {nights} night(s); two travelers per room assumed unless specified"),
        line("Food",research.food_per_person_day,req.days*req.travelers,"Per person per day"),
        line("Local transport",research.local_transport_group_day,req.days,"Shared group cost per day"),
        line("Round-trip transport",research.intercity_per_person_roundtrip,req.travelers if req.include_intercity else 0,"Per traveler round trip; excluded when not requested"),
        BudgetLine(category="Activities",amount=activity_sum,note="Known activity fees only" if activity_unknown else "Known planned activity fees",
                   source_ids=list(dict.fromkeys(s for d in days for slot in d.slots if slot.cost is not None and slot.setting for s in slot.source_ids)))]
    subtotal=money(sum(l.amount or 0 for l in lines))
    # Align rounding to daily costs. The difference can be a few cents.
    difference=money(subtotal-sum(d.known_cost for d in days))
    days[-1].known_cost=money(days[-1].known_cost+difference)
    contingency=money(subtotal*.1)
    total=money(subtotal+contingency)
    incomplete=activity_unknown or any(l.amount is None for l in lines)
    remaining=None if incomplete else money(req.budget-total)
    status="Known costs exceed budget" if total>req.budget else "Incomplete estimate" if incomplete else "Within estimated budget"
    if incomplete: warnings.append("Some costs are unknown or in another currency. The known total is a lower-bound estimate; remaining budget cannot be determined.")
    if not research.attractions: warnings.append("No sourced attractions could be validated. This plan is incomplete.")
    if any(not any(s.setting for s in d.slots) for d in days): warnings.append("Some days contain only free time or transfer placeholders due to limited research or weather.")
    if not weather or len(weather.days)<req.days: warnings.append("Some forecasts are unavailable; check weather closer to departure.")
    if total>req.budget: warnings.append("Reduce accommodation/transport costs or select lower-cost attractions; no booking is performed.")
    packing=["Identification and travel documents","Phone, charger and power bank","Comfortable shoes","Reusable water bottle","Personal essentials"]
    if any(w.low is not None and w.low<15 for w in weather_by_day.values()): packing.append("Warm layers")
    if any(w.unfavorable for w in weather_by_day.values()): packing.append("Rain protection; check official local advisories")
    if any(w.high is not None and w.high>25 for w in weather_by_day.values()): packing.append("Sun protection and breathable clothing")
    return Plan(request=req,days=days,budget_lines=lines,known_subtotal=subtotal,contingency=contingency,
        known_total=total,remaining=remaining,incomplete=incomplete,status=status,warnings=warnings,packing=packing)

class ItineraryArgs(BaseModel):
    strategy: str = Field(default="preferences",description="Use preferences or economical to prioritize lower estimated activity costs")

class ItineraryGeneratorTool(BaseTool):
    name: str = "itinerary_generator_tool"
    description: str = "Generate the actual schedule and budget from validated request, sourced research and actual forecast. Choose preferences or economical strategy."
    args_schema: type[BaseModel] = ItineraryArgs
    _state: RunState = PrivateAttr()
    def __init__(self,state,**kwargs):
        super().__init__(**kwargs)
        self._state=state
    def _run(self,strategy="preferences"):
        start=perf_counter()
        try:
            if strategy not in ("preferences","economical"): strategy="preferences"
            self._state.plan=make_plan(self._state.request,self._state.research,self._state.weather,strategy)
            p=self._state.plan
            self._state.record("Itinerary Architect",self.name,"completed",perf_counter()-start,f"Generated {len(p.days)} days; {p.status}",strategy)
            return p.model_dump_json()
        except (ValueError,TypeError,ArithmeticError):
            self._state.record("Itinerary Architect",self.name,"failed",perf_counter()-start,"Scheduling or calculation failed",strategy)
            return '{"error":"Itinerary calculation failed"}'
