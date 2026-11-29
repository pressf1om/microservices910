from pathlib import Path

from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

SERVICE_NAMES = (
    "clients", "staff", "tickets", "dialogs", "max_gateway",
    "equipment", "shipments", "analytics", "exports", "attachments",
)


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")
    service_name: str = "tickets"
    database_url: str = ""
    amqp_url: str = "amqp://study:study@localhost:5672/"
    broker_enabled: bool = True
    internal_api_key: str = "local-study-internal-key-change-before-deploy"
    jwt_secret: str = "local-study-jwt-secret-change-before-deploy"
    jwt_expire_minutes: int = 60
    bootstrap_admin_email: str = "admin@example.test"
    bootstrap_admin_password: str = ""
    data_dir: Path = Path("./data")
    max_mode: str = "mock"
    max_token: str = ""
    max_api_url: str = "https://platform-api2.max.ru"
    max_webhook_secret: str = "local-study-webhook-secret"
    clients_url: str = "http://clients:8000"
    staff_url: str = "http://staff:8000"
    tickets_url: str = "http://tickets:8000"
    dialogs_url: str = "http://dialogs:8000"
    equipment_url: str = "http://equipment:8000"
    attachments_url: str = "http://attachments:8000"
    http_timeout: float = 10
    observability_enabled: bool = False
    otlp_traces_endpoint: str = ""

    @model_validator(mode="after")
    def independent_default_database(self):
        if not self.database_url and self.service_name != "max_gateway":
            self.database_url = f"sqlite+aiosqlite:///./{self.service_name}.dev.db"
        return self

    def url(self, service: str) -> str:
        return getattr(self, f"{service}_url").rstrip("/")
