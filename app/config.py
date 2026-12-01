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

settings = Settings()
