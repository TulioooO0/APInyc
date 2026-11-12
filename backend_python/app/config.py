import os
from pathlib import Path
from typing import Optional

# Localizar la raíz del proyecto para leer el archivo .env existente
CURRENT_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = CURRENT_DIR.parent.parent
ENV_PATH = PROJECT_ROOT / ".env"

# Cargar variables con python-dotenv si está disponible
try:
    from dotenv import load_dotenv
    if ENV_PATH.exists():
        load_dotenv(dotenv_path=ENV_PATH)
    else:
        load_dotenv()
except ImportError:
    pass

try:
    from pydantic_settings import BaseSettings, SettingsConfigDict

    class Settings(BaseSettings):
        # Base de datos PostgreSQL / PostGIS
        DB_HOST: str = os.getenv("DB_HOST", "localhost")
        DB_PORT: int = int(os.getenv("DB_PORT", "5432"))
        DB_NAME: str = os.getenv("DB_NAME", "nyc")
        DB_USER: str = os.getenv("DB_USER", "postgres")
        DB_PASSWORD: str = os.getenv("DB_PASSWORD", "postgres")
        DB_QUERY_TIMEOUT: int = int(os.getenv("DB_QUERY_TIMEOUT", "30000"))

        # Configuración de Inteligencia Artificial (Groq / OpenAI)
        GROQ_API_KEY: Optional[str] = os.getenv("GROQ_API_KEY")
        GROQ_MODEL: str = os.getenv("GROQ_MODEL", "openai/gpt-oss-120b")
        DEEPSEEK_API_KEY: Optional[str] = os.getenv("DEEPSEEK_API_KEY")
        DEEPSEEK_MODEL: str = os.getenv("DEEPSEEK_MODEL", "deepseek-v4-flash")
        GEMINI_API_KEY: Optional[str] = os.getenv("GEMINI_API_KEY")
        GEMINI_MODEL: str = os.getenv("GEMINI_MODEL", "gemini-1.5-flash")

        # Configuración del Servidor
        PORT: int = int(os.getenv("PORT", "3000"))
        NODE_ENV: str = os.getenv("NODE_ENV", "development")

        model_config = SettingsConfigDict(
            env_file=str(ENV_PATH) if ENV_PATH.exists() else None,
            env_file_encoding="utf-8",
            extra="ignore"
        )

        @property
        def database_url(self) -> str:
            return f"postgresql://{self.DB_USER}:{self.DB_PASSWORD}@{self.DB_HOST}:{self.DB_PORT}/{self.DB_NAME}"

    settings = Settings()

except Exception:
    class FallbackSettings:
        DB_HOST: str = os.getenv("DB_HOST", "localhost")
        DB_PORT: int = int(os.getenv("DB_PORT", "5432"))
        DB_NAME: str = os.getenv("DB_NAME", "nyc")
        DB_USER: str = os.getenv("DB_USER", "postgres")
        DB_PASSWORD: str = os.getenv("DB_PASSWORD", "postgres")
        DB_QUERY_TIMEOUT: int = int(os.getenv("DB_QUERY_TIMEOUT", "30000"))

        GROQ_API_KEY: Optional[str] = os.getenv("GROQ_API_KEY")
        GROQ_MODEL: str = os.getenv("GROQ_MODEL", "openai/gpt-oss-120b")
        DEEPSEEK_API_KEY: Optional[str] = os.getenv("DEEPSEEK_API_KEY")
        DEEPSEEK_MODEL: str = os.getenv("DEEPSEEK_MODEL", "deepseek-v4-flash")
        GEMINI_API_KEY: Optional[str] = os.getenv("GEMINI_API_KEY")
        GEMINI_MODEL: str = os.getenv("GEMINI_MODEL", "gemini-1.5-flash")

        PORT: int = int(os.getenv("PORT", "3000"))
        NODE_ENV: str = os.getenv("NODE_ENV", "development")

        @property
        def database_url(self) -> str:
            return f"postgresql://{self.DB_USER}:{self.DB_PASSWORD}@{self.DB_HOST}:{self.DB_PORT}/{self.DB_NAME}"

    settings = FallbackSettings()
