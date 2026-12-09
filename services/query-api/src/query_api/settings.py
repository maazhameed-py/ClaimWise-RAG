from pathlib import Path
from typing import Self

from claimwise_common import ServiceSettings
from pydantic import SecretStr, model_validator
from pydantic_settings import SettingsConfigDict

_SECRETS_DIR = Path("/run/secrets")


class Settings(ServiceSettings):
    model_config = SettingsConfigDict(secrets_dir=_SECRETS_DIR if _SECRETS_DIR.is_dir() else None)

    service_name: str = "query-api"
    qdrant_url: str = "http://qdrant:6333"
    qdrant_timeout_s: int = 5
    qdrant_collection: str = "policies"
    embedder_url: str = "http://embedder:8001"
    embedder_timeout_s: float = 2.0  # per attempt
    embedder_budget_s: float = 5.0  # all attempts together
    documents_dir: Path = Path("/documents")  # PDFs kept by the ingestion worker
    system_doc_ids: list[str] = [  # the instructor-approved policies; anything else is an upload
        "Motor-Insurance-Policy-Wording",
        "Home-Insurance-Policy-Wording",
        "Domestic-Air-Travel-Policy-Wording",
        "Policy-Wording-ScheduleEx.-Countries",
        "Personal-Accident-Insurance-Policy-Wording",
    ]
    top_k: int = 5
    per_type_k: int = 3
    abstain_score_threshold: float = 0.30
    context_max_chars: int = 12_000  # about 3K tokens

    groq_api_keys: SecretStr  # comma-separated; env var or Docker secret
    llm_base_url: str = "https://api.groq.com/openai/v1"
    llm_model: str = "openai/gpt-oss-120b"
    llm_fallback_model: str = "openai/gpt-oss-20b"
    llm_timeout_s: float = 6.0  # per attempt
    llm_budget_s: float = 10.0  # all attempts on the main model
    llm_fallback_budget_s: float = 5.0  # all attempts on the fallback model
    llm_max_tokens: int = 1000  # includes the model's reasoning tokens
    llm_reasoning_effort: str = "low"
    llm_prices_usd_per_m: dict[str, tuple[float, float]] = {
        "openai/gpt-oss-120b": (0.33, 0.71),  # input, output
        "openai/gpt-oss-20b": (0.17, 0.36),
    }

    @property
    def groq_keys(self) -> list[str]:
        return [k.strip() for k in self.groq_api_keys.get_secret_value().split(",") if k.strip()]

    @model_validator(mode="after")
    def _check_llm(self) -> Self:
        if not self.groq_keys:
            raise ValueError("GROQ_API_KEYS has no key")
        for model in (self.llm_model, self.llm_fallback_model):
            if model not in self.llm_prices_usd_per_m:
                raise ValueError(f"no price for model {model}")
        return self
