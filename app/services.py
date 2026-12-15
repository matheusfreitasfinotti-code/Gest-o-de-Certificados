"""Regras de negócio: status, alertas (job diário), auditoria e registro de certificados."""
from __future__ import annotations

import logging
import math
import re
import threading
from datetime import datetime
from pathlib import Path
from typing import Iterable, List, Optional

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .cert_utils import CertificateData, format_cnpj
from .config import settings
from .database import utcnow
from .models import (
    ALERT_EXPIRED,
    EXPIRED,
    EXPIRING_SOON,
    INVALID,
    VALID,
    AlertLog,
    AuditEvent,
    Certificate,
    Client,
)

logger = logging.getLogger("certificados")

ALERT_CHANNEL = "EMAIL (simulado)"
NO_CERTIFICATE = "NO_CERTIFICATE"

# Evita que o job automático e o botão "Forçar Verificação" rodem ao mesmo tempo
# (o que poderia gerar alertas duplicados).
_check_lock = threading.Lock()

# Informações da última execução do job (exibidas no painel).
last_check_info: dict = {"ran_at": None, "trigger": None, "summary": None}


# ------------------------------------------------------------------ cálculo de status
def days_remaining(valid_to: datetime, now: Optional[datetime] = None) -> int:
    """Dias até o vencimento. Positivo = faltam N dias; negativo = venceu há N dias."""
    now = now or utcnow()
    seconds = (valid_to - now).total_seconds()
    days = seconds / 86400
    if seconds > 0:
        return math.ceil(days)
    return -math.floor(-days)  # dias completos desde o vencimento (0 = venceu hoje)


def expired_ago_text(days_left: int) -> str:
    n = abs(days_left)
    return "hoje" if n == 0 else f"há {n} dia(s)"


def compute_status(valid_from: datetime, valid_to: datetime, now: Optional[datetime] = None) -> str:
    now = now or utcnow()
    if now < valid_from:
        return INVALID  # certificado ainda não entrou em vigor
    if valid_to <= now:
        return EXPIRED
    if days_remaining(valid_to, now) <= settings.expiring_soon_days:
        return EXPIRING_SOON
    return VALID


def alert_type_for(days_left: int) -> Optional[str]:
    """Marco de alerta correspondente aos dias restantes (ex.: 5 dias -> D_7)."""
    for milestone in sorted(settings.alert_milestones):
        if days_left <= milestone:
            return f"D_{milestone}"
    return None


# ------------------------------------------------------------------------ consultas
def current_certificate(db: Session, client_id: int) -> Optional[Certificate]:
    """Certificado vigente do cliente = o último enviado (histórico é preservado)."""
    return db.scalars(
        select(Certificate)
        .where(Certificate.client_id == client_id)
        .order_by(Certificate.id.desc())
        .limit(1)
    ).first()


def refresh_status(db: Session, cert: Certificate, now: Optional[datetime] = None) -> str:
    """Recalcula o status com base na data atual e persiste se mudou."""
    status = compute_status(cert.valid_from, cert.valid_to, now)
    if cert.status != status:
        logger.info("Certificado %s: status %s -> %s", cert.id, cert.status, status)
        cert.status = status
        db.add(cert)
    return status


def client_view(db: Session, client: Client, now: Optional[datetime] = None) -> dict:
    now = now or utcnow()
    cert = current_certificate(db, client.id)
    data = {
        "id": client.id,
        "name": client.name,
        "cnpj": client.cnpj,
        "cnpj_formatted": format_cnpj(client.cnpj),
        "email": client.email,
        "phone": client.phone,
        "created_at": client.created_at,
        "status": NO_CERTIFICATE,
        "days_remaining": None,
        "fiscal_operations_blocked": True,
        "certificate": None,
    }
    if cert:
        status = refresh_status(db, cert, now)
        data.update(
            status=status,
            days_remaining=days_remaining(cert.valid_to, now),
            fiscal_operations_blocked=status in (EXPIRED, INVALID),
            certificate={
                "id": cert.id,
                "cnpj_extracted": cert.cnpj_extracted,
                "serial_number": cert.serial_number,
                "issuer": cert.issuer,
                "valid_from": cert.valid_from,
                "valid_to": cert.valid_to,
                "status": status,
                "file_reference": cert.file_reference,
                "updated_at": cert.updated_at,
            },
        )
    return data


def summary(db: Session, now: Optional[datetime] = None) -> dict:
    counts = {VALID: 0, EXPIRING_SOON: 0, EXPIRED: 0, INVALID: 0, NO_CERTIFICATE: 0}
    for client in db.scalars(select(Client)).all():
        counts[client_view(db, client, now)["status"]] += 1
    db.commit()
    counts["TOTAL"] = sum(counts.values())
    return counts


# ------------------------------------------------------------------------ auditoria
def record_audit(
    db: Session, client_id: Optional[int], action: str, allowed: bool, reason: str
) -> AuditEvent:
    event = AuditEvent(client_id=client_id, action=action, allowed=allowed, reason=reason)
    db.add(event)
    db.commit()
    return event


# --------------------------------------------------------------------------- alertas
def _alert_message(client: Client, cert: Certificate, alert_type: str, days_left: int) -> str:
    venc = cert.valid_to.strftime("%d/%m/%Y")
    if alert_type == ALERT_EXPIRED:
        return (
            f"[VENCIDO] O certificado digital e-CNPJ de {client.name} "
            f"({format_cnpj(client.cnpj)}) venceu em {venc} ({expired_ago_text(days_left)}). "
            "Emissão de NF-e/NFS-e e consultas fiscais estão BLOQUEADAS até a renovação."
        )
    plural = "dia" if days_left == 1 else "dias"
    return (
        f"[{alert_type}] O certificado digital e-CNPJ de {client.name} "
        f"({format_cnpj(client.cnpj)}) vence em {days_left} {plural} ({venc}). "
        "Providencie a renovação para evitar o bloqueio das operações fiscais."
    )


def _already_alerted(db: Session, cert_id: int, alert_type: str, now: datetime) -> bool:
    query = select(func.count(AlertLog.id)).where(
        AlertLog.certificate_id == cert_id, AlertLog.alert_type == alert_type
    )
    if alert_type == ALERT_EXPIRED:
        # Vencido: lembrete diário (no máximo 1 por dia).
        start = now.replace(hour=0, minute=0, second=0, microsecond=0)
        query = query.where(AlertLog.sent_at >= start)
    # Marcos D_30..D_1: cada marco é disparado uma única vez por certificado.
    return db.scalar(query) > 0


def run_daily_check(
    db: Session,
    now: Optional[datetime] = None,
    client_ids: Optional[Iterable[int]] = None,
    trigger: str = "manual",
) -> dict:
    """Recalcula status de todos os certificados vigentes e dispara alertas.

    É a MESMA função usada pelo scheduler automático e pelo botão
    "Forçar Verificação Agora". É idempotente: rodar várias vezes no mesmo
    dia não gera alertas duplicados.
    """
    with _check_lock:
        now = now or utcnow()
        query = select(Client).order_by(Client.id)
        if client_ids is not None:
            query = query.where(Client.id.in_(list(client_ids)))

        checked = 0
        status_changes = 0
        created: List[dict] = []

        for client in db.scalars(query).all():
            cert = current_certificate(db, client.id)
            if cert is None:
                continue
            checked += 1
            before = cert.status
            status = refresh_status(db, cert, now)
            if status != before:
                status_changes += 1
            if status == INVALID:
                continue

            left = days_remaining(cert.valid_to, now)
            alert_type = ALERT_EXPIRED if status == EXPIRED else alert_type_for(left)
            if alert_type is None or _already_alerted(db, cert.id, alert_type, now):
                continue

            alert = AlertLog(
                certificate_id=cert.id,
                alert_type=alert_type,
                channel=ALERT_CHANNEL,
                message=_alert_message(client, cert, alert_type, left),
                sent_at=now,
            )
            db.add(alert)
            db.flush()
            logger.warning("ALERTA %s -> %s <%s>: %s", alert_type, client.name, client.email, alert.message)
            created.append(
                {"client_id": client.id, "client": client.name, "alert_type": alert_type}
            )

        db.commit()
        result = {
            "ran_at": now,
            "trigger": trigger,
            "certificates_checked": checked,
            "status_changes": status_changes,
            "alerts_created": len(created),
            "alerts": created,
        }
        if client_ids is None:
            last_check_info.update(ran_at=now, trigger=trigger, summary=result)
        return result


# ----------------------------------------------------------- registro de certificados
def _safe_filename(name: str) -> str:
    stem = re.sub(r"[^A-Za-z0-9_.-]", "_", Path(name or "certificado.pfx").name)
    return stem[-80:] or "certificado.pfx"


def save_certificate_file(client_id: int, file_bytes: bytes, original_name: str) -> str:
    settings.storage_dir.mkdir(parents=True, exist_ok=True)
    stamp = utcnow().strftime("%Y%m%d%H%M%S%f")
    target = settings.storage_dir / f"cliente{client_id}_{stamp}_{_safe_filename(original_name)}"
    target.write_bytes(file_bytes)
    return str(target)


def register_certificate(
    db: Session,
    client: Client,
    data: CertificateData,
    file_bytes: bytes,
    original_name: str,
    now: Optional[datetime] = None,
) -> Certificate:
    """Salva o arquivo e cria o novo certificado vigente com status recalculado na hora."""
    reference = save_certificate_file(client.id, file_bytes, original_name)
    cert = Certificate(
        client_id=client.id,
        cnpj_extracted=data.cnpj,
        serial_number=data.serial_number,
        issuer=data.issuer,
        valid_from=data.valid_from,
        valid_to=data.valid_to,
        status=compute_status(data.valid_from, data.valid_to, now),
        file_reference=reference,
    )
    db.add(cert)
    db.commit()
    db.refresh(cert)
    return cert
