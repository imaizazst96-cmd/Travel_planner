"""Regression tests for Groq tool_use_failed and natural-language intake."""
from datetime import date
from unittest.mock import patch, Mock
import json
import pytest
import requests

from tripmate import workflow
from tripmate.models import Intake, TravelRequest

GILGIT_PROMPT = ("i want to to go on my holidays to gilgit from jan 5,2027 to jan 10,2027."
                 "we are three friends and a buget of 60000.we want to go by road from swat."
                 "plan me the trip such that we can explore maximum of Gilgit")

# Model response fixture: this is NOT a hardcoded production answer.
GILGIT_REQUEST = {
    "origin": "Swat, Pakistan", "destination": "Gilgit, Pakistan",
    "start_date": "2027-01-05", "days": 6, "travelers": 3,
    "budget": 60000, "currency": "PKR", "pace": "Packed",
    "transport": "Road (flexible)", "include_intercity": True,
}
RESPONSE = {"request": GILGIT_REQUEST, "missing": [], "question": "",
            "assumptions": ["PKR inferred for travel within Pakistan."]}
CLARIFICATION = {"request": None, "missing": ["currency"], "question": "What currency should I use?"}


@pytest.fixture(autouse=True)
def freeze_trip_date(monkeypatch):
    # Keep the original Jan 2027 regression fixture repeatable after those dates.
    class TestDate(date):
        @classmethod
        def today(cls):
            return cls(2026, 12, 29)
    import tripmate.models as models
    monkeypatch.setattr(models, "date", TestDate)
    monkeypatch.setattr(workflow, "date", TestDate)


def test_actual_crewai_task_sends_no_forced_formatter(settings):
    """Real local CrewAI kickoff, mock only the provider completion."""
    import litellm
    captured = []
    def completion(**kwargs):
        captured.append(kwargs)
        assert kwargs.get("tool_choice") != "required"
        assert not kwargs.get("tools"), "Coordinator must not receive formatting tools"
        return litellm.ModelResponse(
            choices=[{"message": {"role":"assistant","content":"Final Answer: "+json.dumps(RESPONSE)},
                      "finish_reason":"stop","index":0}],
            model="openai/gpt-oss-20b",
            usage={"prompt_tokens":200,"completion_tokens":60,"total_tokens":260})
    with patch.object(litellm,"completion",side_effect=completion), patch.object(workflow,"groq_json") as fallback:
        result = workflow.understand(settings, GILGIT_PROMPT)
        fallback.assert_not_called()
    assert captured and result.execution=="crewai"
    sent=json.dumps(captured[0]["messages"])
    assert "gilgit from jan 5,2027" in sent.lower()
    assert "infer PKR" in sent
    assert result.request.start_date==date(2027,1,5)
    assert result.request.end_date==date(2027,1,10)
    assert result.request.days==6 and result.request.travelers==3
    assert result.request.budget==60000 and result.request.currency=="PKR"
    assert result.request.pace=="Packed"


def test_tool_use_failed_json_recovery(settings):
    error=RuntimeError('GroqException - Tool choice is required, but model did not call a tool (tool_use_failed)')
    resp=Mock()
    resp.json.return_value={"choices":[{"message":{"content":json.dumps(RESPONSE)}}]}
    with patch.object(workflow,"run_task",side_effect=error),patch.object(workflow.requests,"post",return_value=resp) as post:
        result=workflow.understand(settings,GILGIT_PROMPT)
    assert post.call_count==1
    assert post.call_args.kwargs["json"]["response_format"]=={"type":"json_object"}
    assert "tools" not in post.call_args.kwargs["json"]
    assert post.call_args.kwargs["json"]["model"]=="openai/gpt-oss-20b"
    assert result.execution=="groq_json" and result.request.days==6


def test_clarification_is_valid_not_an_error(settings):
    with patch.object(workflow,"run_task",return_value=Intake.model_validate(CLARIFICATION)) as task:
        result=workflow.understand(settings,"Plan London from Paris with a budget of 600.")
    assert result.request is None and result.missing==["currency"]
    assert "Optional interests" in task.call_args.args[2]


def test_fenced_json_and_invalid():
    result=workflow.parse_structured("Final Answer: ```json\n"+json.dumps(RESPONSE)+"\n```",Intake)
    assert result.request.days==6
    with pytest.raises(workflow.StructuredOutputError):
        workflow.parse_structured("{}",Intake)


def test_rate_limit_not_retried(settings):
    with patch.object(workflow,"run_task",side_effect=RuntimeError("RateLimitError: 429")),patch.object(workflow,"groq_json") as fallback:
        with pytest.raises(workflow.CoordinatorError,match="429"):
            workflow.understand(settings,GILGIT_PROMPT)
    fallback.assert_not_called()


def test_explicit_currency_hint(settings):
    with patch.object(workflow,"run_task",return_value=Intake.model_validate(RESPONSE)) as task:
        workflow.understand(settings,GILGIT_PROMPT,"PKR")
    assert "CURRENCY HINT: PKR" in task.call_args.args[2]
