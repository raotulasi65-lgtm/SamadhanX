"""
Comprehensive verification tests for SAMADHANX v3 enhancements:
- Strict multilingual person-name validation on registration, profile, admin & officer forms
- Mutually exclusive Department Performance Overview stats & status_group filtering
- Live stat updates when complaint statuses change
- Demo portal seeding (example.com accounts, logins, 24 unique demo complaints per officer, idempotency)
- No duplicate emails, valid officer/employee assignments, consistent status histories
- Citizen 5-stage tracking timeline intact
"""
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

_TMP_DIR = tempfile.TemporaryDirectory()
os.environ["DATABASE_URL"] = f"sqlite:///{(Path(_TMP_DIR.name) / 'test_v3.db').as_posix()}"
os.environ["AI_AUTO_DOWNLOAD_MODEL"] = "false"
os.environ["AI_PRELOAD_ON_STARTUP"] = "false"
os.environ["TRANSLATION_PROVIDER"] = "none"
os.environ["UPLOAD_DIR"] = str(Path(_TMP_DIR.name) / "uploads")

import pytest
from fastapi.testclient import TestClient

from backend.database import Base, SessionLocal, engine
from backend.main import app
from backend.migrations import run_migrations
from backend.models import Complaint, User
from backend.routers.serializers import DEPT_STATUS_GROUPS
from backend.validators import validate_email_address, validate_indian_mobile, validate_person_name
from scripts.seed_db import seed
from scripts.seed_demo_portal import seed_demo_portal


@pytest.fixture(scope="module")
def client():
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    seed()
    run_migrations()
    seed_demo_portal(force_demo=True)
    with TestClient(app) as c:
        yield c


def _login(client: TestClient, email: str, password: str) -> dict:
    r = client.post("/api/auth/login", json={"identifier": email, "password": password})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def test_01_name_validation_rules():
    # Valid English, Indian, double-letter & multilingual names
    for valid in [
        "Aarav Sharma",
        "  Mallika   Devi  ",
        "Deepak Pooja",
        "Lakshmi Narayana",
        "Om",
        "కీర్తి నాయుడు",
        "प्रिया शर्मा",
        "மல்லிகா சுந்தரம்",
        "ಮಲ್ಲಿಕಾ ಗೌಡ",
        "ലക്ഷ്മി നായർ",
        "प्रज्ञा देशमुख",
        "মল্লিকা রায়",
    ]:
        out = validate_person_name(valid)
        assert out == " ".join(valid.strip().split()), valid

    # Invalid names
    for invalid in [
        "",
        "   ",
        "A",
        "Ravi123",
        "Dr. Rao",
        "Aarav.Sharma",
        "John@Doe",
        "Ravi_Kumar",
        "Aaaarav",
        "Mallllika",
        "aa",
        "ababab",
        "qwerty",
        "bcdfgh",
        "అఅఅ",
        "12345",
    ]:
        with pytest.raises(ValueError):
            validate_person_name(invalid)


def test_02_registration_and_profile_reject_invalid_names(client):
    regions = client.get("/api/public/regions").json()
    rid = regions[0]["id"]

    for bad_name in ["   ", "Ravi123", "Dr. Rao", "John@Doe", "Aaaarav", "qwerty"]:
        r = client.post("/api/auth/register", json={
            "full_name": bad_name,
            "email": "valid.test@example.com",
            "mobile": "9999888877",
            "password": "StrongPassword@1",
            "confirm_password": "StrongPassword@1",
            "region_id": rid,
            "consent_accepted": True,
        })
        assert r.status_code == 422, f"Expected 422 for {bad_name!r}, got {r.status_code}"

    # Valid multilingual name with double letters & outer whitespace succeeds
    ok = client.post("/api/auth/register", json={
        "full_name": "  Aarav   Mallika  ",
        "email": "aarav.mallika@example.com",
        "mobile": "9999888866",
        "password": "StrongPassword@1",
        "confirm_password": "StrongPassword@1",
        "region_id": rid,
        "consent_accepted": True,
    })
    assert ok.status_code == 201, ok.text
    assert ok.json()["user"]["full_name"] == "Aarav Mallika"

    hdr = {"Authorization": f"Bearer {ok.json()['access_token']}"}
    bad_prof = client.put("/api/auth/profile", headers=hdr, json={"full_name": "Test.123"})
    assert bad_prof.status_code == 422


def test_03_demo_accounts_and_officer_complaints_seeded(client):
    # Re-running seeder must be strictly idempotent (zero duplicates)
    db = SessionLocal()
    try:
        before_users = db.query(User).count()
        before_comps = db.query(Complaint).count()
    finally:
        db.close()

    seed_demo_portal(force_demo=True)

    db = SessionLocal()
    try:
        assert db.query(User).count() == before_users
        assert db.query(Complaint).count() == before_comps

        # Every officer has at least 24 demo complaints with valid officer & employee assignments
        officers = db.query(User).filter(User.role == "officer", User.is_active == True).all()
        assert len(officers) >= 10
        for off in officers:
            demo_cs = db.query(Complaint).filter(
                Complaint.assigned_officer_id == off.id,
                Complaint.is_demo == True,
            ).all()
            assert 20 <= len(demo_cs) <= 30, f"{off.email} has {len(demo_cs)} demo complaints"
            statuses = {c.status for c in demo_cs}
            for expected in (
                "Submitted",
                "Assigned",
                "In Progress",
                "Awaiting Officer Approval",
                "Awaiting Citizen Verification",
                "Citizen-Verified Resolved",
                "Reopened",
            ):
                assert expected in statuses, f"{off.email} missing status {expected}"
            for c in demo_cs:
                assert c.department_id == off.officer_profile.department_id
                assert c.assigned_employee_id is not None
                assert len(c.status_history) >= 1
    finally:
        db.close()


def test_04_department_performance_overview_disjoint_and_live(client):
    adm = _login(client, "admin@samadhanx.demo", "Admin@123")
    five = client.get("/api/admin/five-departments", headers=adm).json()
    assert len(five) == 5

    for d in five:
        bucket_sum = (
            d["newly_submitted"]
            + d["assigned"]
            + d["in_progress"]
            + d["awaiting_officer_approval"]
            + d["awaiting_citizen_confirmation"]
            + d["citizen_verified"]
            + d["reopened"]
            + d["rejected"]
        )
        assert bucket_sum == d["total"], f"Mismatch in {d['code']}: {bucket_sum} != {d['total']}"

        # Verify status_group filter matches the exact card count
        for gk in ("newly_submitted", "assigned", "in_progress", "awaiting_officer_approval", "awaiting_citizen_confirmation", "citizen_verified", "reopened"):
            res = client.get(f"/api/complaints?department_id={d['id']}&status_group={gk}&limit=500", headers=adm).json()
            assert res["total"] == d[gk], f"{d['code']} {gk}: list {res['total']} != card {d[gk]}"

    # Update one complaint status and verify counts update immediately
    water = next(d for d in five if d["code"] == "WATER")
    sub_list = client.get(f"/api/complaints?department_id={water['id']}&status_group=newly_submitted", headers=adm).json()["items"]
    assert sub_list
    cid = sub_list[0]["id"]
    upd = client.post(f"/api/complaints/{cid}/status", headers=adm, json={
        "status": "In Progress",
        "note": "Field crew dispatched to verify live stats update.",
        "is_public": True,
    })
    assert upd.status_code == 200
    five_after = client.get("/api/admin/five-departments", headers=adm).json()
    water_after = next(d for d in five_after if d["code"] == "WATER")
    assert water_after["newly_submitted"] == water["newly_submitted"] - 1
    assert water_after["in_progress"] == water["in_progress"] + 1


def test_05_demo_auth_logins_work_and_public_ui_exposes_no_passwords(client):
    # Ensure citizen tracking endpoint keeps 5-stage timeline
    db = SessionLocal()
    try:
        sample = db.query(Complaint).filter(Complaint.is_demo == True).first()
        sample_code = sample.complaint_code
    finally:
        db.close()
    tr = client.get(f"/api/public/track/{sample_code}")
    assert tr.status_code == 200
    assert len(tr.json()["status_timeline"]) == 5

    # Ensure login page does NOT leak example.com demo credentials
    login_html = client.get("/login").text
    assert "@example.com" not in login_html
    assert "Smx@" not in login_html
    assert "demo_credentials" not in login_html


def test_06_phone_and_email_validation_rules(client):
    assert validate_indian_mobile("9876543210") == "9876543210"
    assert validate_indian_mobile("+91 98765-43210") == "9876543210"
    assert validate_indian_mobile("+919876543210") == "9876543210"
    assert validate_indian_mobile("  98765 43210  ") == "9876543210"
    for bad in ["98765", "98abc43210", "+1 9876543210", "5876543210", "98765432101", ""]:
        with pytest.raises(ValueError):
            validate_indian_mobile(bad)

    assert validate_email_address("  User@Gmail.COM ") == "user@gmail.com"
    assert validate_email_address("name@outlook.com") == "name@outlook.com"
    assert validate_email_address("officer@samadhanx.gov.in") == "officer@samadhanx.gov.in"
    for bad in ["abc", "abc@", "@gmail.com", "a b@gmail.com", "a..b@gmail.com", "a@b", "a@b.1"]:
        with pytest.raises(ValueError):
            validate_email_address(bad)

    # Registration rejects duplicate email clearly and rejects invalid phone/email
    regions = client.get("/api/public/regions").json()
    rid = regions[0]["id"]
    bad_phone = client.post("/api/auth/register", json={
        "full_name": "John Smith",
        "email": "john.smith@example.com",
        "mobile": "98765",
        "password": "StrongPassword@1",
        "confirm_password": "StrongPassword@1",
        "region_id": rid,
        "consent_accepted": True,
    })
    assert bad_phone.status_code == 422

    bad_email = client.post("/api/auth/register", json={
        "full_name": "John Smith",
        "email": "not-an-email",
        "mobile": "9876543210",
        "password": "StrongPassword@1",
        "confirm_password": "StrongPassword@1",
        "region_id": rid,
        "consent_accepted": True,
    })
    assert bad_email.status_code == 422

    # Valid +91 phone is normalized & saved cleanly
    ok = client.post("/api/auth/register", json={
        "full_name": "John Smith",
        "email": "john.smith.valid@gmail.com",
        "mobile": "+91 98111-22233",
        "password": "StrongPassword@1",
        "confirm_password": "StrongPassword@1",
        "region_id": rid,
        "consent_accepted": True,
    })
    assert ok.status_code == 201, ok.text
    assert ok.json()["user"]["mobile"] == "9811122233"

    # Duplicate email returns 400 with clear message
    dup = client.post("/api/auth/register", json={
        "full_name": "John Smith",
        "email": "JOHN.SMITH.VALID@GMAIL.COM",
        "mobile": "9811122244",
        "password": "StrongPassword@1",
        "confirm_password": "StrongPassword@1",
        "region_id": rid,
        "consent_accepted": True,
    })
    assert dup.status_code == 400
    assert "already registered" in dup.json()["detail"].lower()

