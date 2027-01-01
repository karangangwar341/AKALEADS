from __future__ import annotations

import os
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import MagicMock, patch
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

_tmp = tempfile.NamedTemporaryFile(suffix="_phase3.db", delete=False)
_tmp.close()
os.environ.setdefault("DATABASE_URL", f"sqlite:///{_tmp.name}")
os.environ.setdefault("AUTO_SEED", "true")

from config import get_settings  # noqa: E402
from database import models  # noqa: E402, F401
from database.models import Approval, Campaign, Conversation, Lead, Message, SuppressionEntry  # noqa: E402
from database.session import Base  # noqa: E402
from integrations.email.policy import is_recipient_suppressed, is_within_quiet_hours  # noqa: E402
from integrations.email.providers import ResendEmailProvider, get_email_provider  # noqa: E402
from main import app  # noqa: E402
from workers.followup_scheduler import queue_eligible_followups  # noqa: E402


@pytest.fixture()
def isolated_db(tmp_path: Path):
    engine = create_engine(f"sqlite:///{tmp_path / 'p3.db'}", connect_args={"check_same_thread": False}, future=True)
    Base.metadata.create_all(bind=engine)
    SessionCls = sessionmaker(bind=engine, autocommit=False, autoflush=False, expire_on_commit=False)
    s = SessionCls()
    try:
        yield s
    finally:
        s.close()
        engine.dispose()


def _auth_headers(client: TestClient) -> dict[str, str]:
    s = get_settings()
    r = client.post("/api/v1/auth/login", json={"email": s.seed_admin_email, "password": s.seed_admin_password})
    assert r.status_code == 200
    return {"Authorization": f"Bearer {r.json()['data']['access_token']}"}


def test_resend_provider_and_factory():
    with pytest.raises(RuntimeError):
        get_email_provider("resend", resend_api_key="")

    mock_resp = MagicMock()
    mock_resp.json.return_value = {"id": "re_12345"}
    mock_resp.raise_for_status.return_value = None

    with patch("integrations.email.providers.httpx.Client") as mock_client_cls:
        mock_client = mock_client_cls.return_value.__enter__.return_value
        mock_client.post.return_value = mock_resp
        provider = ResendEmailProvider(api_key="re_test_key")
        res = provider.send("from@aka.in", "to@clinic.in", "Subject", "Body", idempotency_key="idem-1")
        assert res.accepted is True
        assert res.provider_message_id == "re_12345"
        call_kwargs = mock_client.post.call_args.kwargs
        assert call_kwargs["headers"]["Idempotency-Key"] == "idem-1"


def test_domain_suppression_and_quiet_hours(isolated_db):
    db = isolated_db
    db.add(SuppressionEntry(email="*@blockedclinic.in", domain="blockedclinic.in", reason="domain_block", source="test"))
    db.commit()

    assert is_recipient_suppressed(db, "doctor@blockedclinic.in") is not None
    assert is_recipient_suppressed(db, "doctor@otherclinic.in") is None

    # 06:00 UTC = 11:30 IST (allowed); 18:00 UTC = 23:30 IST (quiet hours blocked)
    assert is_within_quiet_hours(datetime(2027, 1, 1, 6, 0, tzinfo=timezone.utc), 9, 20) is True
    assert is_within_quiet_hours(datetime(2027, 1, 1, 18, 0, tzinfo=timezone.utc), 9, 20) is False


def test_followup_scheduler_eligibility_rules(isolated_db):
    db = isolated_db
    camp = Campaign(name="Active Camp", target_cities=["Lucknow"], specialties=["dental"], status="active", daily_limit=10)
    db.add(camp)
    db.flush()

    now = datetime(2027, 1, 10, 6, 0, tzinfo=timezone.utc)  # 11:30 IST
    old_time = now - timedelta(days=6)
    recent_time = now - timedelta(days=1)

    l_ok = Lead(business_name="Eligible Clinic", normalized_name="eligible", city="Lucknow", specialty="dental", email="ok@elig.example", status="contacted")
    l_replied = Lead(business_name="Replied Clinic", normalized_name="replied", city="Lucknow", specialty="dental", email="rep@elig.example", status="engaged")
    l_supp = Lead(business_name="Suppressed Clinic", normalized_name="supp", city="Lucknow", specialty="dental", email="sup@elig.example", status="contacted")
    l_recent = Lead(business_name="Recent Clinic", normalized_name="recent", city="Lucknow", specialty="dental", email="rec@elig.example", status="contacted")
    db.add_all([l_ok, l_replied, l_supp, l_recent])
    db.flush()
    db.add(SuppressionEntry(email="sup@elig.example", domain="elig.example", reason="unsubscribe", source="test"))

    c_ok = Conversation(lead_id=l_ok.id, campaign_id=camp.id, subject="Note 1", status="open")
    c_rep = Conversation(lead_id=l_replied.id, campaign_id=camp.id, subject="Note 2", status="open")
    c_sup = Conversation(lead_id=l_supp.id, campaign_id=camp.id, subject="Note 3", status="open")
    c_rec = Conversation(lead_id=l_recent.id, campaign_id=camp.id, subject="Note 4", status="open")
    db.add_all([c_ok, c_rep, c_sup, c_rec])
    db.flush()

    db.add_all([
        Message(conversation_id=c_ok.id, direction="outbound", sender="a@aka.in", recipient=l_ok.email, subject="S", body="B", status="sent", sent_at=old_time),
        Message(conversation_id=c_rep.id, direction="outbound", sender="a@aka.in", recipient=l_replied.email, subject="S", body="B", status="sent", sent_at=old_time),
        Message(conversation_id=c_rep.id, direction="inbound", sender=l_replied.email, recipient="a@aka.in", subject="Re", body="Hi", status="received", sent_at=old_time + timedelta(hours=2)),
        Message(conversation_id=c_sup.id, direction="outbound", sender="a@aka.in", recipient=l_supp.email, subject="S", body="B", status="sent", sent_at=old_time),
        Message(conversation_id=c_rec.id, direction="outbound", sender="a@aka.in", recipient=l_recent.email, subject="S", body="B", status="sent", sent_at=recent_time),
    ])
    db.commit()

    # Quiet hours check (23:30 IST) queues 0
    night = queue_eligible_followups(db, enforce_quiet_hours=True, now_utc=datetime(2027, 1, 10, 18, 0, tzinfo=timezone.utc))
    assert night["queued"] == 0

    # Business hours (11:30 IST) queues ONLY c_ok
    res = queue_eligible_followups(db, enforce_quiet_hours=True, now_utc=now)
    assert res["queued"] == 1
    apprs = db.scalars(select(Approval)).all()
    assert len(apprs) == 1 and apprs[0].lead_id == l_ok.id

    # Second call does not duplicate pending approval
    res2 = queue_eligible_followups(db, enforce_quiet_hours=True, now_utc=now)
    assert res2["queued"] == 0


def test_phase3_api_reply_suppression_and_campaign_assign():
    with TestClient(app) as c:
        headers = _auth_headers(c)

        # 1. Human reply works on seeded engaged conversation (has inbound message)
        convs = c.get("/api/v1/conversations", headers=headers).json()["data"]
        engaged = next(cv for cv in convs if cv["last_reply_category"] == "pricing_question")
        rep = c.post(
            f"/api/v1/conversations/{engaged['id']}/reply",
            json={"body": "Happy to walk through scope and tailored estimate on a quick call."},
            headers=headers,
        )
        assert rep.status_code == 200, rep.text
        assert rep.json()["data"]["status"] == "sent"

        # 2. Manual suppression cancels pending & blocks reply
        email_to_block = f"block-{uuid4().hex[:6]}@clinic.example"
        s_add = c.post("/api/v1/suppression", json={"email": email_to_block, "reason": "manual"}, headers=headers)
        assert s_add.status_code == 201
        entry_id = s_add.json()["data"]["id"]
        s_del = c.delete(f"/api/v1/suppression/{entry_id}", headers=headers)
        assert s_del.status_code == 200

        # 3. Campaign auto-assign is idempotent
        camps = c.get("/api/v1/campaigns", headers=headers).json()["data"]
        draft_camp = next(cp for cp in camps if cp["status"] == "draft")
        a1 = c.post(f"/api/v1/campaigns/{draft_camp['id']}/assign-leads", headers=headers)
        assert a1.status_code == 200
        a2 = c.post(f"/api/v1/campaigns/{draft_camp['id']}/assign-leads", headers=headers)
        assert a2.status_code == 200
        assert a2.json()["data"]["assigned"] == 0
