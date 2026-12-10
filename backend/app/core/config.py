from functools import lru_cache
from pathlib import Path
from typing import List

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    APP_NAME: str = "NEXUSOPS"
    APP_ENV: str = "development"
    SECRET_KEY: str = "dev-secret-key-change-in-production-nexusops-2026"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 480
    ALGORITHM: str = "HS256"

    DATABASE_URL: str = "sqlite:///./data/nexusops.db"

    ANSIBLE_LINUX_DIR: str = "/home/santhoshkumark/ansible-control/linux"
    ANSIBLE_WINDOWS_DIR: str = "/home/santhoshkumark/ansible-control/windows"
    ANSIBLE_PLAYBOOK_ROOT: str = str(
        Path(__file__).resolve().parents[3] / "ansible" / "playbooks"
    )
    ANSIBLE_ARTIFACTS_DIR: str = "./data/artifacts"

    SOFTWARE_REPO_URL: str = "http://localhost:8080/repository"
    ZABBIX_URL: str = ""
    ZABBIX_API_TOKEN: str = ""

    CORS_ORIGINS: str = "http://localhost:5173,http://127.0.0.1:5173"

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    @property
    def cors_origins_list(self) -> List[str]:
        return [o.strip() for o in self.CORS_ORIGINS.split(",") if o.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
