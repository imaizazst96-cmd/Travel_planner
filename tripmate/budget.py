"""Source-grounded expense estimates and exact, deterministic budget envelopes.

An LLM can identify a quote, never choose its price. We check the literal
quoted text against retrieved Tavily evidence, parse amounts/unit/currency,
then normalize using transparent arithmetic. Unverifiable prices stay unknown.
"""
import re
from decimal import Decimal, ROUND_HALF_UP
from math import ceil
from tripmate.models import Estimate, TravelRequest, BudgetLine, BudgetAllocation, BudgetAllocationLine

UNITS = {
    "room_per_night": ("room_night",),
    "food_per_person_day": ("food_person_day","food_person_meal"),
    "local_transport_group_day": ("local_group_day","local_person_day","local_vehicle_day"),
    "intercity_per_person_roundtrip": ("intercity_person_roundtrip","intercity_person_oneway","intercity_group_roundtrip","intercity_group_oneway","intercity_vehicle_roundtrip","intercity_vehicle_oneway"),
    "activity": ("activity_person","activity_free"),
}
# Only same-currency prices. Ambiguous symbols are not currency conversion.
CURRENCY={"PKR":r"PKR|Pakistani\s+rupees?", "USD":r"USD|US\$|US\s+dollars?",
          "EUR":r"EUR|€|euros?", "GBP":r"GBP|£|British\s+pounds?",
          "AED":r"AED|UAE\s+dirhams?", "SAR":r"SAR|Saudi\s+riyals?",
          "CAD":r"CAD|CA\$|Canadian\s+dollars?", "AUD":r"AUD|AU\$|Australian\s+dollars?",
          "TRY":r"TRY|₺|Turkish\s+lira", "INR":r"INR|₹|Indian\s+rupees?",
          "JPY":r"JPY|Japanese\s+yen", "CNY":r"CNY|Chinese\s+yuan"}
NUM=r"(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d{1,2})?"
RANGE=r"(?:\s*(?:[-–—]|to)\s*)"
def norm(text):
    return " ".join(str(text).split()).casefold()

def dec(x):
    return Decimal(str(x).replace(",",""))

def money(x):
    return float(Decimal(str(x)).quantize(Decimal("0.01"),rounding=ROUND_HALF_UP))

def _includes_place(text,place):
    name=norm(place.split(",")[0])
    return bool(name and re.search(r"(?<!\w)"+re.escape(name)+r"(?!\w)",norm(text)))

def _route_matches(text,req):
    """Require an actual place-to-place connection, not unrelated mentions."""
    origin=re.escape(norm(req.origin.split(",")[0]))
    destination=re.escape(norm(req.destination.split(",")[0]))
    sep=r"\s*(?:to|[-–—→])\s*"
    q=norm(text)
    return bool(origin and destination and re.search(r"(?<!\w)(?:"+origin+sep+destination+"|"+destination+sep+origin+r")(?!\w)",q))

def price_range(quote,currency,context):
    """Extract one explicit price or one explicit range, never an arbitrary number."""
    c=CURRENCY.get(currency)
    if not c: return None
    # "Rs" is shared by multiple currencies; require Pakistani/Indian evidence.
    if currency=="PKR" and ("pakistan" in norm(context) or re.search(r"\.pk(?:/|\b)",context,re.I)):
        c+=r"|Rs\.?|₨"
    if currency=="INR" and ("india" in norm(context) or re.search(r"\.in(?:/|\b)",context,re.I)):
        c+=r"|Rs\.?"
    c=rf"(?<!\w)(?:{c})(?![A-Za-z])"
    patterns=[
        rf"{c}\s*(?P<x>{NUM}){RANGE}(?:{c}\s*)?(?P<y>{NUM})(?!\d|[,.]\d)",
        rf"(?<![\d,.])(?P<x>{NUM}){RANGE}(?P<y>{NUM})\s*{c}",
        rf"{c}\s*(?P<x>{NUM})(?!\d|[,.]\d)",
        rf"(?<![\d,.])(?P<x>{NUM})\s*{c}",
    ]
    for idx,pat in enumerate(patterns):
        matches=list(re.finditer(pat,quote,re.I))
        if len(matches)!=1: continue
        m=matches[0]
        # Reject multiple price statements. A range must be adjacent to its currency.
        rest=quote[:m.start()]+" "+quote[m.end():]
        if re.search(rf"{c}\s*{NUM}|{NUM}\s*{c}",rest,re.I): return None
        if idx>=2 and (re.search(RANGE+NUM,rest,re.I) or re.search(NUM+RANGE+r"$",rest,re.I)):
            return None
        lo=dec(m.group("x")); hi=dec(m.groupdict().get("y") or m.group("x"))
        if 0<=lo<=hi<=Decimal("1e10"): return lo,hi
    return None

def check_unit(quote,unit,req):
    """Verify explicit charging unit; return conversion factor + assumption."""
    q=norm(quote)
    person=bool(re.search(r"(per\s+(?:person|passenger|adult|seat|traveler|traveller)|/\s*(?:person|passenger|seat|adult|traveler|traveller)|each\s+(?:person|passenger)|per\s+ticket)",q))
    group=bool(re.search(r"per\s+group|group\s+(?:of|fare|price)|/group",q))
    vehicle=bool(re.search(r"per\s+(?:car|vehicle|taxi|jeep)|/\s*(?:car|vehicle|jeep|taxi)|(?:car|vehicle|taxi|jeep)\s+(?:rental|hire|fare)",q))
    day=bool(re.search(r"per\s+day|/\s*day|daily|a day|each day",q))
    night=bool(re.search(r"per\s+night|/\s*night|nightly|a night|each night",q))
    one=bool(re.search(r"one[- ]way|single\s+(?:ticket|fare)|each\s+way",q))
    roundtrip=bool(re.search(r"round[- ]trip|return\s+(?:ticket|fare|journey)|two[- ]way",q))
    if unit=="room_night" and night and re.search(r"\b(?:room|rooms|hotel|accommodation)\b",q) and not person:
        return Decimal(1),"per room/night"
    if unit=="food_person_day" and person and day and re.search(r"\b(food|meals?|dining)\b",q):
        return Decimal(1),"per traveler/day"
    if unit=="food_person_meal" and ((person and re.search(r"per\s+meal|/meal",q)) or re.search(r"\bmeal\s+for\s+one\b",q)):
        return Decimal(3),"quoted per-person meal × 3 meals/day (planning assumption)"
    # Group-size-specific fares must not be reused for a different group.
    group_count=re.search(r"group\s+of\s+(\d+)",q)
    if group_count and int(group_count.group(1))!=req.travelers: return None
    # A vehicle hire quote may exclude driver/fuel. Do not treat it as an
    # all-in transportation cost unless inclusions are explicit.
    all_in=bool(re.search(r"(?:including|includes|inclusive of|with)\s+(?:all\s+)?fuel",q))
    transport=bool(re.search(r"\b(transport|taxi|bus|fare|jeep|vehicle|car|ticket|shuttle)\b",q))
    if unit=="local_group_day" and group and day and transport:
        return Decimal(1),"shared group/day"
    if unit=="local_person_day" and person and day and transport:
        return Decimal(req.travelers),f"per-person daily fare × {req.travelers} travelers"
    if unit=="local_vehicle_day" and vehicle and day and all_in:
        return Decimal(ceil(req.travelers/4)),f"vehicle/day × {ceil(req.travelers/4)} vehicle(s); max 4 travelers/vehicle assumed"
    if unit.startswith("intercity_") and transport and (roundtrip or one):
        if unit.endswith("oneway") and not one: return None
        if unit.endswith("roundtrip") and not roundtrip: return None
        mult=Decimal(2 if unit.endswith("oneway") else 1)
        suffix=" × 2 assuming same return fare" if mult==2 else ""
        if "_person_" in unit and person: return mult,"per-person fare"+suffix
        if "_group_" in unit and group:
            return mult/Decimal(req.travelers),"shared group fare divided by travelers"+suffix
        if "_vehicle_" in unit and vehicle and all_in:
            return mult*Decimal(ceil(req.travelers/4))/Decimal(req.travelers),"shared vehicle(s), assumed max 4 travelers/vehicle, divided by travelers"+suffix
    if unit=="activity_person" and re.search(r"\b(?:entry|entrance|admission|ticket|fee)\b",q) and (person or re.search(r"per\s+(?:entry|ticket)|/ticket|adult\s+ticket",q)):
        return Decimal(1),"entry per traveler (full fare)"
    if unit=="activity_free" and re.search(r"\b(?:free entry|free admission|no entrance fee|no entry fee)\b",q) and not re.search(r"\b(?:not free|children|residents|except|only)\b",q):
        return Decimal(0),"explicit free admission"
    return None

def verify_estimate(est,field,req,sources,place=None):
    """Normalize a literal source quote to the planner's required unit.

    Must run on every LLM-produced estimate before scheduling or allocation.
    The model's numeric value, claimed min/max and note are never authoritative.
    """
    if est is None or est.currency.upper()!=req.currency or est.basis not in UNITS.get(field,()) or not est.quote.strip():
        return None
    quote=est.quote.strip()
    for sid in est.source_ids:
        src=sources.get(sid)
        if not src or norm(quote) not in norm(src.snippet): continue
        context=src.title+" "+src.snippet+" "+src.url
        # Reject unrelated locations. For attraction fees also require the
        # actual attraction name to occur in the supplied source context.
        if not _includes_place(src.title+" "+quote,req.destination): continue
        if field=="intercity_per_person_roundtrip":
            # Title-only route context is accepted only when the quote has
            # no competing place-to-place claim, and neither endpoint is
            # separately named in a misleading sentence.
            title_route=_route_matches(src.title,req)
            quote_route=_route_matches(quote,req)
            if not quote_route and not (title_route and not re.search(r"\bto\b|[-–—→]",norm(quote)) and not _includes_place(quote,req.origin) and not _includes_place(quote,req.destination)):
                continue
        if field=="activity" and place and not _includes_place(src.title+" "+quote,place): continue
        if field=="intercity_per_person_roundtrip":
            q=norm(quote)
            mode=req.transport.casefold()
            if mode=="flight" and not re.search(r"\b(?:flight|airfare|airline)\b",q): continue
            if "road" in mode and re.search(r"\b(?:flight|airfare|airline)\b",q): continue
            if mode=="private car" and "_vehicle_" not in est.basis and "_group_" not in est.basis: continue
        unit=check_unit(quote,est.basis,req)
        if unit is None: continue
        factor,label=unit
        vals=(Decimal(0),Decimal(0)) if est.basis=="activity_free" else price_range(quote,req.currency,context)
        if vals is None: continue
        if re.search(r"\b(?:starting (?:at|from)|starts (?:at|from)|as low as|up to|minimum(?: price| fare)?|from as little as)\b",norm(quote)): continue
        lo,hi=vals
        avg=(lo+hi)/2
        low,high=lo*factor,hi*factor
        if high>Decimal("1e10"): continue
        note=f"Quoted {req.currency} {lo:,.2f}"+(f"–{hi:,.2f}; midpoint used" if lo!=hi else "")+f"; {label}."
        return Estimate(amount=float(avg*factor),currency=req.currency,source_ids=[sid],note=note,
                        quote=quote,basis=est.basis,min_amount=float(low),max_amount=float(high))
    return None

def literal_price_candidates(source):
    """Short verbatim clauses from the real snippet, not generated text."""
    # Split prose, bullets, and table-like text conservatively. Keep the
    # original case/characters so each result remains a literal quote.
    for part in re.split(r"\n+|[;•]|(?<=[.!?])\s+(?=[A-Z])|\s+\|\s+",source.snippet):
        part=part.strip()
        if 5<=len(part)<=500:
            yield part
    # No whole-paragraph fallback: unrelated place and price sentences
    # must not be combined into apparently relevant evidence.

def extract_price(field,req,sources,place=None):
    """Recover explicit unit prices even if the AI is unavailable.

    Each candidate is checked by the same deterministic verifier. Never
    interpret numbers with absent currency, location, or charging unit.
    """
    for src in sources.values():
        for quote in dict.fromkeys(literal_price_candidates(src)):
            context=src.title+" "+quote
            if not _includes_place(context,req.destination):
                continue
            if field=="activity" and place and not _includes_place(context,place):
                continue
            if field=="room_per_night" and req.accommodation=="Budget" and re.search(r"\b(?:luxury|premium|5.star)\b",norm(quote)):
                continue
            for basis in UNITS.get(field,()):
                candidate=Estimate(amount=0,currency=req.currency,source_ids=[src.id],quote=quote,basis=basis)
                valid=verify_estimate(candidate,field,req,{src.id:src},place)
                if valid is not None:
                    return valid
    return None

def has_known_prices(plan):
    """No evidence is not a zero-priced holiday."""
    return any(line.source_ids and line.amount is not None for line in plan.budget_lines)

# Spending limits, not regional cost estimates. Used ONLY when evidence is incomplete.
GROUPS={"Travel":("Local transport","Round-trip transport"),"Food":("Food",),
        "Stay":("Accommodation",),"Recreation":("Activities",)}
WEIGHTS={"Travel":40,"Food":20,"Stay":30,"Recreation":10}

def cents(amount):
    return int((Decimal(str(amount))*100).quantize(Decimal(1),rounding=ROUND_HALF_UP))

def share(total,weights):
    """Largest-remainder integer allocation; outputs sum exactly to total."""
    if total<=0 or not weights or sum(weights.values())<=0: return {k:0 for k in weights}
    denom=sum(weights.values())
    out={k:total*v//denom for k,v in weights.items()}
    order=sorted(weights,key=lambda k:((total*weights[k])%denom,-list(weights).index(k)),reverse=True)
    for key in order[:total-sum(out.values())]: out[key]+=1
    return out

def allocate_budget(req:TravelRequest,lines:list[BudgetLine],weights=None,reserve_pct=10):
    """Allocate total group budget without representing caps as researched prices."""
    weights=weights or WEIGHTS
    by={l.category:l for l in lines}
    target=cents(req.budget)
    known={};complete={};refs={};bounds={};active={}
    for cat,parts in GROUPS.items():
        present=[by[k] for k in parts if k in by]
        vals=[l.amount for l in present if l.amount is not None]
        known[cat]=sum(cents(v) for v in vals)
        complete[cat]=len(present)==len(parts) and all(l.complete and l.amount is not None for l in present)
        refs[cat]=list(dict.fromkeys(i for l in present for i in l.source_ids))
        low=sum(cents(l.low if l.low is not None else l.amount) for l in present if l.amount is not None)
        high=sum(cents(l.high if l.high is not None else l.amount) for l in present if l.amount is not None)
        bounds[cat]=(low,high,bool(vals))
        active[cat]=not (complete[cat] and known[cat]==0)
    total_known=sum(known.values())
    reserve=0
    caps=dict(known)
    notes=["Group totals, not per-person amounts. Spending caps are not confirmed prices.",
           "When evidence is incomplete, remaining funds are split among incomplete categories by default planning weights: travel 40, food 20, stay 30, recreation 10 (relative weights, not researched market prices)."]
    if total_known>target:
        essentials={k:known[k] for k in ("Travel","Food","Stay")}
        if sum(essentials.values())>=target:
            caps=share(target,essentials); caps["Recreation"]=0
        else:
            caps=dict(essentials);caps["Recreation"]=target-sum(essentials.values())
        status="Known costs exceed budget"
        notes.append("Known estimates exceed the budget. Essentials are prioritized; reduced allocations are spending targets, not achievable quotes. Increase budget or change trip assumptions.")
    else:
        reserve=min(target*reserve_pct//100,target-total_known)
        remaining=target-total_known-reserve
        incomplete={k:max(0,int(weights.get(k,0))) for k in GROUPS if active[k] and not complete[k]}
        if incomplete and sum(incomplete.values())>0:
            for k,v in share(remaining,incomplete).items(): caps[k]+=v
            status="Provisional allocation — verify missing prices"
        else:
            reserve+=remaining
            status="Allocated from available estimates" if all(complete.values()) else "Provisional allocation — verify missing prices"
        if reserve<target*reserve_pct//100:
            notes.append("Known costs leave less than the target emergency reserve.")
    result=[]
    for k in GROUPS:
        lo,hi,has=bounds[k]
        has_known=has and (known[k]>0 or complete[k])
        basis=("Source-supported estimate" if complete[k] and known[k] else "No paid expense planned" if complete[k] else
               "Known costs + provisional cap" if known[k] else "Provisional spending cap; price unknown")
        if caps[k]<known[k]: basis+="; underfunded"
        result.append(BudgetAllocationLine(category=k,cap=caps[k]/100,known_estimate=known[k]/100 if has_known else None,
                    estimate_low=lo/100 if has_known else None,estimate_high=hi/100 if has_known else None,
                    complete=complete[k],basis=basis,source_ids=refs[k]))
    result.append(BudgetAllocationLine(category="Emergency / buffer",cap=reserve/100,basis="Target reserve and any unallocated balance",complete=True))
    assert sum(cents(x.cap) for x in result)==target
    return BudgetAllocation(total_budget=target/100,lines=result,known_estimate=total_known/100,
            known_shortfall=max(0,total_known-target)/100,status=status,notes=notes)
