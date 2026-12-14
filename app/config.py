from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Environment(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")
    app_env: Literal["development", "production"] = "development"
    service_role: Literal["web", "worker"] = "web"
    google_cloud_project: str = ""
    firestore_database: str = "(default)"
    region: str = "asia-southeast1"
    storage_bucket: str = ""
    tasks_queue: str = "image-generation"
    tasks_service_account: str = ""
    worker_url: str = ""
    iap_audience: str = ""
    allowed_emails: str = ""
    data_dir: str = "data"

    def check_production(self):
        if self.app_env != "production":
            return
        required = ["google_cloud_project", "storage_bucket", "worker_url", "tasks_service_account"]
        if self.service_role == "web":
            required += ["iap_audience", "allowed_emails"]
        missing = [name for name in required if not getattr(self, name)]
        if missing:
            raise RuntimeError("Thiếu cấu hình production: " + ", ".join(missing))


class Settings(BaseModel):
    model_config = ConfigDict(extra="forbid")
    spreadsheet_id: str = "1vPU6I25KfRhEedF9fBTmu6-BoCifVEqgrTcIqJrALSg"
    sheet_name: str = "key blog"
    max_rows: int = Field(default=1200, ge=2, le=5000)
    generation_mode: Literal["api", "chatgpt"] = "api"
    image_model: str = "gpt-image-2.6-flare"
    image_size: str = "1536x864"
    image_quality: Literal["low", "medium", "high"] = "medium"
    planner_model: str = "gpt-4.1-mini"
    max_images: int = Field(default=10, ge=1, le=12)
    auto_scan_enabled: bool = False
    auto_scan_scope: Literal["pilot", "all"] = "pilot"
    auto_scan_batch_size: int = Field(default=4, ge=1, le=5)
    monthly_budget_micros: int = Field(default=0, ge=0, le=10_000_000_000)
    image_reserve_micros: int = Field(default=0, ge=0, le=100_000_000)
    planner_reserve_micros: int = Field(default=0, ge=0, le=100_000_000)
    canva_enabled: bool = False
    google_secret: str = "ai-image-google-oauth"
    google_client_secret: str = "ai-image-google-client"
    openai_secret: str = "ai-image-openai"
    canva_secret: str = "ai-image-canva"

    @field_validator("google_secret", "google_client_secret", "openai_secret", "canva_secret")
    @classmethod
    def valid_secret(cls, value):
        import re
        if not re.fullmatch(r"[a-zA-Z0-9_-]{1,100}", value):
            raise ValueError("Tên secret chỉ chứa chữ, số, dấu - hoặc _")
        return value

    @field_validator("spreadsheet_id")
    @classmethod
    def valid_sheet_id(cls, value):
        import re
        if not re.fullmatch(r"[a-zA-Z0-9_-]{20,100}", value):
            raise ValueError("Nhập Spreadsheet ID, không nhập URL")
        return value


PILOT_ROWS = [176, 181, 278, 283]
