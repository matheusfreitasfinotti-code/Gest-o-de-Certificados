"""Leitura e geração de certificados A1 (.pfx/.p12) e validação de CNPJ."""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from typing import List, Optional

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.hazmat.primitives.serialization import pkcs12
from cryptography.x509.oid import NameOID, ObjectIdentifier

# OID ICP-Brasil onde o CNPJ do titular fica no SubjectAltName (otherName).
CNPJ_OID = ObjectIdentifier("2.16.76.1.3.3")
TEST_CA_NAME = "AC DEMO GESTAO DE CERTIFICADOS - APENAS TESTE"


# --------------------------------------------------------------------------- CNPJ
def only_digits(value: Optional[str]) -> str:
    return re.sub(r"\D", "", value or "")


def cnpj_check_digits(base12: str) -> str:
    """Calcula os 2 dígitos verificadores de um CNPJ a partir dos 12 primeiros."""
    def digit(numbers: str, weights: List[int]) -> str:
        total = sum(int(n) * w for n, w in zip(numbers, weights))
        rest = total % 11
        return "0" if rest < 2 else str(11 - rest)

    w1 = [5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2]
    w2 = [6] + w1
    d1 = digit(base12, w1)
    d2 = digit(base12 + d1, w2)
    return d1 + d2


def make_cnpj(base12: str) -> str:
    base12 = only_digits(base12)
    if len(base12) != 12:
        raise ValueError("A base do CNPJ precisa ter 12 dígitos.")
    return base12 + cnpj_check_digits(base12)


def is_valid_cnpj(value: Optional[str]) -> bool:
    cnpj = only_digits(value)
    if len(cnpj) != 14 or cnpj == cnpj[0] * 14:
        return False
    return cnpj[12:] == cnpj_check_digits(cnpj[:12])


def format_cnpj(value: Optional[str]) -> str:
    c = only_digits(value)
    if len(c) != 14:
        return value or ""
    return f"{c[:2]}.{c[2:5]}.{c[5:8]}/{c[8:12]}-{c[12:]}"


# ------------------------------------------------------------------ leitura do .pfx
class CertificateParseError(Exception):
    """Arquivo inválido, senha incorreta ou certificado sem dados mínimos."""


@dataclass
class CertificateData:
    cnpj: Optional[str]
    serial_number: str
    issuer: str
    subject: str
    valid_from: datetime  # UTC sem tzinfo
    valid_to: datetime  # UTC sem tzinfo


def _to_naive_utc(dt: datetime) -> datetime:
    if dt.tzinfo is not None:
        dt = dt.astimezone(timezone.utc).replace(tzinfo=None)
    return dt


def _cert_validity(cert: x509.Certificate):
    start = getattr(cert, "not_valid_before_utc", None) or cert.not_valid_before
    end = getattr(cert, "not_valid_after_utc", None) or cert.not_valid_after
    return _to_naive_utc(start), _to_naive_utc(end)


def _decode_der_string(raw: bytes) -> str:
    """Decodifica um valor DER simples (OCTET/Printable/UTF8/IA5 STRING)."""
    if len(raw) >= 2 and raw[0] in (0x04, 0x0C, 0x13, 0x16):
        length = raw[1]
        offset = 2
        if length & 0x80:
            n = length & 0x7F
            length = int.from_bytes(raw[2 : 2 + n], "big")
            offset = 2 + n
        raw = raw[offset : offset + length]
    return raw.decode("latin-1", errors="ignore")


def extract_cnpj(cert: x509.Certificate) -> Optional[str]:
    """Extrai o CNPJ do certificado.

    Ordem de busca:
      1. SubjectAltName otherName OID 2.16.76.1.3.3 (padrão ICP-Brasil);
      2. CN no formato "RAZAO SOCIAL:CNPJ" (padrão ICP-Brasil);
      3. Qualquer sequência de 14 dígitos nos atributos do Subject.
    Dá preferência a candidatos com dígitos verificadores válidos.
    """
    candidates: List[str] = []

    try:
        san = cert.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
        for other in san.get_values_for_type(x509.OtherName):
            if other.type_id == CNPJ_OID:
                digits = only_digits(_decode_der_string(other.value))
                if len(digits) >= 14:
                    candidates.append(digits[-14:])
    except x509.ExtensionNotFound:
        pass

    for attr in cert.subject.get_attributes_for_oid(NameOID.COMMON_NAME):
        value = str(attr.value)
        if ":" in value:
            digits = only_digits(value.rsplit(":", 1)[1])
            if len(digits) == 14:
                candidates.append(digits)

    for attr in cert.subject:
        for match in re.findall(r"\d{14}", only_digits_keep_groups(str(attr.value))):
            candidates.append(match)

    for c in candidates:
        if is_valid_cnpj(c):
            return c
    return candidates[0] if candidates else None


def only_digits_keep_groups(value: str) -> str:
    """Remove pontuação de CNPJ formatado mantendo separação entre blocos de texto."""
    return re.sub(r"(?<=\d)[./-](?=\d)", "", value)


def parse_pfx(data: bytes, password: Optional[str]) -> CertificateData:
    """Abre um .pfx/.p12 e extrai CNPJ, emissor, série e validade."""
    if not data:
        raise CertificateParseError("Arquivo vazio.")
    pwd = password.encode("utf-8") if password else None
    try:
        _key, cert, _extra = pkcs12.load_key_and_certificates(data, pwd)
    except (ValueError, TypeError) as exc:
        raise CertificateParseError(
            "Não foi possível abrir o certificado: senha incorreta ou arquivo .pfx/.p12 inválido."
        ) from exc
    if cert is None:
        raise CertificateParseError("O arquivo não contém um certificado de titular.")

    valid_from, valid_to = _cert_validity(cert)
    return CertificateData(
        cnpj=extract_cnpj(cert),
        serial_number=format(cert.serial_number, "X"),
        issuer=cert.issuer.rfc4514_string(),
        subject=cert.subject.rfc4514_string(),
        valid_from=valid_from,
        valid_to=valid_to,
    )


# ---------------------------------------------------------- geração (para testes/demo)
@lru_cache(maxsize=4)
def _test_ca(key_size: int = 2048):
    key = rsa.generate_private_key(public_exponent=65537, key_size=key_size)
    name = x509.Name(
        [
            x509.NameAttribute(NameOID.COUNTRY_NAME, "BR"),
            x509.NameAttribute(NameOID.ORGANIZATION_NAME, "DEMO - Gestao de Certificados"),
            x509.NameAttribute(NameOID.COMMON_NAME, TEST_CA_NAME),
        ]
    )
    now = datetime.now(timezone.utc)
    cert = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(days=5 * 365))
        .not_valid_after(now + timedelta(days=10 * 365))
        .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
        .sign(key, hashes.SHA256())
    )
    return key, cert


def _der_octet_string(value: bytes) -> bytes:
    if len(value) >= 128:
        raise ValueError("Valor muito longo para este codificador simples.")
    return b"\x04" + bytes([len(value)]) + value


def build_pfx(
    cnpj: str,
    company_name: str,
    valid_from: datetime,
    valid_to: datetime,
    password: str = "123456",
    key_size: int = 2048,
) -> bytes:
    """Gera um .pfx real (e-CNPJ A1 de teste) assinado por uma AC de demonstração.

    O CNPJ é gravado tanto no CN ("RAZAO SOCIAL:CNPJ") quanto no SubjectAltName
    (otherName 2.16.76.1.3.3), como nos certificados ICP-Brasil.
    """
    if valid_from.tzinfo is None:
        valid_from = valid_from.replace(tzinfo=timezone.utc)
    if valid_to.tzinfo is None:
        valid_to = valid_to.replace(tzinfo=timezone.utc)

    ca_key, ca_cert = _test_ca(key_size)
    key = rsa.generate_private_key(public_exponent=65537, key_size=key_size)
    cnpj = only_digits(cnpj)
    subject = x509.Name(
        [
            x509.NameAttribute(NameOID.COUNTRY_NAME, "BR"),
            x509.NameAttribute(NameOID.ORGANIZATION_NAME, "ICP-Brasil (SIMULADO)"),
            x509.NameAttribute(NameOID.ORGANIZATIONAL_UNIT_NAME, "Certificado PJ A1"),
            x509.NameAttribute(NameOID.COMMON_NAME, f"{company_name.upper()}:{cnpj}"),
        ]
    )
    cert = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(ca_cert.subject)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(valid_from)
        .not_valid_after(valid_to)
        .add_extension(
            x509.SubjectAlternativeName(
                [x509.OtherName(CNPJ_OID, _der_octet_string(cnpj.encode("ascii")))]
            ),
            critical=False,
        )
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
        .sign(ca_key, hashes.SHA256())
    )
    return pkcs12.serialize_key_and_certificates(
        name=company_name.encode("utf-8"),
        key=key,
        cert=cert,
        cas=[ca_cert],
        encryption_algorithm=serialization.BestAvailableEncryption(password.encode("utf-8")),
    )
