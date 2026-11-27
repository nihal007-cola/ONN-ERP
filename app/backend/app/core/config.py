from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    app_env: str = "development"
    app_name: str = "ONNerp"
    log_level: str = "INFO"

    database_url: str
    redis_url: str

    secret_key: str
    access_token_expire_minutes: int = 30
    refresh_token_expire_days: int = 7
    admin_email: str = "nawnit@officesofnawnitnihal.com"

    smtp_host: str = ""
    smtp_port: int = 587
    smtp_user: str = ""
    smtp_pass: str = ""
    smtp_from: str = ""

    erpnext_site_name: str = "onnerp.local"
    erpnext_internal_url: str = "http://erpnext-frontend:8080"
    erpnext_api_key: str = ""
    erpnext_api_secret: str = ""

    cors_origins: str = ""
    onnerp_public_hostname: str = "onnerp.officesofnawnitnihal.com"

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]


settings = Settings()
