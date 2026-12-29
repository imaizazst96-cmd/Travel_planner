"""Small, user-triggered OSM place lookup; no LLM coordinates.

Public Nominatim is for low-volume demos. Respect its one request/second
application-wide limit, cache successful/empty results, and use an identifiable
User-Agent. Production deployments should configure their own geocoder.
"""
import os
import re
import threading
from time import monotonic, sleep, perf_counter
from urllib.parse import urlparse
from math import radians, sin, cos, asin, sqrt
import requests
from tripmate.models import MapPlace

_lock=threading.Lock()
_cache={}
_last_call=0.0
_TTL=86400
_LIMIT=1024

def normalize(s):
    return " ".join(re.findall(r"[^\W_]+",str(s).casefold(),flags=re.UNICODE))

def _words(s):
    # Match whole words, not substrings (e.g. "Gil" in "Gilgit").
    return set(normalize(s).split())

def distance_km(a,b):
    dlat=radians(b.latitude-a.latitude)
    dlon=radians(b.longitude-a.longitude)
    v=sin(dlat/2)**2+cos(radians(a.latitude))*cos(radians(b.latitude))*sin(dlon/2)**2
    return 6371*2*asin(sqrt(min(1,max(0,v))))

def _get(q,timeout):
    global _last_call
    url=os.getenv("NOMINATIM_URL","https://nominatim.openstreetmap.org/search").strip()
    key=(url,normalize(q))
    with _lock:
        now=monotonic()
        hit=_cache.get(key)
        if hit and now-hit[0]<_TTL: return hit[1]
        wait=1.1-(now-_last_call)
        if wait>0: sleep(wait)
        try:
            res=requests.get(url,params={"q":q,"format":"jsonv2","limit":5,"addressdetails":1,"namedetails":1},
                             headers={"User-Agent":os.getenv("NOMINATIM_USER_AGENT","TripMateAI-StudentTravelPlanner/3.0"),
                                      "Accept-Language":"en"},timeout=timeout)
            res.raise_for_status()
            data=res.json()
            if not isinstance(data,list): raise ValueError("Invalid geocode data")
            if len(_cache)>=_LIMIT: _cache.pop(next(iter(_cache)))
            _cache[key]=(monotonic(),data)
            return data
        finally:
            _last_call=monotonic()

def _name_matches(name, item):
    expected=normalize(name)
    details=item.get("namedetails") or {}
    names=[item.get("name",""),str(item.get("display_name","")).split(",")[0],
           details.get("name",""),details.get("name:en",""),details.get("alt_name","")]
    return any(expected==normalize(n) for n in names if n)

def geocode_place(name,area,destination,timeout=15):
    """Return only an unambiguous exact-name match with destination context."""
    parts=[p.strip() for p in (name,area,destination) if p and p.strip()]
    query=", ".join(dict.fromkeys(parts))
    items=_get(query,timeout)
    if not items and area and destination:
        fallback=", ".join(dict.fromkeys([name,destination]))
        if fallback!=query: items=_get(fallback,timeout)
    context=_words(area+" "+destination)-_words(name)
    # Some country names occur everywhere; require town/region if supplied.
    country_words={"pakistan","india","turkey","türkiye","united","kingdom","states","china","canada","france"}
    specific=context-country_words
    candidates=[]
    for item in items:
        if not _name_matches(name,item): continue
        address=str(item.get("display_name",""))
        addr_words=_words(address)
        if specific and not specific.intersection(addr_words): continue
        if context and not context.intersection(addr_words): continue
        try:
            typ=item.get("osm_type")
            oid=str(item.get("osm_id",""))
            osm_url=f"https://www.openstreetmap.org/{typ}/{oid}" if typ in ("node","way","relation") and oid.isdigit() else None
            candidates.append(MapPlace(name=name,latitude=float(item["lat"]),longitude=float(item["lon"]),
                                       address=address,osm_url=osm_url,kind=str(item.get("type",""))))
        except (KeyError,ValueError,TypeError):
            continue
    if not candidates: return None
    if any(distance_km(candidates[0],c)>0.6 for c in candidates[1:]):
        return None
    return candidates[0]

def resolve_places(state,places,destination,timeout=15,limit=12,include_trip_endpoints=False):
    """Resolve only user-triggered places, limited to twelve per operation."""
    start=perf_counter()
    mapped={}
    missing=[]
    for a in places[:limit]:
        if a.name.casefold() in mapped: continue
        try: p=geocode_place(a.name,a.area,destination,timeout)
        except (requests.RequestException,ValueError,TypeError): p=None
        if p: mapped[a.name.casefold()]=p
        else: missing.append(a.name)
    missing.extend(a.name for a in places[limit:] if a.name.casefold() not in mapped)
    state.mapped_places.update(mapped)
    state.unmapped_places=list(dict.fromkeys(missing))
    if include_trip_endpoints and state.request:
        for attr,label in (("origin_place",state.request.origin),("destination_place",state.request.destination)):
            first,_,context=label.partition(",")
            try: loc=geocode_place(first.strip(),"",context.strip(),timeout)
            except (requests.RequestException,ValueError,TypeError): loc=None
            setattr(state,attr,loc)
    state.record("Destination Explorer","OSM place lookup","completed" if mapped else "unavailable",
                 perf_counter()-start,f"{len(mapped)} mapped; {len(missing)} unresolved",destination)
    return mapped
