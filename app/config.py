import re
from typing import Literal
from urllib.parse import urlparse

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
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
    doc_column: str = "Link Doc"
    folder_column: str = "Hình"
    check_column: str = "Check hình"
    content_check_column: str = "Check Content"
    image_count_column: str = "SL Ảnh"
    max_rows: int = Field(default=1200, ge=2, le=5000)
    generation_mode: Literal["api", "chatgpt", "chatgpt_web", "muse_web"] = "api"
    browser_proxy: str = ""
    muse_url: str = ""
    simple_prompt: bool = True
    style_description: str = Field(default="", max_length=2000)
    simple_prompt_text: str = Field(default="bạn làm cho mình bộ hình này theo style mẫu", min_length=3, max_length=2000)
    image_model: str = "gpt-image-2.6-flare"
    image_size: str = "1536x864"
    image_quality: Literal["low", "medium", "high"] = "medium"
    planner_model: str = "gpt-4.1-mini"
    max_images: int = Field(default=10, ge=1, le=12)
    browser_workers: int = Field(default=2, ge=1, le=2)
    auto_scan_enabled: bool = False
    auto_scan_scope: Literal["pilot", "all"] = "pilot"
    auto_scan_batch_size: int = Field(default=4, ge=1, le=5)
    monthly_budget_micros: int = Field(default=0, ge=0, le=10_000_000_000)
    image_reserve_micros: int = Field(default=0, ge=0, le=100_000_000)
    planner_reserve_micros: int = Field(default=0, ge=0, le=100_000_000)
    google_secret: str = "ai-image-google-oauth"
    google_client_secret: str = "ai-image-google-client"
    openai_secret: str = "ai-image-openai"

    @model_validator(mode="before")
    @classmethod
    def drop_legacy_canva(cls, value):
        # Canva was removed; configs saved by older versions may still carry these keys.
        if isinstance(value, dict):
            value = {k: v for k, v in value.items() if k not in {"canva_enabled", "canva_secret"}}
        return value

    @field_validator("sheet_name", "doc_column", "folder_column", "check_column")
    @classmethod
    def required_column(cls, value):
        value = value.strip()
        if not value or len(value) > 200:
            raise ValueError("Chọn tab và các cột Doc, folder, check hoàn tất")
        return value

    @field_validator("content_check_column", "image_count_column")
    @classmethod
    def optional_column(cls, value):
        value = value.strip()
        if len(value) > 200:
            raise ValueError("Tên cột quá dài")
        return value

    @model_validator(mode="after")
    def separate_columns(self):
        columns = [self.doc_column, self.folder_column, self.check_column,
                   self.content_check_column, self.image_count_column]
        columns = [column.casefold() for column in columns if column]
        if len(columns) != len(set(columns)):
            raise ValueError("Mỗi mục phải chọn một cột khác nhau")
        return self

    @field_validator("google_secret", "google_client_secret", "openai_secret")
    @classmethod
    def valid_secret(cls, value):
        import re
        if not re.fullmatch(r"[a-zA-Z0-9_-]{1,100}", value):
            raise ValueError("Tên secret chỉ chứa chữ, số, dấu - hoặc _")
        return value

    @field_validator("browser_proxy")
    @classmethod
    def valid_proxy(cls, value):
        from app.browser_ai import proxy_settings
        value = value.strip()
        proxy_settings(value)
        return value

    @field_validator("muse_url")
    @classmethod
    def valid_muse_url(cls, value):
        value = value.strip()
        if value and (not value.startswith("https://") or len(value) > 500 or any(c.isspace() for c in value)):
            raise ValueError("Địa chỉ Muse cần bắt đầu bằng https://")
        return value

    @field_validator("spreadsheet_id")
    @classmethod
    def valid_sheet_id(cls, value):
        value = value.strip()
        if value.startswith("https://"):
            parsed = urlparse(value)
            match = re.match(r"^/spreadsheets/d/([a-zA-Z0-9_-]+)(?:/|$)", parsed.path)
            if parsed.hostname != "docs.google.com" or not match:
                raise ValueError("Dán link Google Sheet hoặc Spreadsheet ID hợp lệ")
            value = match.group(1)
        if not re.fullmatch(r"[a-zA-Z0-9_-]{20,100}", value):
            raise ValueError("Dán link Google Sheet hoặc Spreadsheet ID hợp lệ")
        return value


PILOT_ROWS = [176, 181, 278, 283]
