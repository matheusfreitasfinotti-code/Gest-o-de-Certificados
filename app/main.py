"""API FastAPI + frontend estático + job automático em segundo plano."""
from __future__ import annotations

import asyncio
import logging
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path
from typing import List, Optional

from fastapi import Depends, FastAPI, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
import re

from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .cert_utils import CertificateParseError, format_cnpj, is_valid_cnpj, only_digits, parse_pfx
from .config import settings
from .database import SessionLocal, get_db, init_db, utcnow
from .dependencies import CertificateBlockedError, CertificateContext, require_valid_certificate
from .models import EXPIRING_SOON, AlertLog, AuditEvent, Certificate, Client
from .sample_certs import generate_sample_certs, list_sample_certs
from .seed import seed_if_empty
from .services import (
    client_view,
    last_check_info,
    record_audit,
    register_certificate,
    run_daily_check,
    summary,
)

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s [%(name)s] %(message)s")
logger = logging.getLogger("certificados")

STATIC_DIR = Path(__file__).resolve().parent / "static"


# ------------------------------------------------------------------ job em background
def _run_check_job(trigger: str) -> dict:
    db = SessionLocal()
    try:
        return run_daily_check(db, trigger=trigger)
    finally:
        db.close()


async def _scheduler_loop(interval: int) -> None:
    logger.info("Scheduler automático ativo: verificação a cada %s segundos.", interval)
    while True:
        await asyncio.sleep(interval)
        try:
            result = await asyncio.to_thread(_run_check_job, "scheduler")
            logger.info("Job automático: %s alerta(s) novo(s).", result["alerts_created"])
        except Exception:  # noqa: BLE001 - o loop nunca pode morrer
            logger.exception("Falha no job automático de verificação.")


@asynccontextmanager
async def lifespan(_app: FastAPI):
    # 1) Banco e tabelas
    init_db()
    # 2) Certificados de teste prontos para upload
    created = generate_sample_certs()
    if created:
        logger.info("Certificados de teste gerados em %s", settings.sample_certs_dir)
    # 3) Seed dos 4 clientes de demonstração
    if settings.auto_seed:
        with SessionLocal() as db:
            seed_if_empty(db)
    # 4) Primeira verificação imediata na subida
    await asyncio.to_thread(_run_check_job, "startup")
    # 5) Verificação periódica em background
    task = None
    if settings.scheduler_enabled:
        task = asyncio.create_task(_scheduler_loop(settings.check_interval_seconds))
    yield
    if task:
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass


app = FastAPI(
    title="Gestão de Certificados Digitais e-CNPJ",
    description="Alertas automáticos de vencimento e bloqueio cirúrgico de operações fiscais.",
    version="1.0.0",
    lifespan=lifespan,
)
app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


@app.exception_handler(CertificateBlockedError)
async def _blocked_handler(_request: Request, exc: CertificateBlockedError) -> JSONResponse:
    return JSONResponse(status_code=exc.status_code, content=exc.payload)


# ------------------------------------------------------------------------- schemas
class ClientCreate(BaseModel):
    name: str = Field(..., min_length=2, max_length=200)
    cnpj: str
    email: Optional[str] = Field(None, max_length=200)
    phone: Optional[str] = Field(None, max_length=30)

    @field_validator("email")
    @classmethod
    def _check_email(cls, v: Optional[str]) -> Optional[str]:
        v = (v or "").strip()
        if not v:
            return None
        if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", v):
            raise ValueError("E-mail inválido.")
        return v.lower()

    @field_validator("name")
    @classmethod
    def _strip_name(cls, v: str) -> str:
        v = v.strip()
        if len(v) < 2:
            raise ValueError("Informe o nome do cliente.")
        return v

    @field_validator("cnpj")
    @classmethod
    def _check_cnpj(cls, v: str) -> str:
        digits = only_digits(v)
        if not is_valid_cnpj(digits):
            raise ValueError("CNPJ inválido (verifique os dígitos verificadores).")
        return digits


def _iso(dt: Optional[datetime]) -> Optional[str]:
    return dt.isoformat() + "Z" if dt else None


# ---------------------------------------------------------------------------- rotas
@app.get("/", include_in_schema=False)
def index() -> FileResponse:
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/api/health")
def health() -> dict:
    return {"status": "ok", "time": _iso(utcnow())}


@app.get("/api/info")
def info() -> dict:
    return {
        "sample_certs_dir": str(settings.sample_certs_dir),
        "sample_password": settings.sample_password,
        "sample_certs": list_sample_certs(),
        "scheduler_enabled": settings.scheduler_enabled,
        "check_interval_seconds": settings.check_interval_seconds,
        "alert_milestones": settings.alert_milestones,
        "last_check": {
            "ran_at": _iso(last_check_info["ran_at"]),
            "trigger": last_check_info["trigger"],
            "alerts_created": (last_check_info["summary"] or {}).get("alerts_created"),
        },
    }


@app.get("/api/sample-certs/{filename}")
def download_sample_cert(filename: str) -> FileResponse:
    allowed = {c["file"] for c in list_sample_certs()}
    if filename not in allowed:
        raise HTTPException(status_code=404, detail="Arquivo de teste não encontrado.")
    return FileResponse(
        settings.sample_certs_dir / filename,
        media_type="application/x-pkcs12",
        filename=filename,
    )


@app.get("/api/summary")
def get_summary(db: Session = Depends(get_db)) -> dict:
    return summary(db)


@app.get("/api/clients")
def list_clients(db: Session = Depends(get_db)) -> List[dict]:
    now = utcnow()
    clients = db.scalars(select(Client).order_by(Client.id)).all()
    result = [client_view(db, c, now) for c in clients]
    db.commit()
    return result


@app.get("/api/clients/{client_id}")
def get_client(client_id: int, db: Session = Depends(get_db)) -> dict:
    client = db.get(Client, client_id)
    if client is None:
        raise HTTPException(status_code=404, detail="Cliente não encontrado.")
    data = client_view(db, client)
    db.commit()
    return data


@app.post("/api/clients", status_code=201)
def create_client(payload: ClientCreate, db: Session = Depends(get_db)) -> dict:
    client = Client(name=payload.name, cnpj=payload.cnpj, email=payload.email, phone=payload.phone)
    db.add(client)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail="Já existe um cliente com este CNPJ.")
    db.refresh(client)
    record_audit(db, client.id, "CREATE_CLIENT", True, "Cliente cadastrado.")
    return client_view(db, client)


@app.get("/api/certificates")
def list_certificates(
    client_id: Optional[int] = Query(None), db: Session = Depends(get_db)
) -> List[dict]:
    query = select(Certificate).order_by(Certificate.id.desc())
    if client_id is not None:
        query = query.where(Certificate.client_id == client_id)
    return [
        {
            "id": c.id,
            "client_id": c.client_id,
            "cnpj_extracted": c.cnpj_extracted,
            "serial_number": c.serial_number,
            "issuer": c.issuer,
            "valid_from": _iso(c.valid_from),
            "valid_to": _iso(c.valid_to),
            "status": c.status,
            "updated_at": _iso(c.updated_at),
        }
        for c in db.scalars(query).all()
    ]


@app.post("/api/certificates/upload")
async def upload_certificate(
    client_id: int = Form(...),
    password: str = Form(""),
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
) -> dict:
    client = db.get(Client, client_id)
    if client is None:
        raise HTTPException(status_code=404, detail="Cliente não encontrado.")

    filename = file.filename or "certificado.pfx"
    if not filename.lower().endswith((".pfx", ".p12")):
        raise HTTPException(status_code=400, detail="Envie um arquivo .pfx ou .p12 (certificado A1).")

    content = await file.read()
    if len(content) > settings.max_upload_bytes:
        raise HTTPException(status_code=413, detail="Arquivo muito grande para um certificado A1.")

    try:
        data = parse_pfx(content, password)
    except CertificateParseError as exc:
        record_audit(db, client.id, "UPLOAD_CERTIFICATE", False, str(exc))
        raise HTTPException(status_code=400, detail=str(exc))

    if not data.cnpj:
        reason = "Não foi encontrado CNPJ no certificado (é um e-CNPJ?)."
        record_audit(db, client.id, "UPLOAD_CERTIFICATE", False, reason)
        raise HTTPException(status_code=422, detail=reason)

    if data.cnpj != client.cnpj:
        reason = (
            f"O CNPJ do certificado ({format_cnpj(data.cnpj)}) não confere com o CNPJ "
            f"do cliente ({format_cnpj(client.cnpj)}). Upload recusado."
        )
        record_audit(db, client.id, "UPLOAD_CERTIFICATE", False, reason)
        raise HTTPException(
            status_code=422,
            detail={"code": "CNPJ_MISMATCH", "message": reason,
                    "certificate_cnpj": data.cnpj, "client_cnpj": client.cnpj},
        )

    cert = register_certificate(db, client, data, content, filename)
    # Recalcula alertas na hora para este cliente (ex.: upload de certificado já vencido).
    check = run_daily_check(db, client_ids=[client.id], trigger="upload")
    record_audit(
        db, client.id, "UPLOAD_CERTIFICATE", True,
        f"Certificado {cert.serial_number} cadastrado. Válido até "
        f"{cert.valid_to.strftime('%d/%m/%Y')} (status {cert.status}).",
    )
    view = client_view(db, client)
    db.commit()
    return {
        "message": "Certificado lido e cadastrado com sucesso.",
        "client": view,
        "alerts_created": check["alerts_created"],
    }


@app.post("/api/jobs/run-daily-check")
def force_daily_check(db: Session = Depends(get_db)) -> dict:
    result = run_daily_check(db, trigger="manual")
    result["ran_at"] = _iso(result["ran_at"])
    return result


@app.get("/api/alerts")
def list_alerts(
    limit: int = Query(100, ge=1, le=1000), db: Session = Depends(get_db)
) -> List[dict]:
    rows = db.execute(
        select(AlertLog, Certificate, Client)
        .join(Certificate, AlertLog.certificate_id == Certificate.id)
        .join(Client, Certificate.client_id == Client.id)
        .order_by(AlertLog.id.desc())
        .limit(limit)
    ).all()
    return [
        {
            "id": a.id,
            "certificate_id": a.certificate_id,
            "client_id": cl.id,
            "client_name": cl.name,
            "alert_type": a.alert_type,
            "channel": a.channel,
            "message": a.message,
            "sent_at": _iso(a.sent_at),
        }
        for a, _c, cl in rows
    ]


@app.get("/api/audit")
def list_audit(
    limit: int = Query(100, ge=1, le=1000), db: Session = Depends(get_db)
) -> List[dict]:
    rows = db.execute(
        select(AuditEvent, Client)
        .outerjoin(Client, AuditEvent.client_id == Client.id)
        .order_by(AuditEvent.id.desc())
        .limit(limit)
    ).all()
    return [
        {
            "id": e.id,
            "client_id": e.client_id,
            "client_name": cl.name if cl else None,
            "action": e.action,
            "allowed": e.allowed,
            "reason": e.reason,
            "created_at": _iso(e.created_at),
        }
        for e, cl in rows
    ]


# ------------------------------------------------- operações (bloqueio cirúrgico)
def _approved(ctx: CertificateContext, operation: str, extra: dict) -> dict:
    response = {
        "status": "APPROVED",
        "operation": operation,
        "client_id": ctx.client.id,
        "client_name": ctx.client.name,
        "certificate_status": ctx.status,
        "certificate_valid_to": _iso(ctx.certificate.valid_to),
        "days_remaining": ctx.days_remaining,
        **extra,
    }
    if ctx.status == EXPIRING_SOON:
        response["warning"] = (
            f"Operação liberada, mas o certificado vence em {ctx.days_remaining} dia(s). "
            "Renove para evitar bloqueio."
        )
    return response


@app.post("/api/operations/emit-invoice")
def emit_invoice(
    ctx: CertificateContext = Depends(require_valid_certificate("EMIT_INVOICE")),
) -> dict:
    """Emissão de NF-e/NFS-e (simulada). Exige certificado válido."""
    number = f"{ctx.client.id:03d}{utcnow().strftime('%y%m%d%H%M%S')}"
    return _approved(
        ctx,
        "EMIT_INVOICE",
        {
            "message": f"NF-e nº {number} emitida com sucesso (simulação).",
            "invoice_number": number,
            "amount": ctx.request.amount,
        },
    )


@app.post("/api/operations/consult-fiscal")
def consult_fiscal(
    ctx: CertificateContext = Depends(require_valid_certificate("CONSULT_FISCAL")),
) -> dict:
    """Consulta a serviços fiscais (simulada). Exige certificado válido."""
    return _approved(
        ctx,
        "CONSULT_FISCAL",
        {"message": "Consulta à SEFAZ realizada: nenhuma pendência encontrada (simulação)."},
    )


class BasicRequest(BaseModel):
    client_id: int = Field(..., ge=1)


@app.post("/api/operations/basic-report")
def basic_report(payload: BasicRequest, db: Session = Depends(get_db)) -> dict:
    """Função básica que NÃO depende do certificado: sempre liberada."""
    client = db.get(Client, payload.client_id)
    if client is None:
        raise HTTPException(status_code=404, detail="Cliente não encontrado.")
    view = client_view(db, client)
    db.commit()
    record_audit(db, client.id, "BASIC_REPORT", True, "Função básica: não depende do certificado.")
    left = view["days_remaining"]
    return {
        "status": "APPROVED",
        "operation": "BASIC_REPORT",
        "message": "Relatório gerencial gerado (função básica, sempre liberada).",
        "client_name": client.name,
        "certificate_status": view["status"],
        "days_remaining": left if left is not None else None,
    }


__all__ = ["app"]
