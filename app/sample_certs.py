"""Gera os arquivos .pfx/.p12 de teste em sample_certs/ (senha padrão 123456)."""
from __future__ import annotations

from datetime import timedelta
from pathlib import Path
from typing import List, Optional

from .cert_utils import build_pfx, format_cnpj
from .config import settings
from .database import utcnow
from .demo_data import FOREIGN_CNPJ, demo_client

README_NAME = "LEIA-ME.txt"


def _plan() -> List[dict]:
    padaria = demo_client("padaria")
    autopecas = demo_client("autopecas")
    clinica = demo_client("clinica")
    mercadinho = demo_client("mercadinho")
    return [
        {
            "file": "03_clinica_vida_plena_VALIDO_365d.pfx",
            "client": clinica, "cnpj": clinica["cnpj"], "start": -1, "end": 365,
            "use": "Renove o Cliente 3 (vencido) e veja o desbloqueio imediato.",
        },
        {
            "file": "04_mercadinho_bom_preco_VALIDO_365d.p12",
            "client": mercadinho, "cnpj": mercadinho["cnpj"], "start": -1, "end": 365,
            "use": "Cadastre o primeiro certificado do Cliente 4 (formato .p12).",
        },
        {
            "file": "02_auto_pecas_rota_sul_VALIDO_365d.pfx",
            "client": autopecas, "cnpj": autopecas["cnpj"], "start": -1, "end": 365,
            "use": "Renove o Cliente 2 (vencendo em breve).",
        },
        {
            "file": "01_padaria_pao_dourado_VENCIDO.pfx",
            "client": padaria, "cnpj": padaria["cnpj"], "start": -400, "end": -10,
            "use": "Envie para o Cliente 1 e veja o bloqueio cirúrgico acontecer.",
        },
        {
            "file": "99_cnpj_divergente_VALIDO.pfx",
            "client": {"name": "Empresa Estranha SA"}, "cnpj": FOREIGN_CNPJ, "start": -1, "end": 365,
            "use": "Envie para QUALQUER cliente: o upload é recusado (CNPJ não confere).",
        },
    ]


def generate_sample_certs(
    output_dir: Optional[Path] = None, password: Optional[str] = None, force: bool = False
) -> List[Path]:
    output_dir = Path(output_dir or settings.sample_certs_dir)
    password = password or settings.sample_password
    output_dir.mkdir(parents=True, exist_ok=True)
    now = utcnow()
    created: List[Path] = []
    lines = [
        "CERTIFICADOS DE TESTE (e-CNPJ A1 simulados) - NÃO usar em produção",
        f"Senha de todos os arquivos: {password}",
        "",
    ]
    for item in _plan():
        target = output_dir / item["file"]
        if force or not target.exists():
            target.write_bytes(
                build_pfx(
                    cnpj=item["cnpj"],
                    company_name=item["client"]["name"],
                    valid_from=now + timedelta(days=item["start"]),
                    valid_to=now + timedelta(days=item["end"]),
                    password=password,
                )
            )
            created.append(target)
        lines.append(f"- {item['file']}")
        lines.append(f"    CNPJ: {format_cnpj(item['cnpj'])} | {item['use']}")
    (output_dir / README_NAME).write_text("\n".join(lines) + "\n", encoding="utf-8")
    return created


def list_sample_certs(output_dir: Optional[Path] = None) -> List[dict]:
    output_dir = Path(output_dir or settings.sample_certs_dir)
    uses = {item["file"]: item["use"] for item in _plan()}
    if not output_dir.exists():
        return []
    return [
        {"file": p.name, "size": p.stat().st_size, "use": uses.get(p.name, "")}
        for p in sorted(output_dir.iterdir())
        if p.suffix.lower() in (".pfx", ".p12")
    ]
