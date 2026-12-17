from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    gemini_api_key: str = ""
    groq_api_key: str = ""

    gemini_model: str = "gemini-4-hydrogen"
    gemini_embedding_model: str = "gemini-embedding-001"
    ollama_base_url: str = "http://localhost:11434"
    ollama_model: str = "phi3:latest"
    groq_model: str = "llama-3.1-8b-instant"

    allowed_origins: str = "http://localhost:4028,http://127.0.0.1:4028"
    api_auth_key: str = ""
    rate_limit_requests: int = 60
    rate_limit_window_seconds: int = 60

    # Optional Twilio Voice settings for real outbound PSTN emergency calls
    twilio_account_sid: str = ""
    twilio_auth_token: str = ""
    twilio_api_key_sid: str = ""
    twilio_api_key_secret: str = ""
    twilio_from_number: str = ""
    calling_public_base_url: str = ""

    # Optional Bland AI settings (single API key, no separate phone purchase required)
    bland_api_key: str = ""

    # Optional Telegram Bot API settings for instant emergency dispatch alerts
    telegram_bot_token: str = ""
    telegram_default_chat_id: str = ""

    database_path: str = "skillmatch.db"
    embedding_dim: int = 768
    request_timeout_seconds: float = 25.0
    max_retries: int = 3
    base_retry_delay_seconds: float = 2.0

    model_config = {"env_file": ".env", "extra": "ignore"}

    def parsed_allowed_origins(self) -> list[str]:
        origins = [o.strip() for o in self.allowed_origins.split(",") if o.strip()]
        return origins or ["http://localhost:4028"]

    def twilio_configured(self) -> bool:
        has_auth = bool(
            (self.twilio_api_key_sid.strip() and self.twilio_api_key_secret.strip())
            or self.twilio_auth_token.strip()
        )
        return bool(
            self.twilio_account_sid.strip()
            and has_auth
            and self.twilio_from_number.strip()
        )

    def bland_configured(self) -> bool:
        return bool(self.bland_api_key.strip())

    def telegram_configured(self) -> bool:
        return bool(self.telegram_bot_token.strip())


settings = Settings()
