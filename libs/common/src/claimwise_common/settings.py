from pydantic_settings import BaseSettings, SettingsConfigDict


class ServiceSettings(BaseSettings):
    """Base for every service's settings; services subclass it and add their own fields."""

    model_config = SettingsConfigDict(extra="ignore")

    service_name: str
    log_level: str = "INFO"
    internal_timeout_s: float = 5.0
