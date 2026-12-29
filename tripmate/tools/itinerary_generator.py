"""Deterministic scheduling and accounting. No network calls or LLM."""
from datetime import timedelta
import re
from math import ceil
from decimal import Decimal, ROUND_HALF_UP
from time import perf_counter
from pydantic import BaseModel, Field, PrivateAttr
from crewai.tools import BaseTool
from tripmate.models import Plan, DailyPlan, Slot, BudgetLine, TravelRequest, Research, Weather, MapPlace
from tripmate.state import RunState
from tripmate.geo import distance_km
from tripmate.budget import allocate_budget

def money(x):
    return float(Decimal(str(x)).quantize(Decimal("0.01"),rounding=ROUND_HALF_UP))

def minute(text):
    h,m=map(int,text.split(":"))
    return 60*h+m

def clock(n):
    return f"{n//60:02d}:{n%60:02d}"

def make_plan(req: TravelRequest, research: Research, weather: Weather | None, strategy="preferences",
              place_weather=None,mapped_places=None,origin_place=None,destination_place=None,mapping_attempted=False) -> Plan:
    place_weather=place_weather or {}
    mapped_places=mapped_places or {}
    site_days={key:{d.date:d for d in w.days} for key,w in place_weather.items()}
    # A validated destination weather geocode is also a legitimate city
    # center when OSM couldn't resolve the endpoint. No LLM coordinates.
    base=destination_place
    if base is None and weather and weather.latitude is not None and weather.longitude is not None and weather.status in ("available","partial","unavailable") and weather.location:
        try:
            base=MapPlace(name=req.destination,latitude=weather.latitude,longitude=weather.longitude,address=weather.location,source="Open-Meteo geocoding")
        except ValueError: pass
    long_road=bool(req.include_intercity and req.days>1 and "flight" not in req.transport.casefold()
                   and (not origin_place or not base or distance_km(origin_place,base)>100))
    warnings=["Source-backed prices are estimates from retrieved search text, not binding booking quotes. Unknown prices are not invented.",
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
    held=[]
    if mapping_attempted:
        eligible=[]
        for a in available:
            point=mapped_places.get(a.name.casefold())
            if not base or not point:
                held.append(a.name+" (location or base unverified)")
            elif distance_km(base,point)>75:
                held.append(a.name+" (outside conservative single-base day-trip radius)")
            else:
                eligible.append(a)
        available=eligible
        if held:
            warnings.append("Not scheduled; verify a separate route or base: "+", ".join(held)+". The 75 km straight-line screening radius is a conservative planning rule, not a driving distance.")
    interests={s.casefold() for s in req.interests}
    days=[]
    activity_sum=0.0
    activity_unknown=False
    cap={"Relaxed":2,"Balanced":3,"Packed":4}[req.pace]
    for i in range(req.days):
        day=req.start_date+timedelta(days=i)
        w=weather_by_day.get(day)
        bad=bool(w and w.unfavorable)
        # Exclude exposed/unknown activities when either the base or exact-site
        # forecast flags adverse conditions. Missing forecasts remain tentative.
        def site_day(a):
            return site_days.get(a.name.casefold(),{}).get(day)
        def suitable(a):
            site=site_day(a)
            if a.setting=="indoor": return True
            if bad or bool(site and site.unfavorable): return False
            # Forecast alone does not verify winter mountain access. Hold
            # exposed high-altitude trips if freezing or site data missing.
            elevated=bool(re.search(r"\b(?:high[- ]altitude|mountaineer\w*|trek\w*|summit|glacier|mountain pass)\b",a.name+" "+a.description,re.I))
            freezing=bool((w and w.low is not None and w.low<=0) or (site and site.low is not None and site.low<=0))
            if mapping_attempted and elevated and (freezing or not site or not site.available):
                return False
            return True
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
                blocks=[] if long_road else blocks[1:]
                slots.append(Slot(start="09:00",end="20:00" if long_road else "12:00",name="Travel to destination / check-in",
                    description="Reserved travel day; verify actual route, vehicle, road conditions and arrival time." if long_road else "Transfer buffer; confirm actual journey and check-in.",cost=None))
            if i==req.days-1:
                blocks=[] if long_road else blocks[:1]
        last_area=""
        previous_place=base if mapping_attempted else None
        previous_end=9*60
        for start,end in blocks:
            cursor=start
            while len(picked)<cap and cursor<end:
                def proximity(a):
                    point=mapped_places.get(a.name.casefold())
                    return distance_km(previous_place,point) if previous_place and point else 10000
                candidates=sorted((a for a in available if a not in picked and suitable(a)),
                    key=lambda a:(ranking(a)[:2], int(bool(last_area) and a.area!=last_area), proximity(a), ranking(a)[2:]))
                chosen=None
                for a in candidates:
                    point=mapped_places.get(a.name.casefold())
                    # Approximate extra buffer, not a route or a driving ETA.
                    if mapping_attempted and previous_place and point:
                        # Account for transfer from the base at the start, all
                        # between-site travel, and return to base. Conservative
                        # straight-line screening; not a verified road ETA.
                        transfer=max(30,ceil(distance_km(previous_place,point)*1.5/30*60))
                        earliest=max(cursor,previous_end+transfer)
                    else:
                        additional=max(0,ceil(distance_km(previous_place,point)*1.5/30*60)-30) if previous_place and point else 0
                        earliest=cursor+additional
                    begin=max(earliest,minute(a.opens)) if a.opens else earliest
                    close=min(end,minute(a.closes)) if a.closes else end
                    if mapping_attempted and a.setting!="indoor":
                        close=min(close,17*60)
                    if mapping_attempted and base and point:
                        back=max(30,ceil(distance_km(point,base)*1.5/30*60))
                        close=min(close,20*60-back)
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
                sd=site_day(a)
                actual=sd if sd and sd.available else w
                note=("Site forecast: " if sd and sd.available else "Destination forecast: ")+actual.condition if actual and actual.available else "Forecast unavailable — activity tentative; verify before visit."
                if actual and actual.unfavorable: note+="; indoor only if local access is safe."
                point=mapped_places.get(a.name.casefold())
                if point and not (sd and sd.available): note+=" Site-specific forecast unavailable; verify local conditions."
                slots.append(Slot(start=clock(begin),end=clock(begin+a.minutes),name=a.name,
                    description=a.description,setting=a.setting,cost=cost,
                    source_ids=list(dict.fromkeys(a.source_ids+(a.cost_per_person.source_ids if cost is not None else []))),
                    weather_note=note,map_place=point,
                    cost_quote=(a.cost_per_person.quote if cost is not None else ""),
                    cost_low=money((a.cost_per_person.min_amount if a.cost_per_person.min_amount is not None else unit)*req.travelers) if cost is not None else None,
                    cost_high=money((a.cost_per_person.max_amount if a.cost_per_person.max_amount is not None else unit)*req.travelers) if cost is not None else None))
                picked.append(a)
                previous_end=begin+a.minutes
                cursor=previous_end+30
                last_area=a.area
                previous_place=point
        available=[a for a in available if a not in picked]
        if not picked and not (long_road and i in (0,req.days-1)):
            slots.append(Slot(start="13:00" if i==0 and req.include_intercity and req.days>1 else "09:00",
                              end="14:00" if i==0 and req.include_intercity and req.days>1 else "10:00",
                              name="Free time / rest",description="No suitable researched attraction could be scheduled.",cost=0))
        if (i!=req.days-1 or not req.include_intercity or req.days==1) and not (long_road and i==0):
            slots.append(Slot(start="12:00",end="13:00",name="Lunch & rest",description="Meals included separately in the budget."))
        if req.include_intercity and req.days>1 and i==req.days-1:
            slots.append(Slot(start="09:00" if long_road else "13:00",end="20:00",name="Return journey / departure",
                description="Reserved travel day; verify actual route and weather along the road." if long_road else "Transfer buffer; confirm travel time and departure.",cost=None))
        for label, amount, mult in [
            ("Accommodation",lodging,rooms if i<nights else 0),
            ("Food",food,req.travelers),
            ("Local transportation",local,1),
            ("Round-trip transportation",intercity,req.travelers if i==0 and req.include_intercity else 0)]:
            if mult==0: continue
            if amount is None: unknown.append(label)
            else: known=money(known+money(amount*mult))
        alt=[a.name for a in available if a.setting=="indoor" and a.name not in [p.name for p in picked]][:2]
        risky_sites=sum(bool(d.get(day) and d[day].unfavorable) for d in site_days.values())
        note=(f"{w.condition}; exposed activities excluded. Indoor options only if local access is safe." if bad else w.condition) if w and w.available else "Destination forecast unavailable for this date; exposed activities are tentative."
        if risky_sites: note+=f" {risky_sites} mapped place(s) have adverse site forecasts; exposed visits excluded."
        if w and w.snow_or_ice: note+=" Snow/ice forecast: avoid exposed walks and check road advisories."
        days.append(DailyPlan(date=day,slots=sorted(slots,key=lambda s:s.start),known_cost=known,
            unknown_costs=unknown,weather_note=note,alternatives=alt))
    def line(category, obj, quantity, note):
        value=estimate(obj)
        known=value is not None and quantity>0
        low=money((obj.min_amount if obj.min_amount is not None else value)*quantity) if known else (0 if quantity==0 else None)
        high=money((obj.max_amount if obj.max_amount is not None else value)*quantity) if known else (0 if quantity==0 else None)
        return BudgetLine(category=category,amount=0 if quantity==0 else None if value is None else money(value*quantity),
                          note=note+(" — "+obj.note if known and obj.note else ""),
                          source_ids=obj.source_ids if known else [],complete=quantity==0 or known,
                          low=low,high=high,quotes=[obj.quote] if known and obj.quote else [])
    lines=[
        line("Accommodation",research.room_per_night,rooms*nights,f"{rooms} room(s) × {nights} night(s); two travelers per room assumed unless specified"),
        line("Food",research.food_per_person_day,req.days*req.travelers,"Per person per day"),
        line("Local transport",research.local_transport_group_day,req.days,"Shared group cost per day"),
        line("Round-trip transport",research.intercity_per_person_roundtrip,req.travelers if req.include_intercity else 0,"Per traveler round trip; excluded when not requested"),
        BudgetLine(category="Activities",amount=None if (activity_unknown or not research.attractions or bool(held)) and activity_sum==0 and not any(slot.setting and slot.cost is not None for d in days for slot in d.slots) else activity_sum,note="Known activity fees only; others unknown" if activity_unknown or held or not research.attractions else "Known planned activity fees",
                   source_ids=list(dict.fromkeys(s for a in research.attractions if a.cost_per_person is not None
                       and any(slot.name==a.name and slot.setting and slot.cost is not None for d in days for slot in d.slots)
                       for s in a.cost_per_person.source_ids)),
                   complete=not activity_unknown and not bool(held) and bool(research.attractions),
                   low=money(sum(slot.cost_low or 0 for d in days for slot in d.slots if slot.setting)),
                   high=money(sum(slot.cost_high or 0 for d in days for slot in d.slots if slot.setting)),
                   quotes=list(dict.fromkeys(slot.cost_quote for d in days for slot in d.slots if slot.cost_quote)))]
    allocation=allocate_budget(req,lines)
    subtotal=money(sum(l.amount or 0 for l in lines))
    # Align rounding to daily costs. The difference can be a few cents.
    difference=money(subtotal-sum(d.known_cost for d in days))
    days[-1].known_cost=money(days[-1].known_cost+difference)
    contingency=money(subtotal*.1)
    total=money(subtotal+contingency)
    incomplete=any(not l.complete or l.amount is None for l in lines)
    remaining=None if incomplete else money(req.budget-total)
    status="Known costs exceed budget" if total>req.budget else "Incomplete estimate" if incomplete else "Within estimated budget"
    if incomplete: warnings.append("Some costs are unknown or in another currency. The known total excludes unknown expenses; remaining budget cannot be determined.")
    if not research.attractions: warnings.append("No sourced attractions could be validated. This plan is incomplete.")
    if any(not any(s.setting for s in d.slots) for d in days): warnings.append("Some days contain only free time or transfer placeholders due to limited research or weather.")
    if not weather or weather.status!="available": warnings.append("Some destination forecasts are unavailable; outdoor visits on those dates are tentative. Check again closer to departure.")
    if long_road: warnings.append("First and last days are reserved for longer or unverified intercity transfers; this is not a verified driving duration.")
    if mapped_places: warnings.append("Mapped pins show OSM feature coordinates, not guaranteed entrances. Site forecasts are model estimates; weather and road closures can change.")
    if place_weather and any(r.status!="available" for r in place_weather.values()): warnings.append("Some site-specific forecast dates are unavailable; city forecast is not a guarantee of mountain conditions.")
    if total>req.budget: warnings.append("Reduce accommodation/transport costs or select lower-cost attractions; no booking is performed.")
    packing=["Identification and travel documents","Phone, charger and power bank","Comfortable shoes","Reusable water bottle","Personal essentials"]
    if any(w.low is not None and w.low<15 for w in weather_by_day.values()): packing.append("Warm layers")
    if any(w.unfavorable for w in weather_by_day.values()): packing.append("Rain protection; check official local advisories")
    if any(w.snow_or_ice for w in weather_by_day.values()) or any(w.snow_or_ice for days in site_days.values() for w in days.values()): packing.append("Winter layers and suitable footwear; avoid exposed icy paths")
    if any(w.high is not None and w.high>25 for w in weather_by_day.values()): packing.append("Sun protection and breathable clothing")
    return Plan(request=req,days=days,budget_lines=lines,known_subtotal=subtotal,contingency=contingency,
        known_total=total,remaining=remaining,incomplete=incomplete,status=status,warnings=warnings,packing=packing,allocation=allocation)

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
            self._state.plan=make_plan(self._state.request,self._state.research,self._state.weather,strategy,
                self._state.place_weather,self._state.mapped_places,self._state.origin_place,self._state.destination_place,
                mapping_attempted=bool(self._state.mapped_places or self._state.unmapped_places or self._state.destination_place))
            p=self._state.plan
            self._state.record("Itinerary Architect",self.name,"completed",perf_counter()-start,f"Generated {len(p.days)} days; {p.status}",strategy)
            return p.model_dump_json()
        except (ValueError,TypeError,ArithmeticError):
            self._state.record("Itinerary Architect",self.name,"failed",perf_counter()-start,"Scheduling or calculation failed",strategy)
            return '{"error":"Itinerary calculation failed"}'
