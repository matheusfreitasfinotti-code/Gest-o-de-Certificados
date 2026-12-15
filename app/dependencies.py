"""Bloqueio cirúrgico: dependência reutilizável para rotas que exigem certificado válido."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Optional

from fastapi import Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from .cert_utils import format_cnpj
from .database import get_db
from .models import EXPIRED, EXPIRING_SOON, INVALID, Certificate, Client
from .services import (
    current_certificate,
    days_remaining,
    expired_ago_text,
    record_audit,
    refresh_status,
)

RENEW_HINT = (
    "Clique em 'Renovar Certificado' e envie o novo arquivo .pfx/.p12 do e-CNPJ. "
    "O desbloqueio é imediato após o upload de um certificado válido."
)


class OperationRequest(BaseModel):
    client_id: int = Field(..., ge=1, description="ID do cliente")
    description: Optional[str] = Field(None, max_length=300)
    amount: Optional[float] = Field(None, ge=0)


class CertificateBlockedError(Exception):
    """Gera a resposta HTTP 423 (Locked) com JSON estruturado."""

    status_code = 423

    def __init__(self, payload: dict) -> None:
        super().__init__(payload.get("message"))
        self.payload = payload


@dataclass
class CertificateContext:
    client: Client
    certificate: Certificate
    status: str
    days_remaining: int
    request: OperationRequest


def require_valid_certificate(action: str) -> Callable[..., CertificateContext]:
    """Fábrica da dependência. Uso: ``Depends(require_valid_certificate("EMIT_INVOICE"))``.

    - Sem certificado, VENCIDO ou INVÁLIDO -> HTTP 423 + auditoria (allowed=False).
    - VALID ou EXPIRING_SOON -> libera + auditoria (allowed=True).
    Rotas que não usam esta dependência continuam liberadas (bloqueio cirúrgico).
    """

    def dependency(
        payload: OperationRequest, db: Session = Depends(get_db)
    ) -> CertificateContext:
        client = db.get(Client, payload.client_id)
        if client is None:
            raise HTTPException(status_code=404, detail="Cliente não encontrado.")

        base = {
            "action": action,
            "client_id": client.id,
            "client_name": client.name,
            "cnpj": format_cnpj(client.cnpj),
            "blocked_scope": "Somente operações fiscais que dependem do certificado digital. "
            "As demais funções do sistema continuam liberadas.",
            "how_to_fix": RENEW_HINT,
        }

        cert = current_certificate(db, client.id)
        if cert is None:
            reason = "Bloqueado: cliente sem certificado digital cadastrado."
            record_audit(db, client.id, action, False, reason)
            raise CertificateBlockedError(
                {
                    **base,
                    "code": "CERTIFICATE_MISSING",
                    "message": f"{client.name} não possui certificado digital (e-CNPJ) cadastrado. "
                    "Cadastre o certificado A1 para liberar esta operação.",
                    "valid_to": None,
                }
            )

        status = refresh_status(db, cert, None)
        db.commit()
        left = days_remaining(cert.valid_to)
        valid_to_br = cert.valid_to.strftime("%d/%m/%Y")

        if status == EXPIRED:
            reason = f"Bloqueado: certificado vencido em {valid_to_br}."
            record_audit(db, client.id, action, False, reason)
            raise CertificateBlockedError(
                {
                    **base,
                    "code": "CERTIFICATE_EXPIRED",
                    "message": f"O certificado digital (e-CNPJ) de {client.name} venceu em "
                    f"{valid_to_br} ({expired_ago_text(left)}). Esta operação está bloqueada "
                    "até a renovação do certificado.",
                    "valid_to": cert.valid_to.isoformat() + "Z",
                    "days_remaining": left,
                }
            )

        if status == INVALID:
            reason = "Bloqueado: certificado ainda não está em vigor."
            record_audit(db, client.id, action, False, reason)
            raise CertificateBlockedError(
                {
                    **base,
                    "code": "CERTIFICATE_INVALID",
                    "message": f"O certificado de {client.name} ainda não está em vigor "
                    f"(início em {cert.valid_from.strftime('%d/%m/%Y')}).",
                    "valid_to": cert.valid_to.isoformat() + "Z",
                }
            )

        note = " (atenção: vencendo em breve)" if status == EXPIRING_SOON else ""
        record_audit(
            db, client.id, action, True,
            f"Liberado: certificado válido até {valid_to_br}, {left} dia(s) restantes{note}.",
        )
        return CertificateContext(
            client=client, certificate=cert, status=status, days_remaining=left, request=payload
        )

    dependency.__name__ = f"require_valid_certificate_{action.lower()}"
    return dependency
