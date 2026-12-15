"""Popula o banco com 4 clientes de demonstração (só quando o banco está vazio)."""
from __future__ import annotations

import logging
from datetime import timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .cert_utils import build_pfx, parse_pfx
from .config import settings
from .database import utcnow
from .demo_data import DEMO_CLIENTS
from .models import Client
from .services import register_certificate

logger = logging.getLogger("certificados")


def seed_if_empty(db: Session) -> bool:
    if db.scalar(select(func.count(Client.id))) > 0:
        return False

    now = utcnow()
    for demo in DEMO_CLIENTS:
        client = Client(
            name=demo["name"], cnpj=demo["cnpj"], email=demo["email"], phone=demo["phone"]
        )
        db.add(client)
        db.commit()
        db.refresh(client)

        days = demo["seed_days_to_expire"]
        if days is None:
            continue  # Cliente 4: sem certificado

        valid_to = now + timedelta(days=days)
        valid_from = valid_to - timedelta(days=365)
        pfx = build_pfx(
            cnpj=demo["cnpj"],
            company_name=demo["name"],
            valid_from=valid_from,
            valid_to=valid_to,
            password=settings.sample_password,
        )
        # Passa pelo MESMO pipeline real de leitura usado no upload.
        data = parse_pfx(pfx, settings.sample_password)
        register_certificate(db, client, data, pfx, f"seed_{demo['key']}.pfx", now=now)

    logger.info("Seed concluído: %d clientes de demonstração criados.", len(DEMO_CLIENTS))
    return True
