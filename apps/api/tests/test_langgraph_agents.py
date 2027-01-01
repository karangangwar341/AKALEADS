from __future__ import annotations

import asyncio
import sys
from pathlib import Path

from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "apps" / "api" / "src"))

from ai.graphs.prospect_pipeline import run_prospect_pipeline
from database.models import AgentRun, AgentStep, Conversation, Lead, Message
from database.session import SessionLocal
from main import app


def _login_headers(client: TestClient) -> dict[str, str]:
    r = client.post(
        "/api/v1/auth/login",
        json={"email": "admin@akainnovations.in", "password": "AdminChangeMe123!"},
    )
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['data']['access_token']}"}


def test_langgraph_topology_endpoint():
    with TestClient(app) as client:
        headers = _login_headers(client)
        r = client.get("/api/v1/agents/graph", headers=headers)
        assert r.status_code == 200, r.text
        data = r.json()["data"]
        assert data["engine"] == "langgraph"
        nodes = set(data["nodes"])
        assert {
            "validate_url_ssrf",
            "crawl_and_audit_website",
            "reuse_existing_audit",
            "summarize_research",
            "draft_evidence_outreach",
            "create_approval_record",
            "human_approval_gate",
            "finalize_after_review",
            "complete_without_approval",
        }.issubset(nodes)
        assert any(e["conditional"] for e in data["edges"])


def test_langgraph_interrupt_and_resume_on_human_approval():
    with TestClient(app) as client:
        headers = _login_headers(client)
        with SessionLocal() as db:
            lead = Lead(
                business_name="LangGraph Smile Clinic",
                normalized_name="langgraph smile clinic",
                specialty="dental",
                city="Lucknow",
                email="lgsmile@aka-test.in",
                status="discovered",
            )
            db.add(lead)
            db.commit()
            lead_id = lead.id

            result = asyncio.run(
                run_prospect_pipeline(db, lead_id=lead_id, skip_live_crawl=True)
            )

        assert result["graph_engine"] == "langgraph"
        assert result["interrupted"] is True
        assert result["status"] == "waiting_approval"
        assert result["approval_id"] is not None
        run_id = result["run_id"]
        approval_id = result["approval_id"]

        # Human approves in Approval Center -> resumes the paused LangGraph thread!
        appr_res = client.post(
            f"/api/v1/approvals/{approval_id}/approve",
            headers=headers,
            json={"note": "Verified & approved"},
        )
        assert appr_res.status_code == 200, appr_res.text
        resume = appr_res.json()["data"].get("langgraph_resume")
        assert resume is not None
        assert resume["resumed"] is True
        assert resume["status"] == "completed"

        with SessionLocal() as db:
            run = db.get(AgentRun, run_id if not isinstance(run_id, str) else __import__("uuid").UUID(run_id))
            assert run.status == "completed"
            assert run.output_summary.get("resumed_via_langgraph") is True
            step_names = {s.node_name for s in db.query(AgentStep).filter(AgentStep.run_id == run.id).all()}
            assert "create_approval_record" in step_names
            assert "finalize_after_review" in step_names


def test_langgraph_conditional_skip_when_suppressed():
    with SessionLocal() as db:
        lead = Lead(
            business_name="LangGraph Suppressed Clinic",
            normalized_name="langgraph suppressed clinic",
            specialty="dermatology",
            city="Lucknow",
            email="lgsupp@aka-test.in",
            status="suppressed",
        )
        db.add(lead)
        db.commit()
        result = asyncio.run(run_prospect_pipeline(db, lead_id=lead.id, skip_live_crawl=True))

    assert result["graph_engine"] == "langgraph"
    assert result["interrupted"] is False
    assert result["approval_id"] is None
    assert result["status"] == "completed"


def test_market_researcher_langgraph_agent():
    with TestClient(app) as client:
        headers = _login_headers(client)
        r = client.post(
            "/api/v1/ai/market-research",
            headers=headers,
            json={"prompt": "Find dermatology and dental clinics in Kanpur needing modern websites"},
        )
        assert r.status_code == 200, r.text
        data = r.json()["data"]
        assert data["graph_nodes"] == ["extract_hints", "synthesize_icp_plan"]
        plan = data["plan"]
        assert "Kanpur" in plan["cities"]
        assert "dermatology" in plan["specialties"]
        assert len(plan["search_queries"]) >= 1


def test_sales_qualifier_agent_commercial_vs_optout():
    with TestClient(app) as client:
        headers = _login_headers(client)
        with SessionLocal() as db:
            l1 = Lead(business_name="Hot Prospect Clinic", normalized_name="hot prospect clinic", specialty="dermatology", city="Lucknow", email="hot@aka-test.in", status="engaged")
            l2 = Lead(business_name="Cold Optout Clinic", normalized_name="cold optout clinic", specialty="dental", city="Lucknow", email="cold@aka-test.in", status="engaged")
            db.add_all([l1, l2])
            db.flush()
            c1 = Conversation(lead_id=l1.id, subject="Website redesign", status="open")
            c2 = Conversation(lead_id=l2.id, subject="Website note", status="open")
            db.add_all([c1, c2])
            db.flush()
            db.add(Message(conversation_id=c1.id, direction="inbound", sender="hot@aka-test.in", recipient="outreach@akainnovations.in", subject="Re: Website", body="Hi, I am Dr. Verma. We have a budget of ₹60,000 and want to schedule a call this week to discuss pricing.", status="received"))
            db.add(Message(conversation_id=c2.id, direction="inbound", sender="cold@aka-test.in", recipient="outreach@akainnovations.in", subject="Re: Website", body="Not interested, please unsubscribe me.", status="received"))
            db.commit()
            c1_id, c2_id = str(c1.id), str(c2.id)

        r1 = client.post(f"/api/v1/conversations/{c1_id}/qualify", headers=headers)
        assert r1.status_code == 200, r1.text
        q1 = r1.json()["data"]["qualification"]
        assert q1["create_opportunity"] is True
        assert q1["ready_for_meeting"] is True
        assert q1["qualification_score"] >= 55

        r2 = client.post(f"/api/v1/conversations/{c2_id}/qualify", headers=headers)
        assert r2.status_code == 200, r2.text
        q2 = r2.json()["data"]["qualification"]
        assert q2["create_opportunity"] is False
        assert q2["qualification_score"] == 0
