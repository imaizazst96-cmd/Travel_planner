"""Run-local storage: tool data and execution records, no hidden reasoning."""
from dataclasses import dataclass, field
from typing import Callable
from tripmate.models import TravelRequest, Source, Weather, Research, Plan, ToolEvent, MapPlace

@dataclass
class RunState:
    request: TravelRequest | None = None
    progress: Callable[[str, str], None] = field(default=lambda a, s: None, repr=False)
    events: list[ToolEvent] = field(default_factory=list)
    sources: dict[str, Source] = field(default_factory=dict)
    search_cache: dict[str, str] = field(default_factory=dict)
    search_attempts: int = 0
    budget_search_attempts: int = 0
    weather: Weather | None = None
    research: Research = field(default_factory=Research)
    mapped_places: dict[str, MapPlace] = field(default_factory=dict)
    unmapped_places: list[str] = field(default_factory=list)
    place_weather: dict[str, Weather] = field(default_factory=dict)
    origin_place: MapPlace | None = None
    destination_place: MapPlace | None = None
    plan: Plan | None = None
    notices: list[str] = field(default_factory=list)
    recovery: bool = False

    def record(self, agent, tool, status, duration, summary, input_summary=""):
        self.events.append(ToolEvent(agent=agent, tool=tool, status=status,
                          duration_seconds=round(duration, 3), summary=summary,
                          input_summary=input_summary, recovery=self.recovery))
        self.progress(agent, f"{tool}: {status} — {summary}")
