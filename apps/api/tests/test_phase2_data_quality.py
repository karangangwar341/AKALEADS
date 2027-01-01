from __future__ import annotations

from uuid import uuid4

from fastapi.testclient import TestClient

from config import get_settings
from integrations.business_data.normalizer import clean_brand_name
from integrations.crawling.auditor import extract_decision_maker_hints
from main import app


def _headers(client: TestClient) -> dict[str, str]:
    s = get_settings()
    r = client.post(
        "/api/v1/auth/login",
        json={"email": s.seed_admin_email, "password": s.seed_admin_password},
        headers={"X-Forwarded-For": f"10.66.{uuid4().int % 250}.{uuid4().int % 250}"},
    )
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['data']['access_token']}"}


def test_clean_brand_name_and_decision_maker_hints():
    assert clean_brand_name("Best Dermatologist in Lucknow | Dr Asma", "https://www.thevelvetskincentre.com", "Lucknow") == "Thevelvetskincentre"
    assert clean_brand_name("Dermatologist in Lucknow", "https://www.drdaminiskinclinic.com", "Lucknow") == "Drdaminiskinclinic"
    assert clean_brand_name("Amber Skin & Hair Clinic in Gomti Nagar, Lucknow", "https://ambercosmetology.com", "Lucknow") == "Amber Skin & Hair Clinic"

    html = (
        "<html><body><p>Led by Dr. Asma Parveen and Founder: Rajesh Kumar. "
        "Principal: Anita Verma oversees academics.</p></body></html>"
    )
    hints = extract_decision_maker_hints(html)
    names = [h["full_name"] for h in hints]
    assert any("Asma Parveen" in n for n in names)
    assert any("Rajesh Kumar" in n for n in names)
    assert any("Anita Verma" in n for n in names)


def test_duplicate_detection_and_merge():
    with TestClient(app) as client:
        headers = _headers(client)
        phone = f"+91-9839{uuid4().int % 900000 + 100000}"

        l1 = client.post(
            "/api/v1/leads",
            headers=headers,
            json={"business_name": f"Merge Alpha {uuid4().hex[:4]}", "city": "Lucknow", "phone": phone},
        )
        assert l1.status_code == 201
        id1 = l1.json()["data"]["id"]

        # Create a second lead with same phone by bypassing domain/name collision
        l2 = client.post(
            "/api/v1/leads",
            headers=headers,
            json={"business_name": f"Merge Beta {uuid4().hex[:4]}", "city": "Kanpur", "phone": phone, "email": f"keep-{uuid4().hex[:4]}@merge.example.org"},
        )
        assert l2.status_code == 201
        id2 = l2.json()["data"]["id"]

        dups = client.get("/api/v1/leads/duplicates", headers=headers)
        assert dups.status_code == 200
        assert any({x["id"] for x in g["leads"]} == {id1, id2} for g in dups.json()["data"])

        merged = client.post("/api/v1/leads/merge", headers=headers, json={"keep_id": id1, "merge_id": id2})
        assert merged.status_code == 200, merged.text

        kept = client.get(f"/api/v1/leads/{id1}", headers=headers)
        assert kept.status_code == 200
        assert kept.json()["data"]["email"].endswith("@merge.example.org")
