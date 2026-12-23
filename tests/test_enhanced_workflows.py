"""
Extended end-to-end tests covering all 12 enhanced SAMADHANX workflow requirements:
- 8-language detection & internal translation (preserving original text)
- Automatic routing to Electrical, Water Supply, Education, Social Welfare, Police
- Complaint clustering by locality + department (preserving individual IDs)
- Citizen Community Issues (privacy-safe)
- Regional Officer team management, employee assignment, progress updates, filters, groups, delayed monitor
- Delayed complaint auto-flagging, prioritization & localized notification
- State Admin overview, district drill-down, department & officer performance, escalations, audit logs
- All new HTML routes across Citizen, Officer, and Admin dashboards
"""
import os
import sys
import tempfile
from datetime import timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

_TMP_DIR = tempfile.TemporaryDirectory()
os.environ["DATABASE_URL"] = f"sqlite:///{(Path(_TMP_DIR.name) / 'test_enhanced.db').as_posix()}"
os.environ["AI_AUTO_DOWNLOAD_MODEL"] = "false"
os.environ["AI_PRELOAD_ON_STARTUP"] = "false"
os.environ["TRANSLATION_PROVIDER"] = "none"
os.environ["UPLOAD_DIR"] = str(Path(_TMP_DIR.name) / "uploads")

import pytest
from fastapi.testclient import TestClient

from backend.database import Base, SessionLocal, engine
from backend.main import app
from backend.migrations import run_migrations
from backend.models import Complaint, utcnow
from scripts.seed_db import seed


@pytest.fixture(scope="module")
def client():
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    seed()
    run_migrations()
    with TestClient(app) as c:
        yield c


def _login(client: TestClient, email: str, password: str) -> dict:
    resp = client.post("/api/auth/login", json={"identifier": email, "password": password})
    assert resp.status_code == 200, resp.text
    return {"Authorization": f"Bearer {resp.json()['access_token']}"}


def test_01_all_new_dashboard_routes_serve_200(client):
    routes = [
        # Citizen (8 pages)
        "/citizen/dashboard", "/citizen/submit", "/citizen/complaints",
        "/citizen/track", "/citizen/community-issues", "/citizen/notifications",
        "/citizen/profile", "/citizen/help",
        # Officer (9 pages)
        "/officer/dashboard", "/officer/complaints", "/officer/groups",
        "/officer/team", "/officer/assign", "/officer/delayed",
        "/officer/analytics", "/officer/notifications", "/officer/profile",
        # Admin (10+ pages)
        "/admin/dashboard", "/admin/complaints", "/admin/districts",
        "/admin/departments", "/admin/officers", "/admin/employees",
        "/admin/escalations", "/admin/analytics", "/admin/audit-logs", "/admin/settings",
    ]
    for r in routes:
        resp = client.get(r)
        assert resp.status_code == 200, f"Route failed: {r} -> {resp.status_code}"


def test_02_locations_hierarchy_api(client):
    states = client.get("/api/locations/states").json()
    assert "Andhra Pradesh" in states
    dists = client.get("/api/locations/districts?state=Andhra%20Pradesh").json()
    assert any(d["name"] == "Visakhapatnam" for d in dists)
    vsp = next(d for d in dists if d["name"] == "Visakhapatnam")
    mandals = client.get(f"/api/locations/mandals?district_id={vsp['id']}").json()
    assert len(mandals) >= 1
    villages = client.get(f"/api/locations/villages?mandal_id={mandals[0]['id']}").json()
    assert len(villages) >= 1


def test_03_english_electricity_and_telugu_water_routing(client):
    c1 = _login(client, "citizen1@samadhanx.demo", "Citizen@123")
    dists = client.get("/api/locations/districts?state=Andhra%20Pradesh").json()
    vsp = next(d for d in dists if d["name"] == "Visakhapatnam")

    # 1. English complaint about electricity
    r_el = client.post("/api/complaints", headers=c1, json={
        "title": "Frequent power cuts and transformer issue",
        "description": "There is no electricity in our street since yesterday. The transformer sparked loudly and power outage is affecting everyone.",
        "state_name": "Andhra Pradesh",
        "district_id": vsp["id"],
        "village_name": "Madhurawada",
        "contact_phone": "9800000001",
    })
    assert r_el.status_code == 201, r_el.text
    d_el = r_el.json()
    assert "Power" in d_el["department_name"] or "Electric" in d_el["department_name"], d_el["department_name"]

    # 2. Telugu complaint about water supply
    te_text = "మా కాలనీలో ఐదు రోజులుగా తాగునీరు రావడం లేదు. ప్రధాన నీటి పైప్ లైన్ పగిలిపోయింది. దయచేసి వెంటనే మరమ్మత్తు చేయండి."
    r_wt = client.post("/api/complaints", headers=c1, json={
        "title": "తాగునీటి సరఫరా లేదు",
        "description": te_text,
        "declared_language": "te",
        "state_name": "Andhra Pradesh",
        "district_id": vsp["id"],
        "village_name": "Madhurawada",
    })
    assert r_wt.status_code == 201, r_wt.text
    d_wt = r_wt.json()
    assert d_wt["original_description"] == te_text
    assert d_wt["ai_analysis"]["detected_language"] == "te"
    assert "Water" in d_wt["department_name"], d_wt["department_name"]


def test_04_additional_indic_languages_and_new_departments(client):
    c1 = _login(client, "citizen1@samadhanx.demo", "Citizen@123")

    # Marathi detection
    r_mr = client.post("/api/complaints", headers=c1, json={
        "description": "आमच्या गावातील शाळेत शिक्षक नाहीत आणि वर्गखोली खराब आहे. कृपया शिक्षण विभागाने मदत करा.",
    })
    assert r_mr.status_code == 201, r_mr.text
    assert r_mr.json()["ai_analysis"]["detected_language"] == "mr"
    assert "Education" in r_mr.json()["department_name"], r_mr.json()["department_name"]

    # Tamil detection -> Police
    r_ta = client.post("/api/complaints", headers=c1, json={
        "description": "எங்கள் பகுதியில் இரவு நேரத்தில் திருட்டு நடக்கிறது. காவல்துறை பாதுகாப்பு மற்றும் ரோந்து வேண்டும்.",
    })
    assert r_ta.status_code == 201, r_ta.text
    assert r_ta.json()["ai_analysis"]["detected_language"] == "ta"
    assert "Police" in r_ta.json()["department_name"], r_ta.json()["department_name"]

    # Kannada detection -> Social Welfare
    r_kn = client.post("/api/complaints", headers=c1, json={
        "description": "ನನಗೆ ಕಳೆದ ಮೂರು ತಿಂಗಳಿಂದ ಪಿಂಚಣಿ ಬಂದಿಲ್ಲ ಮತ್ತು ರೇಷನ್ ಕಾರ್ಡ್ ಸಮಸ್ಯೆ ಇದೆ.",
    })
    assert r_kn.status_code == 201, r_kn.text
    assert r_kn.json()["ai_analysis"]["detected_language"] == "kn"
    assert "Welfare" in r_kn.json()["department_name"] or "Service" in r_kn.json()["department_name"], r_kn.json()["department_name"]


def test_05_clustering_officer_team_assignment_and_delayed_flow(client):
    c1 = _login(client, "citizen1@samadhanx.demo", "Citizen@123")
    c2 = _login(client, "citizen2@samadhanx.demo", "Citizen@123")
    off_water = _login(client, "officer.water@samadhanx.demo", "Officer@123")
    adm = _login(client, "admin@samadhanx.demo", "Admin@123")

    regions = client.get("/api/public/regions").json()
    south = next(r for r in regions if r["code"] == "SOUTH")

    # Multiple citizens report identical water shortage in same locality (use fresh locality distinct from test_03)
    msg = "No drinking water supply in PM Palem Sector 2 pipeline broken for four days."
    r1 = client.post("/api/complaints", headers=c1, json={
        "title": "Water shortage PM Palem", "description": msg, "region_id": south["id"], "village_name": "PM Palem",
    })
    r2 = client.post("/api/complaints", headers=c2, json={
        "title": "Water shortage PM Palem", "description": msg, "region_id": south["id"], "village_name": "PM Palem",
    })
    assert r1.status_code == 201 and r2.status_code == 201
    assert r1.json()["complaint_code"] != r2.json()["complaint_code"]
    assert r2.json()["cluster"] is not None

    # Citizen Community Issues API is privacy-safe
    comm = client.get("/api/complaints/community-issues", headers=c1).json()
    assert len(comm) >= 1
    assert "citizen_email" not in comm[0]

    # Officer views overview, groups, team
    ov = client.get("/api/officer/overview", headers=off_water)
    assert ov.status_code == 200 and ov.json()["total_received"] >= 1
    groups = client.get("/api/officer/clusters", headers=off_water).json()
    assert len(groups) >= 1
    team = client.get("/api/officer/team", headers=off_water).json()
    assert len(team) >= 1

    # Officer assigns complaint to department employee & posts employee update
    cid = r1.json()["id"]
    eid = team[0]["id"]
    asgn = client.post(f"/api/officer/complaints/{cid}/assign-employee", headers=off_water, json={
        "employee_id": eid, "instructions": "Inspect pipeline leak immediately.", "priority": "High",
    })
    assert asgn.status_code == 200, asgn.text
    assert asgn.json()["assigned_employee_id"] == eid

    upd = client.post(f"/api/officer/complaints/{cid}/employee-update", headers=off_water, json={
        "employee_status": "Working", "work_notes": "Replacement valve arranged on site.",
    })
    assert upd.status_code == 200

    # Simulate overdue complaint -> refresh triggers delayed flag, priority bump & notification
    db = SessionLocal()
    try:
        comp = db.query(Complaint).filter(Complaint.id == cid).first()
        comp.due_date = utcnow() - timedelta(days=5)
        comp.estimated_resolution_date = utcnow() - timedelta(days=5)
        comp.is_overdue = False
        comp.delayed_notified_at = None
        db.commit()
    finally:
        db.close()

    delayed = client.get("/api/officer/delayed", headers=off_water).json()
    assert any(d["id"] == cid for d in delayed)

    # Citizen receives delayed alert notification
    notifs = client.get("/api/notifications", headers=c1).json()["items"]
    assert any(n["notification_type"] == "complaint_delayed" for n in notifs)

    # Officer escalates delayed complaint
    esc = client.post(f"/api/officer/complaints/{cid}/escalate?reason=Requires%20heavy%20machinery", headers=off_water)
    assert esc.status_code == 200

    # State Admin verifies statewide overview, district drilldown, department & officer performance, audit logs
    st_ov = client.get("/api/admin/state-overview", headers=adm).json()
    assert st_ov["total_complaints"] >= 9
    dist_perf = client.get("/api/admin/districts/Visakhapatnam/performance", headers=adm).json()
    assert "department_performance" in dist_perf
    dept_perf = client.get("/api/admin/department-performance", headers=adm).json()
    assert len(dept_perf) >= 10
    officers = client.get("/api/admin/officers", headers=adm).json()
    assert "delayed_count" in officers[0] and "pending_count" in officers[0]
    audits = client.get("/api/admin/audit-logs?action=escalate", headers=adm).json()
    assert len(audits) >= 1
