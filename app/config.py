from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")
    llm_base_url: str = ""
    llm_api_key: str = ""
    llm_model: str = ""
    llm_timeout_seconds: int = 60
    browser_headless: bool = True
    navigation_timeout_ms: int = 30000
    settle_time_ms: int = 1500
    max_html_chars: int = 40000
    allow_private_networks: bool = False
    rabbitmq_host: str = "localhost"
    rabbitmq_port: int = Field(default=5672, ge=1, le=65535)
    rabbitmq_user: str = ""
    rabbitmq_password: SecretStr = SecretStr("")
    rabbitmq_vhost: str = "/"
    rabbitmq_queue: str = Field(default="website_analysis", min_length=1)
    rabbitmq_prefetch_count: int = Field(default=1, ge=1, le=65535)
    rabbitmq_retry_limit: int = Field(default=3, ge=0, le=2147483647)
    rabbitmq_heartbeat: int = Field(default=60, ge=1, le=65535)

settings = Settings()
