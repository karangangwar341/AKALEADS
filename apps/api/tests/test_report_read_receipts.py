from __future__ import annotations

import os
import tempfile
from uuid import uuid4

_tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
_tmp.close()
os.environ["DATABASE_URL"] = f"sqlite:///{_tmp.name}"
os.environ["AUTO_SEED"] = "true"

from fastapi.testclient import TestClient  # noqa: E402

from config import get_settings  # noqa: E402
from database.models import (  # noqa: E402
    Approval,
    Conversation,
    EmailEvent,
    Lead,
    Message,
    WebsiteAudit,
)
from database.session import SessionLocal  # noqa: E402
from main import app  # noqa: E402
from security.share_links import create_short_audit_share_link  # noqa: E402


def _auth_headers(client: TestClient) -> dict[str, str]:
    s = get_settings()
    r = client.post(
        "/api/v1/auth/login",
        json={"email": s.seed_admin_email, "password": s.seed_admin_password},
    )
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['data']['access_token']}"}


def test_opening_shared_audit_marks_inbox_and_approval_as_read():
    with TestClient(app) as client:
        headers = _auth_headers(client)
        with SessionLocal() as db:
            lead = Lead(
                business_name="Read Receipt School",
                normalized_name=f"read receipt school {uuid4().hex[:6]}",
                specialty="school",
                city="Lucknow",
                email="principal@readreceipt.example",
                status="contacted",
            )
            db.add(lead)
            db.flush()

            audit = WebsiteAudit(
                lead_id=lead.id,
                target_url="https://readreceipt.example",
                status="completed",
                overall_score=62.0,
            )
            db.add(audit)
            db.flush()

            token, _ = create_short_audit_share_link(
                db, audit_id=audit.id, business_name=lead.business_name, ttl_days=7, created_by="test@local"
            )

            appr = Approval(
                lead_id=lead.id,
                recipient_email=lead.email,
                subject="SkoolConnect Pilot Proposal",
                body="Hello Principal, please review our audit link.",
                content_hash="a" * 64,
                status="approved",
            )
            db.add(appr)
            db.flush()

            conv = Conversation(
                lead_id=lead.id,
                subject="SkoolConnect Pilot Proposal",
                status="open",
            )
            db.add(conv)
            db.flush()

            out_msg = Message(
                conversation_id=conv.id,
                approval_id=appr.id,
                direction="outbound",
                sender="outreach@mail.akainnovations.com",
                recipient=lead.email,
                subject=conv.subject,
                body="Hello Principal, please review our audit link.",
                status="sent",
            )
            db.add(out_msg)
            db.commit()

            appr_id = str(appr.id)
            conv_id = str(conv.id)
            msg_id = out_msg.id

        # Before open: unread
        before_appr = client.get(f"/api/v1/approvals/{appr_id}", headers=headers).json()["data"]
        assert before_appr["report_opened"] is False
        assert before_appr["viewed_no_reply"] is False

        # Internal logged-in viewer OR ?preview=1 must NOT count as a prospect view or mark read
        own_view = client.get(f"/api/v1/public/audits/{token}", headers=headers)
        assert own_view.status_code == 200 and own_view.json()["data"]["is_internal_preview"] is True
        preview_view = client.get(f"/api/v1/public/audits/{token}?preview=1")
        assert preview_view.status_code == 200 and preview_view.json()["data"]["is_internal_preview"] is True
        still_unread = client.get(f"/api/v1/approvals/{appr_id}", headers=headers).json()["data"]
        assert still_unread["report_opened"] is False
        assert still_unread["report_view_count"] == 0

        # Prospect opens the shared audit link (fresh client with NO admin cookie or Bearer token)
        with TestClient(app) as ext_client:
            pub = ext_client.get(f"/api/v1/public/audits/{token}")
            assert pub.status_code == 200, pub.text
            assert pub.json()["data"]["is_internal_preview"] is False

        # After open: Approval & Inbox mark read / viewed_no_reply=True
        after_appr = client.get(f"/api/v1/approvals/{appr_id}", headers=headers).json()["data"]
        assert after_appr["report_opened"] is True
        assert after_appr["report_view_count"] == 1
        assert after_appr["has_replied"] is False
        assert after_appr["viewed_no_reply"] is True

        conv_list = client.get("/api/v1/conversations?limit=50", headers=headers).json()["data"]
        match = next(c for c in conv_list if c["id"] == conv_id)
        assert match["report_opened"] is True
        assert match["viewed_no_reply"] is True

        conv_detail = client.get(f"/api/v1/conversations/{conv_id}", headers=headers).json()["data"]
        out_item = next(m for m in conv_detail["messages"] if m["id"] == str(msg_id))
        assert out_item["read_status"] == "read"
        assert out_item["report_opened"] is True
        assert out_item["status"] == "sent"  # preserved for campaign daily-limit counting!

        with SessionLocal() as db:
            ev = db.query(EmailEvent).filter(
                EmailEvent.message_id == msg_id, EmailEvent.event_type == "report_opened"
            ).first()
            assert ev is not None

            # Once prospect replies, viewed_no_reply becomes False while report_opened stays True
            db.add(Message(
                conversation_id=conv_detail["id"] if isinstance(conv_detail["id"], type(msg_id)) else __import__("uuid").UUID(conv_id),
                direction="inbound",
                sender="principal@readreceipt.example",
                recipient="outreach@mail.akainnovations.com",
                subject="Re: SkoolConnect Pilot Proposal",
                body="Thanks, let's talk next week!",
                status="delivered",
            ))
            db.commit()

        after_reply = client.get(f"/api/v1/conversations/{conv_id}", headers=headers).json()["data"]
        assert after_reply["report_opened"] is True
        assert after_reply["has_replied"] is True
        assert after_reply["viewed_no_reply"] is False
