import os
from ipaddress import ip_network
from pathlib import Path
from typing import Optional

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# Localizar la raíz del proyecto para leer el archivo .env existente
CURRENT_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = CURRENT_DIR.parent.parent
ENV_PATH = PROJECT_ROOT / ".env"
LOAD_DOTENV = os.getenv("APINYC_LOAD_DOTENV", "1") != "0"

# Cargar variables con python-dotenv si está disponible
try:
    from dotenv import load_dotenv
    if LOAD_DOTENV:
        if ENV_PATH.exists():
            load_dotenv(dotenv_path=ENV_PATH)
        else:
            load_dotenv()
except ImportError:
    pass

class Settings(BaseSettings):
    DB_HOST: str = "localhost"
    DB_PORT: int = 5432
    DB_NAME: str = "nyc"
    DB_USER: str = "postgres"
    DB_PASSWORD: str = Field("", repr=False)
    DB_QUERY_TIMEOUT: int = 30000

    GROQ_API_KEY: Optional[str] = Field(None, repr=False)
    GROQ_MODEL: str = "openai/gpt-oss-120b"
    GROQ_TIMEOUT_SECONDS: float = Field(15, gt=0, le=60)
    DEEPSEEK_API_KEY: Optional[str] = Field(None, repr=False)
    DEEPSEEK_MODEL: str = "deepseek-v4-flash"
    GEMINI_API_KEY: Optional[str] = Field(None, repr=False)
    GEMINI_MODEL: str = "gemini-1.5-flash"

    PORT: int = 3000
    NODE_ENV: str = "development"
    API_QUERY_KEY: Optional[SecretStr] = Field(None, repr=False)
    APP_PUBLIC_ORIGIN: str = ""
    RENDER_EXTERNAL_URL: str = ""
    API_TRUSTED_PROXY_CIDRS: str = ""
    API_PUBLIC_REQUESTS_PER_IP_PER_MINUTE: int = Field(2, ge=1, le=1000)
    API_PUBLIC_REQUESTS_PER_IP_PER_DAY: int = Field(20, ge=1, le=10000)
    API_QUERY_REQUESTS_PER_MINUTE: int = Field(3, ge=1, le=1000)
    API_QUERY_REQUESTS_PER_DAY: int = Field(100, ge=1, le=10000)
    API_QUERY_MAX_CONCURRENT: int = Field(2, ge=1, le=20)
    API_QUERY_MAX_BODY_BYTES: int = Field(64 * 1024, ge=1024, le=1024 * 1024)

    model_config = SettingsConfigDict(
        env_file=str(ENV_PATH) if LOAD_DOTENV and ENV_PATH.exists() else None,
        env_file_encoding="utf-8",
        extra="ignore",
        hide_input_in_errors=True,
    )

    @field_validator("API_QUERY_KEY")
    @classmethod
    def validate_access_secret(cls, secret: Optional[SecretStr]) -> Optional[SecretStr]:
        value = secret.get_secret_value() if secret else ""
        if not value:
            return None
        if not 32 <= len(value) <= 256 or any(not 33 <= ord(char) <= 126 for char in value):
            raise ValueError("API_QUERY_KEY requiere entre 32 y 256 caracteres ASCII sin espacios.")
        return secret

    @field_validator("API_TRUSTED_PROXY_CIDRS")
    @classmethod
    def validate_proxy_cidrs(cls, value: str) -> str:
        if value.strip():
            for item in value.split(","):
                if ip_network(item.strip()).prefixlen == 0:
                    raise ValueError("No se permite confiar en todas las direcciones de proxy.")
        return value

    @property
    def is_production(self) -> bool:
        return self.NODE_ENV.lower() == "production"

    @property
    def database_url(self) -> str:
        return f"postgresql://{self.DB_USER}:{self.DB_PASSWORD}@{self.DB_HOST}:{self.DB_PORT}/{self.DB_NAME}"


settings = Settings()
