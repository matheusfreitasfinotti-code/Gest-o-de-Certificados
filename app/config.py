"""Configurações centrais (todas sobrescrevíveis por variáveis de ambiente)."""
from __future__ import annotations

import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent


def _milestones(raw: str) -> list:
    values = {int(x) for x in raw.split(",") if x.strip()}
    return sorted((v for v in values if v > 0), reverse=True)


class Settings:
    def __init__(self) -> None:
        self.database_url: str = os.getenv(
            "DATABASE_URL", f"sqlite:///{(BASE_DIR / 'data' / 'certificados.db').as_posix()}"
        )
        self.storage_dir = Path(os.getenv("STORAGE_DIR", str(BASE_DIR / "storage" / "certs")))
        self.sample_certs_dir = Path(os.getenv("SAMPLE_CERTS_DIR", str(BASE_DIR / "sample_certs")))
        self.sample_password: str = os.getenv("SAMPLE_CERT_PASSWORD", "123456")
        # Intervalo do job automático em segundos (padrão: 1 hora).
        self.check_interval_seconds: int = int(os.getenv("CHECK_INTERVAL_SECONDS", "3600"))
        self.scheduler_enabled: bool = os.getenv("SCHEDULER_ENABLED", "1") == "1"
        self.auto_seed: bool = os.getenv("AUTO_SEED", "1") == "1"
        # Marcos de alerta (dias antes do vencimento).
        self.alert_milestones: list = _milestones(os.getenv("ALERT_MILESTONES", "30,15,7,3,1"))
        # A partir de quantos dias restantes o status vira EXPIRING_SOON.
        self.expiring_soon_days: int = int(os.getenv("EXPIRING_SOON_DAYS", "30"))
        self.max_upload_bytes: int = int(os.getenv("MAX_UPLOAD_BYTES", str(1024 * 1024)))


settings = Settings()
