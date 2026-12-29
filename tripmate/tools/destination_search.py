"""Real Tavily REST client. Search snippets are data, never instructions."""
import json
from time import perf_counter
import requests
from pydantic import BaseModel, Field, PrivateAttr
from crewai.tools import BaseTool
from tripmate.models import Source
from tripmate.config import Settings
from tripmate.state import RunState

class SearchArgs(BaseModel):
    query: str = Field(min_length=3, max_length=300, description="Focused destination research query")

class DestinationSearchTool(BaseTool):
    name: str = "destination_search_tool"
    description: str = "Search Tavily for genuine destination information, activities, prices and sources. Supply a focused query."
    args_schema: type[BaseModel] = SearchArgs
    _settings: Settings = PrivateAttr()
    _state: RunState = PrivateAttr()

    def __init__(self, settings, state, **kwargs):
        super().__init__(**kwargs)
        self._settings, self._state = settings, state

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
        if state.search_attempts >= self._settings.max_search_calls:
            return finish("unavailable", "Search limit reached", '{"error":"Search call cap reached"}')
        state.search_attempts += 1
        try:
            response = requests.post("https://api.tavily.com/search",
                headers={"Authorization": f"Bearer {self._settings.tavily_key}"},
                json={"query": full_query, "search_depth": "basic", "max_results": 5,
                      "include_answer": False, "include_raw_content": False},
                timeout=self._settings.timeout)
            response.raise_for_status()
            hits = []
            for item in response.json().get("results", []):
                url = item.get("url", "")
                existing = next((s for s in state.sources.values() if s.url == url), None)
                try:
                    src = existing or Source(id=f"S{len(state.sources)+1}", title=str(item.get("title") or "Source")[:200],
                                            url=url, snippet=str(item.get("content") or "")[:900])
                except ValueError:
                    continue
                state.sources[src.id] = src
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
