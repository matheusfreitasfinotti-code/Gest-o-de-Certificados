"""Geração de alertas, marcos e idempotência no mesmo dia."""
from datetime import timedelta

from sqlalchemy import select

from app.cert_utils import CertificateData, make_cnpj
from app.database import utcnow
from app.models import EXPIRED, EXPIRING_SOON, VALID, AlertLog, Certificate, Client
from app.services import alert_type_for, compute_status, days_remaining, run_daily_check


def _client_with_cert(db, days_to_expire: float, base="556667770001"):
    now = utcnow()
    client = Client(name=f"Cliente {base}", cnpj=make_cnpj(base), email="a@b.com")
    db.add(client)
    db.commit()
    valid_to = now + timedelta(days=days_to_expire)
    cert = Certificate(
        client_id=client.id,
        cnpj_extracted=client.cnpj,
        serial_number="ABC",
        issuer="CN=Teste",
        valid_from=valid_to - timedelta(days=365),
        valid_to=valid_to,
        status=compute_status(valid_to - timedelta(days=365), valid_to, now),
    )
    db.add(cert)
    db.commit()
    return client, cert


def _alerts(db):
    return db.scalars(select(AlertLog).order_by(AlertLog.id)).all()


def test_status_and_milestones():
    now = utcnow()
    assert compute_status(now - timedelta(days=1), now + timedelta(days=180), now) == VALID
    assert compute_status(now - timedelta(days=1), now + timedelta(days=5), now) == EXPIRING_SOON
    assert compute_status(now - timedelta(days=400), now - timedelta(days=3), now) == EXPIRED
    assert days_remaining(now + timedelta(days=5), now) == 5
    assert days_remaining(now - timedelta(days=3), now) == -3
    assert alert_type_for(40) is None
    assert alert_type_for(30) == "D_30"
    assert alert_type_for(20) == "D_30"
    assert alert_type_for(15) == "D_15"
    assert alert_type_for(5) == "D_7"
    assert alert_type_for(3) == "D_3"
    assert alert_type_for(1) == "D_1"


def test_alert_generated_for_expiring_certificate(db):
    _client_with_cert(db, 5)
    result = run_daily_check(db)
    assert result["alerts_created"] == 1
    alerts = _alerts(db)
    assert alerts[0].alert_type == "D_7"
    assert "vence em 5 dias" in alerts[0].message


def test_no_alert_for_far_expiration(db):
    _client_with_cert(db, 180)
    assert run_daily_check(db)["alerts_created"] == 0


def test_alerts_are_idempotent_same_day(db):
    _client_with_cert(db, 5, "111111110001")
    _client_with_cert(db, -3, "222222220001")
    first = run_daily_check(db)
    second = run_daily_check(db)
    third = run_daily_check(db)
    assert first["alerts_created"] == 2
    assert second["alerts_created"] == 0
    assert third["alerts_created"] == 0
    assert sorted(a.alert_type for a in _alerts(db)) == ["D_7", "EXPIRED"]


def test_expired_reminder_repeats_next_day_but_milestone_does_not(db):
    _, cert = _client_with_cert(db, -3)
    now = utcnow()
    assert run_daily_check(db, now=now)["alerts_created"] == 1
    assert run_daily_check(db, now=now + timedelta(hours=1))["alerts_created"] in (0, 1)
    # No dia seguinte, o lembrete de VENCIDO é enviado de novo (1x por dia).
    tomorrow = now + timedelta(days=1)
    run_daily_check(db, now=tomorrow)
    assert run_daily_check(db, now=tomorrow)["alerts_created"] == 0
    days = {a.sent_at.date() for a in _alerts(db) if a.certificate_id == cert.id}
    assert len(days) >= 2


def test_milestones_progress_over_time(db):
    _, cert = _client_with_cert(db, 20)
    now = utcnow()
    types = []
    for offset in range(0, 25):  # simula 25 dias de job diário
        run_daily_check(db, now=now + timedelta(days=offset))
        run_daily_check(db, now=now + timedelta(days=offset, hours=2))  # 2ª execução no dia
    types = [a.alert_type for a in _alerts(db) if a.certificate_id == cert.id]
    assert types[:5] == ["D_30", "D_15", "D_7", "D_3", "D_1"]
    # Cada marco apenas uma vez
    for t in ("D_30", "D_15", "D_7", "D_3", "D_1"):
        assert types.count(t) == 1
    assert "EXPIRED" in types


def test_status_is_updated_by_job(db):
    _, cert = _client_with_cert(db, 2)
    assert cert.status == EXPIRING_SOON
    run_daily_check(db, now=utcnow() + timedelta(days=3))
    db.refresh(cert)
    assert cert.status == EXPIRED


def test_days_remaining_ignores_milliseconds():
    now = utcnow()
    assert days_remaining(now - timedelta(days=3, milliseconds=50), now) == -3
    assert days_remaining(now + timedelta(days=5) - timedelta(milliseconds=50), now) == 5
    assert days_remaining(now - timedelta(hours=2), now) == 0
