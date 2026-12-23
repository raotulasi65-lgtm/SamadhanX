"""
Comprehensive integration & workflow tests for SAMADHANX.
Covers all 22 required test scenarios using an isolated temporary SQLite database.
"""
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

# Configure isolated test DB BEFORE importing app modules
_TMP_DIR = tempfile.TemporaryDirectory()
os.environ["DATABASE_URL"] = f"sqlite:///{(Path(_TMP_DIR.name) / 'test_samadhanx.db').as_posix()}"
os.environ["AI_AUTO_DOWNLOAD_MODEL"] = "false"  # Fast deterministic tests; validates fallback disclosure too
os.environ["AI_PRELOAD_ON_STARTUP"] = "false"
os.environ["UPLOAD_DIR"] = str(Path(_TMP_DIR.name) / "uploads")

import pytest
from fastapi.testclient import TestClient

from backend.database import Base, SessionLocal, engine
from backend.main import app
from scripts.seed_db import seed


@pytest.fixture(scope="module")
def client():
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    seed()
    with TestClient(app) as c:
        yield c


def _login(client: TestClient, email: str, password: str) -> dict:
    resp = client.post("/api/auth/login", json={"identifier": email, "password": password})
    assert resp.status_code == 200, resp.text
    token = resp.json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


def test_01_public_pages_and_health(client):
    assert client.get("/health").status_code == 200
    for route in ["/", "/about", "/how-it-works", "/track", "/contact", "/login", "/register"]:
        assert client.get(route).status_code == 200, f"Failed route {route}"


def test_02_unauthorized_api_blocked(client):
    assert client.get("/api/complaints").status_code == 401
    assert client.get("/api/admin/departments").status_code == 401
    assert client.get("/api/analytics/admin").status_code == 401


def test_03_citizen_registration_and_login(client):
    regions = client.get("/api/public/regions").json()
    assert len(regions) >= 1
    reg_resp = client.post("/api/auth/register", json={
        "full_name": "Test Citizen New",
        "email": "new.citizen@samadhanx.demo",
        "mobile": "9999900001",
        "password": "Password@123",
        "confirm_password": "Password@123",
        "region_id": regions[0]["id"],
        "preferred_language": "te",
        "consent_accepted": True,
    })
    assert reg_resp.status_code == 201, reg_resp.text
    assert reg_resp.json()["user"]["role"] == "citizen"

    headers = _login(client, "new.citizen@samadhanx.demo", "Password@123")
    assert client.get("/api/auth/me", headers=headers).status_code == 200


def test_04_multilingual_submissions_and_original_preservation(client):
    headers = _login(client, "citizen1@samadhanx.demo", "Citizen@123")
    regions = client.get("/api/public/regions").json()
    north = next(r for r in regions if r["code"] == "NORTH")

    # Telugu
    te_text = "మా వీధిలో రోడ్డు చాలా పాడైంది మరియు పెద్ద గుంతలు ఉన్నాయి. దయచేసి వెంటనే మరమ్మత్తు చేయండి."
    r_te = client.post("/api/complaints", headers=headers, json={
        "description": te_text,
        "region_id": north["id"],
        "location_text": "Ward 9 Cross",
    })
    assert r_te.status_code == 201, r_te.text
    d_te = r_te.json()
    assert d_te["original_description"] == te_text
    assert d_te["ai_analysis"]["detected_language"] == "te"
    assert d_te["ai_analysis"]["processing_mode"] in ("semantic_transformer", "tfidf_char_ngram_fallback")

    # Hindi
    hi_text = "हमारे क्षेत्र में पिछले कई दिनों से पीने का पानी नहीं आ रहा है और पाइप लाइन टूट गई है।"
    r_hi = client.post("/api/complaints", headers=headers, json={
        "description": hi_text,
        "region_id": north["id"],
        "location_text": "Ward 9 Lane 3",
    })
    assert r_hi.status_code == 201, r_hi.text
    d_hi = r_hi.json()
    assert d_hi["original_description"] == hi_text
    assert d_hi["ai_analysis"]["detected_language"] == "hi"

    # English
    en_text = "Streetlight pole near Ward 9 school is completely off and the road is very dark at night."
    r_en = client.post("/api/complaints", headers=headers, json={
        "description": en_text,
        "region_id": north["id"],
    })
    assert r_en.status_code == 201, r_en.text
    assert r_en.json()["original_description"] == en_text
    assert r_en.json()["ai_analysis"]["detected_language"] == "en"


def test_05_citizen_isolation_and_public_tracking_privacy(client):
    c1 = _login(client, "citizen1@samadhanx.demo", "Citizen@123")
    c2 = _login(client, "citizen2@samadhanx.demo", "Citizen@123")

    c1_list = client.get("/api/complaints", headers=c1).json()["items"]
    assert len(c1_list) >= 1
    target = c1_list[0]

    # Citizen 2 CANNOT access Citizen 1's complaint
    blocked = client.get(f"/api/complaints/{target['id']}", headers=c2)
    assert blocked.status_code == 403

    # Public tracking works WITHOUT exposing description or personal email
    pub = client.get(f"/api/public/track/{target['complaint_code']}")
    assert pub.status_code == 200
    body = pub.json()
    assert "original_description" not in body
    assert "citizen_email" not in body
    assert "citizen_name" not in body


def test_06_officer_region_isolation(client):
    off_roads = _login(client, "officer.roads@samadhanx.demo", "Officer@123")  # ROADS / NORTH
    off_water = _login(client, "officer.water@samadhanx.demo", "Officer@123")  # WATER / SOUTH

    water_items = client.get("/api/complaints", headers=off_water).json()["items"]
    assert len(water_items) >= 1
    south_water_id = water_items[0]["id"]

    # Roads North officer MUST be blocked from South Water complaint
    blocked = client.get(f"/api/complaints/{south_water_id}", headers=off_roads)
    assert blocked.status_code == 403

    # Officer cannot access admin APIs
    assert client.get("/api/admin/audit-logs", headers=off_roads).status_code == 403


def test_07_full_officer_resolution_quality_check_verify_and_reopen(client):
    c1 = _login(client, "citizen1@samadhanx.demo", "Citizen@123")
    off_roads = _login(client, "officer.roads@samadhanx.demo", "Officer@123")
    adm = _login(client, "admin@samadhanx.demo", "Admin@123")

    # Find an assigned NORTH ROADS complaint belonging to citizen1
    items = client.get("/api/complaints", headers=c1).json()["items"]
    comp = next(x for x in items if x["department_name"] and "Roads" in x["department_name"] and x["status"] != "Citizen-Verified Resolved")
    cid = comp["id"]
    code = comp["complaint_code"]

    # Officer updates status to In Progress
    st = client.post(f"/api/complaints/{cid}/status", headers=off_roads, json={
        "status": "In Progress",
        "note": "Inspection started by road maintenance crew.",
        "is_public": True,
    })
    assert st.status_code == 200
    assert st.json()["status"] == "In Progress"

    # Officer cannot directly set Citizen-Verified Resolved
    bad = client.post(f"/api/complaints/{cid}/status", headers=off_roads, json={
        "status": "Citizen-Verified Resolved",
        "note": "Trying to bypass citizen verification.",
    })
    assert bad.status_code == 400

    # Officer uploads evidence
    ev = client.post(
        f"/api/complaints/{cid}/evidence",
        headers=off_roads,
        files={"file": ("repair_note.txt", b"Field repair completed on site.", "text/plain")},
        data={"evidence_stage": "resolution"},
    )
    assert ev.status_code == 201

    # Officer submits deliberately poor generic resolution -> AI quality flag triggers
    res_bad = client.post(f"/api/complaints/{cid}/resolution", headers=off_roads, json={
        "explanation": "Resolved now done.",
    })
    assert res_bad.status_code == 200
    qc = res_bad.json()["latest_quality_check"]
    assert qc["is_flagged"] is True
    assert res_bad.json()["status"] == "Awaiting Citizen Verification"

    # Citizen rejects & reopens SAME complaint ID
    reopen = client.post(f"/api/complaints/{cid}/verify", headers=c1, json={
        "is_resolved": False,
        "reopen_reason": "The potholes are still open and unfilled after rain.",
    })
    assert reopen.status_code == 200
    assert reopen.json()["complaint_code"] == code
    assert reopen.json()["status"] == "Reopened"
    assert reopen.json()["reopen_count"] >= 1

    # Officer submits detailed relevant resolution
    res_good = client.post(f"/api/complaints/{cid}/resolution", headers=off_roads, json={
        "explanation": "Filled the damaged road potholes with compacted asphalt and levelled the surface near the crossroad so vehicles can pass safely without waterlogging.",
        "action_taken": "Cold-mix asphalt patching and drainage clearing.",
    })
    assert res_good.status_code == 200

    # Citizen confirms genuinely resolved
    ok = client.post(f"/api/complaints/{cid}/verify", headers=c1, json={
        "is_resolved": True,
        "satisfaction_rating": 5,
        "feedback_comment": "Checked the repaired road, potholes are fully fixed.",
    })
    assert ok.status_code == 200
    assert ok.json()["status"] == "Citizen-Verified Resolved"

    # Verify notifications and admin analytics are DB-backed
    notifs = client.get("/api/notifications", headers=c1).json()
    assert len(notifs["items"]) >= 1

    analytics = client.get("/api/analytics/admin", headers=adm).json()
    assert analytics["summary"]["total_complaints"] >= 7
    assert analytics["summary"]["verified_resolved"] >= 2


def test_08_duplicate_not_rejected_and_admin_management(client):
    adm = _login(client, "admin@samadhanx.demo", "Admin@123")
    c1 = _login(client, "citizen1@samadhanx.demo", "Citizen@123")

    # Admin creates new department & region
    d = client.post("/api/admin/departments", headers=adm, json={
        "code": "TESTDEPT", "name": "Test Civic Wing", "sla_days": 6
    })
    assert d.status_code == 201
    r = client.post("/api/admin/regions", headers=adm, json={
        "code": "CENTRAL", "name": "Central Demo Zone", "district": "Central"
    })
    assert r.status_code == 201

    # Duplicate-like complaint is ACCEPTED, never rejected
    regions = client.get("/api/public/regions").json()
    north = next(x for x in regions if x["code"] == "NORTH")
    txt = "మా వీధిలోని ప్రధాన రోడ్డుపై పెద్ద గుంతలు ఏర్పడ్డాయి. వర్షం పడినప్పుడు నీరు నిలిచి వాహనదారులు ప్రమాదాలకు గురవుతున్నారు."
    dup = client.post("/api/complaints", headers=c1, json={"description": txt, "region_id": north["id"]})
    assert dup.status_code == 201
    assert dup.json()["complaint_code"].startswith("SMX-")

    # AI review queue & CSV export work
    rq = client.get("/api/admin/ai-review?status=all", headers=adm)
    assert rq.status_code == 200
    assert len(rq.json()) >= 1

    csv_resp = client.get("/api/analytics/export-csv", headers=adm)
    assert csv_resp.status_code == 200
    assert "Complaint ID" in csv_resp.text
