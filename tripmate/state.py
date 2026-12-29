"""Run-local storage: tool data and execution records, no hidden reasoning."""
from dataclasses import dataclass, field
from typing import Callable
from tripmate.models import TravelRequest, Source, Weather, Research, Plan, ToolEvent

@dataclass
class RunState:
    request: TravelRequest
    progress: Callable[[str, str], None] = field(default=lambda a, s: None, repr=False)
    events: list[ToolEvent] = field(default_factory=list)
    sources: dict[str, Source] = field(default_factory=dict)
    search_cache: dict[str, str] = field(default_factory=dict)
    search_attempts: int = 0
    weather: Weather | None = None
    research: Research = field(default_factory=Research)
    plan: Plan | None = None
    notices: list[str] = field(default_factory=list)
    recovery: bool = False

    def record(self, agent, tool, status, duration, summary, input_summary=""):
        self.events.append(ToolEvent(agent=agent, tool=tool, status=status,
                          duration_seconds=round(duration, 3), summary=summary,
                          input_summary=input_summary, recovery=self.recovery))
        self.progress(agent, f"{tool}: {status} — {summary}")
