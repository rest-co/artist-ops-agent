from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    database_url: str = "sqlite:///./data/app.db"
    llm_provider: str = "ollama"
    ollama_base_url: str = "http://127.0.0.1:11434"
    ollama_model: str = "qwen3:4b"
    ollama_embedding_model: str = "qwen3-embedding:0.6b"
    openai_compatible_base_url: str = "http://127.0.0.1:10531/v1"
    openai_compatible_model: str | None = None
    rag_result_limit: int = 5
    wiki_check_interval_hours: int = 24
    wiki_scheduler_enabled: bool = False
    wiki_request_timeout_seconds: int = 20
    wiki_respect_robots: bool = False
    wiki_user_agent: str = (
        "ArtistOpsMonitor/0.1 (personal low-frequency monitoring)"
    )
    news_keyword: str = "A아티스트"
    news_scheduler_enabled: bool = True
    naver_api_client_id: str | None = None
    naver_api_client_secret: str | None = None
    news_ollama_model: str = "qwen3:8b"
    news_embedding_model: str = "qwen3-embedding:0.6b"
    news_rag_result_limit: int = 10
    youtube_api_key: str | None = None
    youtube_channel_url: str | None = None
    youtube_scheduler_enabled: bool = True
    youtube_active_interval_minutes: int = 10
    youtube_historical_interval_hours: int = 1
    youtube_ollama_model: str = "qwen3:4b"
    youtube_analysis_batch_size: int = 1
    youtube_analysis_timeout_seconds: int = 300
    admin_password: str | None = None
    admin_session_ttl_seconds: int = 28800
    smtp_host: str = "smtp.naver.com"
    smtp_port: int = 465
    naver_email: str | None = None
    naver_password: str | None = None
    mail_to: str | None = None
    news_mail_enabled: bool = True

    def mail_recipients(self) -> list[str]:
        """받는 사람 목록. 지정하지 않으면 보내는 계정 자신에게 보낸다."""
        raw = self.mail_to or self.naver_email or ""
        return [item.strip() for item in raw.split(",") if item.strip()]

    def mail_configured(self) -> bool:
        return bool(self.naver_email and self.naver_password and self.mail_recipients())

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    def generation_endpoint(self, ollama_model: str) -> tuple[str, str, str]:
        if self.llm_provider == "ollama":
            return ("ollama", self.ollama_base_url, ollama_model)
        if self.llm_provider == "openai_compatible":
            if not self.openai_compatible_model:
                raise ValueError(
                    "LLM_PROVIDER=openai_compatible에는 OPENAI_COMPATIBLE_MODEL이 필요합니다."
                )
            return (
                "openai_compatible",
                self.openai_compatible_base_url,
                self.openai_compatible_model,
            )
        raise ValueError(
            "LLM_PROVIDER는 ollama 또는 openai_compatible이어야 합니다."
        )


@lru_cache
def get_settings() -> Settings:
    return Settings()
