from functools import lru_cache
from pathlib import Path
from typing import List

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    APP_NAME: str = "NEXUSOPS"
    APP_ENV: str = "development"
    SECRET_KEY: str = ""
    CREDENTIAL_ENCRYPTION_KEY: str = ""
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 480
    ALGORITHM: str = "HS256"

    DATABASE_URL: str = "sqlite:///./data/nexusops.db"

    ANSIBLE_LINUX_DIR: str = "/home/santhoshkumark/ansible-control/linux"
    ANSIBLE_WINDOWS_DIR: str = "/home/santhoshkumark/ansible-control/windows"
    ANSIBLE_PLAYBOOK_ROOT: str = str(
        Path(__file__).resolve().parents[3] / "ansible" / "playbooks"
    )
    ANSIBLE_ARTIFACTS_DIR: str = "./data/artifacts"
    ALLOWED_INVENTORY_DIRS: str = ""
    MAX_INVENTORY_FILE_BYTES: int = 1048576  # 1 MB
    ANSIBLE_HOST_KEY_CHECKING: bool = True
    ANSIBLE_KNOWN_HOSTS_FILE: str = "./data/ssh_known_hosts"
    JOB_STALE_TIMEOUT_MINUTES: int = 10

    SOFTWARE_REPO_URL: str = "http://localhost:8080/repository"
    ZABBIX_URL: str = ""
    ZABBIX_API_TOKEN: str = ""

    # Remote Access / Guacamole RDP & VNC Gateway
    GUACAMOLE_URL: str = ""
    GUACAMOLE_PUBLIC_URL: str = ""
    GUACAMOLE_JSON_SECRET_KEY: str = ""
    GUACAMOLE_VERIFY_TLS: bool = True
    GUACAMOLE_TIMEOUT_SECONDS: int = 15
    GUACAMOLE_TOKEN_TTL_SECONDS: int = 3600
    GUACAMOLE_VNC_TLS_SUPPORTED: bool = False
    GUACAMOLE_TUNNEL_BIND_HOST: str = ""
    GUACAMOLE_TUNNEL_TARGET_HOST: str = ""
    GUACAMOLE_GUACD_CONTAINER: str = "nexusops-guacd"
    VNC_SESSION_MAX_SECONDS: int = 3600
    VNC_ALLOWED_TARGETS: str = ""
    SFTP_MAX_UPLOAD_BYTES: int = 104857600  # 100 MB
    SSH_TUNNEL_ALLOWED_TARGETS: str = ""

    CORS_ORIGINS: str = "http://localhost:5173,http://127.0.0.1:5173"

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    @property
    def cors_origins_list(self) -> List[str]:
        return [o.strip() for o in self.CORS_ORIGINS.split(",") if o.strip()]

    def validate_production_secret(self) -> None:
        if (
            not self.SECRET_KEY
            or len(self.SECRET_KEY) < 32
            or self.SECRET_KEY.startswith("dev-")
            or "change-this" in self.SECRET_KEY.lower()
        ):
            raise ValueError(
                "Startup blocked: SECRET_KEY must be set to a strong random value (>= 32 characters). "
                "Generate one with: openssl rand -hex 32"
            )

    @property
    def allowed_inventory_dirs_list(self) -> List[Path]:
        if self.ALLOWED_INVENTORY_DIRS.strip():
            raw = [d.strip() for d in self.ALLOWED_INVENTORY_DIRS.split(",") if d.strip()]
        else:
            raw = [
                self.ANSIBLE_LINUX_DIR,
                self.ANSIBLE_WINDOWS_DIR,
                str(Path(__file__).resolve().parents[3] / "ansible" / "inventory"),
            ]
        return [Path(d).expanduser().resolve() for d in raw]


@lru_cache
def get_settings() -> Settings:
    return Settings()
