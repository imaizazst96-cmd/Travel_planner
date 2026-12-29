"""Configuration: environment variables locally or Streamlit secrets in cloud."""
import os
from dataclasses import dataclass, field
from dotenv import load_dotenv

@dataclass(frozen=True)
class Settings:
    groq_key: str = field(repr=False)
    tavily_key: str = field(repr=False)
    model: str = "groq/openai/gpt-oss-20b"
    max_search_calls: int = 3
    timeout: int = 20
    budget_search_calls: int = 3

    @classmethod
    def load(cls, secrets=None):
        load_dotenv()
        def get(key, default=""):
            return str(os.getenv(key) or (secrets or {}).get(key, default)).strip()
        return cls(get("GROQ_API_KEY"), get("TAVILY_API_KEY"),
                   get("GROQ_MODEL", "groq/openai/gpt-oss-20b"),
                   min(6, max(1, int(get("MAX_SEARCH_CALLS", "3")))),
                   min(60, max(5, int(get("REQUEST_TIMEOUT", "20")))),
                   min(3, max(0, int(get("BUDGET_SEARCH_CALLS", "3")))))

    def missing(self):
        return [k for k, v in [("GROQ_API_KEY", self.groq_key), ("TAVILY_API_KEY", self.tavily_key)] if not v]
