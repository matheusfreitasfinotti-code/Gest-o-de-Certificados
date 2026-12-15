"""Leitura de .pfx/.p12 e validação de CNPJ."""
from datetime import timedelta

import pytest

from app.cert_utils import (
    CertificateParseError,
    build_pfx,
    format_cnpj,
    is_valid_cnpj,
    make_cnpj,
    parse_pfx,
)
from app.database import utcnow

CNPJ = make_cnpj("112223330001")


def test_cnpj_validation():
    assert is_valid_cnpj("11.444.777/0001-61")
    assert is_valid_cnpj(CNPJ)
    assert not is_valid_cnpj("11.444.777/0001-62")  # dígito errado
    assert not is_valid_cnpj("11111111111111")  # todos iguais
    assert not is_valid_cnpj("123")
    assert format_cnpj("11444777000161") == "11.444.777/0001-61"


def test_parse_pfx_reads_cnpj_and_validity():
    now = utcnow()
    valid_to = now + timedelta(days=365)
    pfx = build_pfx(CNPJ, "Empresa Teste LTDA", now - timedelta(days=1), valid_to, "123456", key_size=1024)

    data = parse_pfx(pfx, "123456")

    assert data.cnpj == CNPJ
    assert abs((data.valid_to - valid_to).total_seconds()) < 2
    assert data.valid_from < now
    assert "AC DEMO" in data.issuer
    assert CNPJ in data.subject
    assert data.serial_number


def test_parse_pfx_wrong_password():
    now = utcnow()
    pfx = build_pfx(CNPJ, "Empresa", now, now + timedelta(days=10), "123456", key_size=1024)
    with pytest.raises(CertificateParseError):
        parse_pfx(pfx, "senha-errada")


def test_parse_garbage_file():
    with pytest.raises(CertificateParseError):
        parse_pfx(b"isto nao e um certificado", "123456")
    with pytest.raises(CertificateParseError):
        parse_pfx(b"", "123456")


def test_generate_sample_certs(tmp_path):
    from app.sample_certs import generate_sample_certs, list_sample_certs

    created = generate_sample_certs(tmp_path, "123456")
    names = {p.name for p in created}
    assert any("VALIDO_365d" in n for n in names)
    assert any("VENCIDO" in n for n in names)
    assert (tmp_path / "LEIA-ME.txt").exists()

    expired = next(p for p in created if "VENCIDO" in p.name)
    data = parse_pfx(expired.read_bytes(), "123456")
    assert data.valid_to < utcnow()

    # Rodar de novo não regera (idempotente)
    assert generate_sample_certs(tmp_path, "123456") == []
    assert len(list_sample_certs(tmp_path)) == len(created)
