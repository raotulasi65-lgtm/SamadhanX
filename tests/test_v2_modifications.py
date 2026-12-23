"""
Verification tests for all SAMADHANX v2 modifications:
- Mixed Telugu-English (Tanglish) & Telugu classification
- Reverse geocoding endpoint (graceful fallback)
- Same-citizen duplicate detection + DuplicateAttempt persistence
- Cross-language community complaint clustering (English + Telugu + Tanglish)
- Separate 5-department officer logins & strict department isolation
- Officer High Priority Issues & Citizen Verification endpoints
- Admin 5-department monitoring, statewide issues, citizen verification monitoring
- New HTML routes & Help/Support details
"""
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

_TMP_DIR = tempfile.TemporaryDirectory()
os.environ["DATABASE_URL"] = f"sqlite:///{(Path(_TMP_DIR.name) / 'test_v2.db').as_posix()}"
os.environ["AI_AUTO_DOWNLOAD_MODEL"] = "false"
os.environ["AI_PRELOAD_ON_STARTUP"] = "false"
os.environ["TRANSLATION_PROVIDER"] = "none"
os.environ["UPLOAD_DIR"] = str(Path(_TMP_DIR.name) / "uploads")

import pytest
from fastapi.testclient import TestClient

from backend.database import Base, SessionLocal, engine
from backend.main import app
from backend.migrations import run_migrations
from backend.models import DuplicateAttempt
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
    r = client.post("/api/auth/login", json={"identifier": email, "password": password})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def test_01_new_routes_and_help_contact(client):
    for route in ["/officer/high-priority", "/officer/verification", "/admin/verification", "/citizen/help", "/contact"]:
        r = client.get(route)
        assert r.status_code == 200, route
    help_html = client.get("/citizen/help").text
    assert "SamadhanX@gmail.com" in help_html
    assert "987654321" in help_html


def test_02_tanglish_mixed_language_classification(client):
    c1 = _login(client, "citizen1@samadhanx.demo", "Citizen@123")

    # Tanglish water supply
    r1 = client.post("/api/complaints", headers=c1, json={
        "title": "Water problem",
        "description": "Maa area lo water ravatledu since 3 days.",
        "village_name": "KPHB Phase 1",
    })
    assert r1.status_code == 201, r1.text
    assert "Water" in r1.json()["department_name"], r1.json()["department_name"]
    assert r1.json()["ai_analysis"]["detected_language"] in ("mixed", "en")

    # Mixed electrical complaint
    r2 = client.post("/api/complaints", headers=c1, json={
        "title": "Pole issue",
        "description": "Current pole problem in our street, sparking at night.",
        "village_name": "KPHB Phase 2",
    })
    assert r2.status_code == 201, r2.text
    assert "Electric" in r2.json()["department_name"] or "Power" in r2.json()["department_name"], r2.json()["department_name"]

    # Mixed drainage complaint
    r3 = client.post("/api/complaints", headers=c1, json={
        "title": "Drainage issue",
        "description": "Street lo drainage problem undi and dirty water overflowing.",
        "village_name": "KPHB Phase 3",
    })
    assert r3.status_code == 201, r3.text
    assert "Drainage" in r3.json()["department_name"] or "Municipal" in r3.json()["department_name"], r3.json()["department_name"]


def test_03_same_citizen_duplicate_detection(client):
    c2 = _login(client, "citizen2@samadhanx.demo", "Citizen@123")
    first = client.post("/api/complaints", headers=c2, json={
        "title": "No drinking water",
        "description": "There is no water supply in our street near Benz Circle.",
        "village_name": "Benz Circle",
    })
    assert first.status_code == 201, first.text
    orig_code = first.json()["complaint_code"]

    # Repeated submission by SAME citizen for same issue & locality
    dup = client.post("/api/complaints", headers=c2, json={
        "title": "Water not coming",
        "description": "Maa area lo water ravatledu near Benz Circle.",
        "village_name": "Benz Circle",
    })
    assert dup.status_code == 200, dup.text
    body = dup.json()
    assert body["is_duplicate"] is True
    assert body["existing_complaint_code"] == orig_code

    # Verify duplicate attempt logged in DB
    db = SessionLocal()
    try:
        cnt = db.query(DuplicateAttempt).count()
        assert cnt >= 1
    finally:
        db.close()

    # Different locality must NOT be flagged as duplicate
    other_loc = client.post("/api/complaints", headers=c2, json={
        "title": "No drinking water",
        "description": "There is no water supply in our street near Gajuwaka.",
        "village_name": "Gajuwaka",
    })
    assert other_loc.status_code == 201


def test_04_cross_language_community_clustering(client):
    c1 = _login(client, "citizen1@samadhanx.demo", "Citizen@123")
    c2 = _login(client, "citizen2@samadhanx.demo", "Citizen@123")
    c3 = _login(client, "citizen3@samadhanx.demo", "Citizen@123")

    # Citizen 1: English
    r1 = client.post("/api/complaints", headers=c1, json={
        "title": "Water outage",
        "description": "There is no water supply in our street.",
        "village_name": "Rushikonda",
    })
    # Citizen 2: Telugu
    r2 = client.post("/api/complaints", headers=c2, json={
        "title": "నీటి సమస్య",
        "description": "మా వీధిలో నీళ్లు రావడం లేదు.",
        "village_name": "Rushikonda",
    })
    # Citizen 3: Tanglish
    r3 = client.post("/api/complaints", headers=c3, json={
        "title": "Water problem",
        "description": "Maa area lo water ravatledu.",
        "village_name": "Rushikonda",
    })
    assert r1.status_code == 201 and r2.status_code == 201 and r3.status_code == 201
    assert len({r1.json()["complaint_code"], r2.json()["complaint_code"], r3.json()["complaint_code"]}) == 3
    assert r2.json()["cluster"] is not None
    assert r3.json()["cluster"] is not None
    assert r2.json()["cluster"]["id"] == r3.json()["cluster"]["id"]
    assert r3.json()["cluster"]["complaint_count"] >= 3


def test_05_five_department_officers_and_admin_monitoring(client):
    # All 5 dedicated department officers can log in
    creds = [
        "water.officer@samadhanx.gov",
        "electrical.officer@samadhanx.gov",
        "municipal.officer@samadhanx.gov",
        "roads.officer@samadhanx.gov",
        "health.officer@samadhanx.gov",
    ]
    for email in creds:
        hdr = _login(client, email, "Officer@123")
        ov = client.get("/api/officer/overview", headers=hdr)
        assert ov.status_code == 200, email
        team = client.get("/api/officer/team", headers=hdr).json()
        assert len(team) >= 5, f"Expected >=5 employees for {email}, got {len(team)}"
        hp = client.get("/api/officer/high-priority", headers=hdr)
        assert hp.status_code == 200
        cv = client.get("/api/officer/citizen-verification", headers=hdr)
        assert cv.status_code == 200
        # Officers MUST NOT access admin endpoints
        assert client.get("/api/admin/five-departments", headers=hdr).status_code == 403

    # Reverse geocoding endpoint works cleanly (even offline via fallback)
    rg = client.post("/api/locations/reverse-geocode", json={"latitude": 17.485, "longitude": 78.41})
    assert rg.status_code == 200
    assert rg.json()["locality"]

    # Admin monitoring endpoints
    adm = _login(client, "admin@samadhanx.demo", "Admin@123")
    five = client.get("/api/admin/five-departments", headers=adm).json()
    assert len(five) == 5
    issues = client.get("/api/admin/statewide-issues", headers=adm).json()
    assert len(issues) >= 1
    vm = client.get("/api/admin/verification-monitoring", headers=adm).json()
    assert "counts" in vm and "department_satisfaction" in vm
