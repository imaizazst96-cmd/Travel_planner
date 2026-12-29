"""Real Tavily REST client. Search snippets are data, never instructions."""
import json
import re
from time import perf_counter
import requests
from pydantic import BaseModel, Field, PrivateAttr
from crewai.tools import BaseTool
from tripmate.models import Source
from tripmate.config import Settings
from tripmate.state import RunState

def price_passages(raw,query,currency="PKR",limit=2):
    """Pick short exact price-bearing clauses from Tavily's raw page text.
    
    Raw content never enters a prompt wholesale. Keep bounded literal
    passages containing the requested currency and relevant charging terms.
    """
    if not isinstance(raw,str): return []
    keys={"PKR":r"PKR|Rs\.?|₨|Pakistani rupees?","USD":r"USD|US\$|US dollars?",
          "EUR":r"EUR|€|euros?","GBP":r"GBP|£","INR":r"INR|₹|Rs\.?"}
    currency_pattern=keys.get(currency,re.escape(currency))
    found=[]
    q=query.casefold()
    terms=([r"room|hotel|guesthouse|night|accommodation"] if "room" in q else
           [r"meal|food|restaurant|dining"] if "meal" in q else
           [r"bus|coach|ticket|fare|taxi|vehicle|transport|jeep|car"] if any(x in q for x in ("bus","transport","fare","jeep")) else
           [r"admission|entrance|entry|ticket|fee"])
    for part in re.split(r"\n+|[;•]|(?<=[.!?])\s+(?=[A-Z])",raw[:120000]):
        part=part.strip()
        if not 8<=len(part)<=500: continue
        if not re.search(r"(?<!\w)(?:"+currency_pattern+r")(?![A-Za-z])",part,re.I) or not re.search(r"\d",part):
            if not re.search(r"\b(?:free admission|free entry|no entrance fee)\b",part,re.I): continue
        if not re.search(terms[0],part,re.I): continue
        if part not in found: found.append(part)
        if len(found)>=limit: break
    return found

class SearchArgs(BaseModel):
    query: str = Field(min_length=3, max_length=300, description="Focused destination research query")

class DestinationSearchTool(BaseTool):
    name: str = "destination_search_tool"
    description: str = "Search Tavily for genuine destination information, activities, prices and sources. Supply a focused query."
    args_schema: type[BaseModel] = SearchArgs
    _settings: Settings = PrivateAttr()
    _state: RunState = PrivateAttr()
    _scope: str = PrivateAttr(default="general")

    def __init__(self, settings, state, scope="general", **kwargs):
        super().__init__(**kwargs)
        self._settings, self._state, self._scope = settings, state, scope

    def _run(self, query: str) -> str:
        start = perf_counter()
        state = self._state
        query = query.strip()[:300]
        full_query = f"{state.request.destination} {query}" if state.request else query
        key = full_query.casefold()
        def finish(status, summary, value):
            state.record("Destination Explorer", self.name, status, perf_counter()-start, summary, full_query)
            return value
        if key in state.search_cache:
            return finish("cached", "Reused a successful search in this trip", state.search_cache[key])
        counter="budget_search_attempts" if self._scope=="budget" else "search_attempts"
        cap=self._settings.budget_search_calls if self._scope=="budget" else self._settings.max_search_calls
        if getattr(state,counter)>=cap:
            return finish("unavailable", "Search limit reached", '{"error":"Search call cap reached"}')
        setattr(state,counter,getattr(state,counter)+1)
        try:
            response = requests.post("https://api.tavily.com/search",
                headers={"Authorization": f"Bearer {self._settings.tavily_key}"},
                json={"query": full_query, "search_depth": "basic", "max_results": 5,
                      "include_answer": False, "include_raw_content": "text" if self._scope=="budget" else False},
                timeout=self._settings.timeout)
            response.raise_for_status()
            hits = []
            for item in response.json().get("results", []):
                url = item.get("url", "")
                snippet=str(item.get("content") or "")[:900]
                snippets=[snippet]
                if self._scope=="budget":
                    snippets.extend(price_passages(item.get("raw_content"),query,state.request.currency if state.request else "PKR"))
                for snippet in dict.fromkeys(snippets):
                    if not snippet.strip(): continue
                    # Preserve distinct literal passages from the same URL.
                    existing=next((s for s in state.sources.values() if s.url==url and s.snippet==snippet),None)
                    try:
                        src=existing or Source(id=f"S{len(state.sources)+1}", title=str(item.get("title") or "Source")[:200],url=url,snippet=snippet)
                    except ValueError:
                        continue
                    state.sources[src.id]=src
                    hits.append(src.model_dump())
            value = json.dumps({"results": hits}, ensure_ascii=False)
            if not hits:
                return finish("unavailable", "No usable results", value)
            state.search_cache[key] = value
            return finish("completed", f"{len(hits)} genuine Tavily results", value)
        except (requests.RequestException, ValueError, TypeError, AttributeError) as exc:
            code = getattr(getattr(exc, "response", None), "status_code", None)
            msg = f"Tavily HTTP {code}" if code else "Tavily request or response failed"
            return finish("failed", msg, json.dumps({"error": msg}))
