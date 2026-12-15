"""Clientes de demonstração usados pelo seed e pelo gerador de certificados de teste."""
from __future__ import annotations

from .cert_utils import make_cnpj

# Cada cenário: dias até o vencimento (None = sem certificado).
DEMO_CLIENTS = [
    {
        "key": "padaria",
        "name": "Padaria Pão Dourado LTDA",
        "cnpj": make_cnpj("112223330001"),
        "email": "financeiro@paodourado.com.br",
        "phone": "(27) 3333-1001",
        "seed_days_to_expire": 180,  # VÁLIDO
    },
    {
        "key": "autopecas",
        "name": "Auto Peças Rota Sul LTDA",
        "cnpj": make_cnpj("223334440001"),
        "email": "contato@rotasul.com.br",
        "phone": "(27) 3333-2002",
        "seed_days_to_expire": 5,  # VENCENDO EM BREVE
    },
    {
        "key": "clinica",
        "name": "Clínica Vida Plena LTDA",
        "cnpj": make_cnpj("334445550001"),
        "email": "adm@vidaplena.com.br",
        "phone": "(27) 3333-3003",
        "seed_days_to_expire": -3,  # VENCIDO há 3 dias
    },
    {
        "key": "mercadinho",
        "name": "Mercadinho Bom Preço ME",
        "cnpj": make_cnpj("445556660001"),
        "email": "dono@bompreco.com.br",
        "phone": "(27) 3333-4004",
        "seed_days_to_expire": None,  # SEM CERTIFICADO
    },
]

# CNPJ válido que não pertence a nenhum cliente (para demonstrar a rejeição no upload).
FOREIGN_CNPJ = make_cnpj("998887770001")


def demo_client(key: str) -> dict:
    return next(c for c in DEMO_CLIENTS if c["key"] == key)
