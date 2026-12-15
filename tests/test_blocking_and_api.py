"""Seed automático, bloqueio cirúrgico (HTTP 423), upload/renovação e auditoria."""
from datetime import timedelta

from app.cert_utils import build_pfx
from app.database import utcnow
from app.demo_data import FOREIGN_CNPJ


def _emit(api, client_id):
    return api.post("/api/operations/emit-invoice", json={"client_id": client_id, "amount": 100})


def _pfx(cnpj, days_to_expire, password="123456"):
    now = utcnow()
    return build_pfx(cnpj, "Empresa", now - timedelta(days=1), now + timedelta(days=days_to_expire),
                     password, key_size=1024)


def test_seed_creates_four_scenarios(api):
    summary = api.get("/api/summary").json()
    assert summary == {"VALID": 1, "EXPIRING_SOON": 1, "EXPIRED": 1, "INVALID": 0,
                       "NO_CERTIFICATE": 1, "TOTAL": 4}
    alerts = api.get("/api/alerts").json()
    assert {a["alert_type"] for a in alerts} == {"D_7", "EXPIRED"}  # gerados na subida
    info = api.get("/api/info").json()
    assert info["sample_password"] == "123456"
    assert len(info["sample_certs"]) >= 2


def test_expired_certificate_blocks_with_423(api, client_by_name):
    clinica = client_by_name("Clínica")
    r = _emit(api, clinica["id"])
    assert r.status_code == 423
    body = r.json()
    assert body["code"] == "CERTIFICATE_EXPIRED"
    assert body["valid_to"]
    assert "venceu" in body["message"]
    assert body["how_to_fix"]


def test_missing_certificate_blocks_with_423(api, client_by_name):
    mercadinho = client_by_name("Mercadinho")
    r = _emit(api, mercadinho["id"])
    assert r.status_code == 423
    assert r.json()["code"] == "CERTIFICATE_MISSING"


def test_valid_and_expiring_are_allowed(api, client_by_name):
    r = _emit(api, client_by_name("Padaria")["id"])
    assert r.status_code == 200
    assert r.json()["status"] == "APPROVED"
    assert "warning" not in r.json()

    r = _emit(api, client_by_name("Auto Peças")["id"])
    assert r.status_code == 200
    assert r.json()["certificate_status"] == "EXPIRING_SOON"
    assert "warning" in r.json()


def test_surgical_block_keeps_basic_functions(api, client_by_name):
    clinica = client_by_name("Clínica")
    # Operações fiscais: bloqueadas
    assert _emit(api, clinica["id"]).status_code == 423
    assert api.post("/api/operations/consult-fiscal", json={"client_id": clinica["id"]}).status_code == 423
    # Funções básicas: liberadas
    assert api.post("/api/operations/basic-report", json={"client_id": clinica["id"]}).status_code == 200
    assert api.get(f"/api/clients/{clinica['id']}").status_code == 200
    assert api.get("/api/alerts").status_code == 200


def test_audit_records_blocks_and_approvals(api, client_by_name):
    _emit(api, client_by_name("Clínica")["id"])
    _emit(api, client_by_name("Padaria")["id"])
    audit = [e for e in api.get("/api/audit").json() if e["action"] == "EMIT_INVOICE"]
    assert any(not e["allowed"] and "vencido" in e["reason"] for e in audit)
    assert any(e["allowed"] for e in audit)


def test_upload_renewal_unblocks_immediately(api, client_by_name):
    clinica = client_by_name("Clínica")
    assert _emit(api, clinica["id"]).status_code == 423

    r = api.post(
        "/api/certificates/upload",
        data={"client_id": clinica["id"], "password": "123456"},
        files={"file": ("novo.pfx", _pfx(clinica["cnpj"], 365), "application/x-pkcs12")},
    )
    assert r.status_code == 200, r.text
    assert r.json()["client"]["status"] == "VALID"
    assert _emit(api, clinica["id"]).status_code == 200


def test_upload_sample_file_from_folder(api, client_by_name):
    """Usa o arquivo gerado automaticamente em sample_certs/ (fluxo real do usuário)."""
    mercadinho = client_by_name("Mercadinho")
    info = api.get("/api/info").json()
    name = next(s["file"] for s in info["sample_certs"] if s["file"].startswith("04_"))
    content = api.get(f"/api/sample-certs/{name}").content
    r = api.post(
        "/api/certificates/upload",
        data={"client_id": mercadinho["id"], "password": "123456"},
        files={"file": (name, content, "application/x-pkcs12")},
    )
    assert r.status_code == 200, r.text
    assert _emit(api, mercadinho["id"]).status_code == 200


def test_upload_expired_certificate_blocks_and_alerts(api, client_by_name):
    padaria = client_by_name("Padaria")
    now = utcnow()
    pfx = build_pfx(padaria["cnpj"], "Padaria", now - timedelta(days=400), now - timedelta(days=10),
                    "123456", key_size=1024)
    r = api.post("/api/certificates/upload", data={"client_id": padaria["id"], "password": "123456"},
                 files={"file": ("vencido.pfx", pfx, "application/x-pkcs12")})
    assert r.status_code == 200
    assert r.json()["client"]["status"] == "EXPIRED"
    assert r.json()["alerts_created"] == 1
    assert _emit(api, padaria["id"]).status_code == 423


def test_upload_rejects_cnpj_mismatch(api, client_by_name):
    padaria = client_by_name("Padaria")
    r = api.post("/api/certificates/upload", data={"client_id": padaria["id"], "password": "123456"},
                 files={"file": ("x.pfx", _pfx(FOREIGN_CNPJ, 365), "application/x-pkcs12")})
    assert r.status_code == 422
    assert r.json()["detail"]["code"] == "CNPJ_MISMATCH"
    # Certificado anterior continua vigente
    assert _emit(api, padaria["id"]).status_code == 200


def test_upload_rejects_wrong_password_and_extension(api, client_by_name):
    padaria = client_by_name("Padaria")
    r = api.post("/api/certificates/upload", data={"client_id": padaria["id"], "password": "errada"},
                 files={"file": ("x.pfx", _pfx(padaria["cnpj"], 365), "application/x-pkcs12")})
    assert r.status_code == 400
    r = api.post("/api/certificates/upload", data={"client_id": padaria["id"], "password": "123456"},
                 files={"file": ("x.txt", b"abc", "text/plain")})
    assert r.status_code == 400


def test_create_client_validates_cnpj(api):
    r = api.post("/api/clients", json={"name": "Nova Empresa", "cnpj": "11.444.777/0001-62"})
    assert r.status_code == 422
    r = api.post("/api/clients", json={"name": "Nova Empresa", "cnpj": "11.444.777/0001-61",
                                       "email": "x@y.com"})
    assert r.status_code == 201
    assert r.json()["status"] == "NO_CERTIFICATE"
    r = api.post("/api/clients", json={"name": "Duplicada", "cnpj": "11444777000161"})
    assert r.status_code == 409


def test_force_check_endpoint_is_idempotent(api):
    r1 = api.post("/api/jobs/run-daily-check").json()
    r2 = api.post("/api/jobs/run-daily-check").json()
    assert r1["alerts_created"] == 0  # já disparados na subida
    assert r2["alerts_created"] == 0
    assert r1["certificates_checked"] == 3


def test_frontend_is_served(api):
    r = api.get("/")
    assert r.status_code == 200
    assert "Gestão de Certificados" in r.text
    assert api.get("/static/app.js").status_code == 200
