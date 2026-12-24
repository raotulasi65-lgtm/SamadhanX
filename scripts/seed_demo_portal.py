"""
Development / Demo-Only Seeder for SAMADHANX
--------------------------------------------
Creates:
  1. Synthetic `example.com` demo login accounts (NEVER overwrites existing users):
       - 1 State Admin
       - 5 Department Officers (Water, Electrical, Municipal & Sanitation, Roads, Health)
       - 10 Field Employees (2 login-enabled employees per core department)
       - 5 Citizen accounts (en, te, hi, ta, kn)
  2. 24 realistic development/demo complaints per officer account in the database
     (including all existing officer accounts and the newly created demo officers),
     clearly marked with `is_demo=True` and `SMX-DEMO-*` complaint codes.
     Every assigned complaint has:
       - Valid department matching the officer
       - Valid officer assignment (`assigned_officer_id`)
       - Valid employee assignment (`assigned_employee_id`)
       - Realistic descriptions, localities, dates, priorities, status histories
       - Consistent resolution/verification records matching its current status
  3. Writes plaintext demo credentials ONLY to the local, gitignored file:
     `demo_credentials.local.md` (NEVER committed or exposed in frontend UI).

Safety:
  - Refuses to run when APP_ENV=production unless `--force-demo` is explicitly passed.
  - 100% idempotent: safe to re-run without creating duplicate users or complaints.
"""
import argparse
import json
import os
import secrets
import string
import sys
from datetime import timedelta
from pathlib import Path
from typing import Dict, List, Tuple

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from backend.auth import hash_password
from backend.config import settings
from backend.database import SessionLocal
from backend.migrations import run_migrations
from backend.models import (
    CitizenProfile,
    CitizenVerification,
    Complaint,
    ComplaintAIAnalysis,
    ComplaintAssignment,
    ComplaintCategory,
    ComplaintResponse,
    ComplaintStatusHistory,
    Department,
    DepartmentEmployee,
    District,
    Mandal,
    OfficerProfile,
    Region,
    ResolutionRecord,
    User,
    Village,
    utcnow,
)

# Exact balanced status mix per officer: 3+4+4+3+3+4+3 = 24 complaints (within 20–30 range)
STATUS_MIX: List[Tuple[str, int]] = [
    ("Submitted", 3),
    ("Assigned", 4),
    ("In Progress", 4),
    ("Awaiting Officer Approval", 3),
    ("Awaiting Citizen Verification", 3),
    ("Citizen-Verified Resolved", 4),
    ("Reopened", 3),
]

CORE_DEPT_CODES = ["WATER", "ELECTRICITY", "SANITATION", "ROADS", "HEALTH"]

# Realistic complaint templates per department (24 distinct entries each so zero duplicates)
COMPLAINT_TEMPLATES: Dict[str, List[Tuple[str, str, str, str]]] = {
    "WATER": [
        ("Main pipeline burst", "Water gushing out from the main underground drinking water pipeline near the market junction since morning.", "High", "WATER_SUPPLY"),
        ("Low water pressure", "Overhead tank supply pressure dropped sharply; upper-floor households have not received water for three days.", "Medium", "WATER_SUPPLY"),
        ("Muddy tap water", "Municipal tap water smells foul and looks muddy after yesterday's valve maintenance work.", "High", "WATER_SUPPLY"),
        ("Broken community tap", "Public drinking water tap near the primary school is broken and wasting water continuously.", "Medium", "WATER_SUPPLY"),
        ("No morning supply", "Morning drinking water release skipped for four consecutive days across two residential lanes.", "High", "WATER_SUPPLY"),
        ("Valve chamber leakage", "Underground gate valve chamber is leaking continuously and flooding the adjacent footpath.", "Medium", "WATER_SUPPLY"),
        ("Damaged borewell pump", "Neighborhood hand-pump and community borewell motor stopped working during peak summer hours.", "High", "WATER_SUPPLY"),
        ("Contaminated tank water", "Local overhead water reservoir appears uncleaned with visible sediment in household storage drums.", "Urgent", "WATER_SUPPLY"),
        ("Illegal pipe tapping", "Unauthorized suction pump connected to the common line is starving tail-end houses of water.", "Medium", "WATER_SUPPLY"),
        ("Short supply duration", "Drinking water is supplied for only twenty minutes instead of the scheduled ninety-minute window.", "Low", "WATER_SUPPLY"),
        ("Rusty water odor", "Tap water has a metallic taste and orange tint right after morning supply begins.", "High", "WATER_SUPPLY"),
        ("Cracked riser pipe", "Standpost riser pipe near the bus shelter cracked, preventing families from filling buckets.", "Medium", "WATER_SUPPLY"),
        ("Water tanker delayed", "Requested municipal drinking water tanker for the dry-zone colony has not arrived in two days.", "High", "WATER_SUPPLY"),
        ("Loose distribution joint", "Joint collar on the street distribution line leaks heavily whenever pressure rises.", "Medium", "WATER_SUPPLY"),
        ("Submerged water meter", "Leakage inside the main chamber left several household water meters submerged in mud.", "Low", "WATER_SUPPLY"),
        ("Missing valve cover", "Open cast-iron cover over the water valve pit poses a tripping hazard for pedestrians.", "High", "WATER_SUPPLY"),
        ("Sewage mixing risk", "Drinking water pipe runs right next to an overflowing drain with foul odor in morning taps.", "Urgent", "WATER_SUPPLY"),
        ("Tank overflow wastage", "Automated float valve in the overhead storage tank failed, causing nightly overflow.", "Medium", "WATER_SUPPLY"),
        ("New connection delay", "Approved household drinking water connection has not been activated after three weeks.", "Low", "WATER_SUPPLY"),
        ("Dry tail-end street", "Last eight houses on the lane receive zero water even on scheduled supply days.", "High", "WATER_SUPPLY"),
        ("Damaged hydrant seal", "Community water hydrant leaks steadily, making the corner slippery for two-wheelers.", "Medium", "WATER_SUPPLY"),
        ("Broken sluice wheel", "Supply operator cannot fully shut the sluice valve because its iron wheel broke.", "Low", "WATER_SUPPLY"),
        ("Repeated pipe rupture", "Previously patched feeder pipe ruptured again after heavy truck movement on the road.", "High", "WATER_SUPPLY"),
        ("Low chlorine quality", "Residents near the school request water quality testing due to stomach upsets reported locally.", "Urgent", "WATER_SUPPLY"),
    ],
    "ELECTRICITY": [
        ("Frequent power cuts", "Unscheduled power outages lasting two to three hours every evening in the residential block.", "High", "ELECTRICITY"),
        ("Sparking transformer", "Distribution transformer near the vegetable market emitted bright sparks and loud crackling.", "Urgent", "ELECTRICITY"),
        ("Low voltage issue", "Severe voltage drop prevents refrigerators and water pumps from starting after 7 PM.", "High", "ELECTRICITY"),
        ("Leaning electric pole", "Concrete electricity pole beside the temple tilted badly after last night's strong winds.", "Urgent", "ELECTRICITY"),
        ("Loose overhead wire", "Sagging service wire hangs dangerously low over the narrow street entrance.", "Urgent", "ELECTRICITY"),
        ("Broken fuse box cover", "Roadside feeder pillar door is missing, leaving live busbars exposed near children.", "Urgent", "ELECTRICITY"),
        ("Meter display blank", "Digital electricity meter screen went blank after a power surge last Tuesday.", "Medium", "ELECTRICITY"),
        ("Single-phase outage", "Half the lane has full electricity while the other phase has been dead since midnight.", "High", "ELECTRICITY"),
        ("Streetlight cable fault", "Underground supply cable feeding corner lamps tripped repeatedly during rain.", "Medium", "ELECTRICITY"),
        ("Transformer oil leak", "Dark oil is dripping from the bottom gasket of the lane distribution transformer.", "High", "ELECTRICITY"),
        ("Tree branch on line", "Overgrown neem tree branches rub against bare overhead lines whenever wind blows.", "High", "ELECTRICITY"),
        ("Damaged insulator", "Cracked porcelain pin insulator on pole 14 causes intermittent arcing sounds.", "High", "ELECTRICITY"),
        ("High voltage surge", "Sudden voltage spike damaged fans and LED bulbs in five neighboring houses.", "Urgent", "ELECTRICITY"),
        ("Burnt junction box", "Pole-mounted service junction box charred slightly and smells of burnt plastic.", "High", "ELECTRICITY"),
        ("Erratic billing meter", "Electricity meter is blinking abnormally fast even when all appliances are switched off.", "Low", "ELECTRICITY"),
        ("Delayed reconnection", "Power was disconnected for scheduled repair but has not been restored yet.", "High", "ELECTRICITY"),
        ("Noisy substation hum", "Local distribution box makes an unusually loud buzzing vibration through the night.", "Medium", "ELECTRICITY"),
        ("Snapped earth wire", "Grounding wire running down the pole snapped loose and coils near the curb.", "High", "ELECTRICITY"),
        ("Broken pole clamp", "Metal cross-arm bracket holding the service cables rusted and slipped downward.", "Medium", "ELECTRICITY"),
        ("Phase reversal fault", "Three-phase commercial motors at the flour mill began running backward after outage.", "Medium", "ELECTRICITY"),
        ("Submerged pillar box", "Rainwater seeped close to the low-mounted electrical junction box at the junction.", "High", "ELECTRICITY"),
        ("Dark lane lamps", "Twelve LED pole lights along the main walking stretch have stayed off all week.", "Medium", "STREETLIGHTS"),
        ("Blinking street lamp", "Lamp outside the clinic flashes rapidly throughout the night.", "Low", "STREETLIGHTS"),
        ("Tripped breaker loop", "Feeder breaker trips within ten minutes every time load increases during evening peak.", "High", "ELECTRICITY"),
    ],
    "SANITATION": [
        ("Uncollected garbage pile", "Household waste has not been picked up from the street collection point for four days.", "High", "SANITATION"),
        ("Overflowing dustbin", "Community garbage bin near the bus stand is overflowing onto the footpath.", "High", "SANITATION"),
        ("Blocked stormwater drain", "Plastic bottles and silt completely blocked the roadside drain causing foul stagnation.", "High", "DRAINAGE"),
        ("Sewage overflow", "Raw sewage is backing up from the main chamber and spilling into the lane.", "Urgent", "DRAINAGE"),
        ("Open manhole cover", "Heavy concrete manhole slab broke and left a deep opening on the walking path.", "Urgent", "DRAINAGE"),
        ("Irregular sweeping", "Sanitation staff have skipped sweeping the side lanes behind the school for a week.", "Medium", "SANITATION"),
        ("Market waste dump", "Decomposing vegetable waste piled behind the market stalls attracts flies and dogs.", "High", "SANITATION"),
        ("Dead animal removal", "Stray animal carcass lying near the empty corner plot needs urgent hygienic clearance.", "Urgent", "SANITATION"),
        ("Construction debris", "Dumped rubble and broken tiles block half the residential lane and side drain.", "Medium", "SANITATION"),
        ("Broken compost bin", "Segregation bins placed near the park entrance cracked and cannot hold wet waste.", "Low", "SANITATION"),
        ("Clogged culvert grate", "Iron grill over the street culvert is packed with dry leaves and mud.", "Medium", "DRAINAGE"),
        ("Foul drain odor", "Stagnant black water in the uncovered drain emits unbearable smell near homes.", "High", "DRAINAGE"),
        ("No waste collection cart", "Door-to-door garbage collection tricycle missed the morning route three times.", "Medium", "SANITATION"),
        ("Public toilet unclean", "Community toilet block near the bus stop lacks running water and daily cleaning.", "High", "SANITATION"),
        ("Plastic burning smoke", "Dry waste is being burnt openly near the boundary wall causing thick smoke.", "High", "SANITATION"),
        ("Drain slab collapsed", "Precast slab covering the side drain collapsed under a parked delivery van.", "High", "DRAINAGE"),
        ("Overflowing septic pit", "Public tank near the community hall requires desilting and vacuum pumping.", "Urgent", "DRAINAGE"),
        ("Littered park walkway", "Park benches and walking track are covered in snack wrappers and bottles.", "Low", "SANITATION"),
        ("Damaged pushcart wheel", "Broken sanitation cart left abandoned on the lane narrows vehicle movement.", "Low", "SANITATION"),
        ("Missing dustbin lid", "Open community bin allows rain to soak garbage and spread dirty leachate.", "Medium", "SANITATION"),
        ("Silt left on road", "Desilted drain mud was piled along the road edge and not lifted after 48 hours.", "Medium", "SANITATION"),
        ("Clogged school drain", "Stormwater exit outside the primary school gate stays choked after every shower.", "High", "DRAINAGE"),
        ("Uncovered garbage truck", "Waste collection tipper spills loose trash while passing down the market road.", "Medium", "SANITATION"),
        ("Backyard waterlogging", "Blocked outflow line keeps dirty water standing behind four ground-floor houses.", "High", "DRAINAGE"),
    ],
    "ROADS": [
        ("Deep road potholes", "Multiple deep potholes near the main turning caused two scooter skids this week.", "Urgent", "ROADS_POTHOLES"),
        ("Cracked asphalt stretch", "Top asphalt layer peeled off across a 100-meter stretch creating loose gravel.", "High", "ROADS_POTHOLES"),
        ("Broken footpath tiles", "Concrete walkway tiles cracked unevenly making walking unsafe for elderly residents.", "Medium", "ROADS_POTHOLES"),
        ("Damaged speed breaker", "Unmarked concrete speed hump chipped away with exposed steel edge.", "High", "ROADS_POTHOLES"),
        ("Waterlogged road dip", "Sunken road section collects deep muddy rainwater blocking school buses.", "High", "ROADS_POTHOLES"),
        ("Collapsed shoulder edge", "Roadside gravel shoulder washed away leaving a sharp drop beside the tarmac.", "High", "ROADS_POTHOLES"),
        ("Unfilled trench patch", "Pipe-laying trench cut across the lane was never re-laid with proper concrete.", "High", "ROADS_POTHOLES"),
        ("Faded zebra crossing", "Pedestrian crossing paint outside the hospital vanished completely.", "Medium", "ROADS_POTHOLES"),
        ("Damaged bridge railing", "Two vertical steel guardrails on the small culvert bridge bent badly.", "Urgent", "PUBLIC_INFRA"),
        ("Loose paving blocks", "Interlocking blocks at the bus bay shifted loose after heavy rain.", "Medium", "ROADS_POTHOLES"),
        ("Missing road sign", "Sharp-curve warning board near the railway underpass fell down.", "Medium", "ROADS_POTHOLES"),
        ("Uneven manhole rim", "Raised concrete rim around the road manhole jolts every passing vehicle.", "Medium", "ROADS_POTHOLES"),
        ("Eroded gravel lane", "Unpaved colony approach road became heavily rutted and muddy for bicycles.", "Medium", "ROADS_POTHOLES"),
        ("Broken curbstone", "Concrete median curbstones shattered along the turning lane near the junction.", "Low", "ROADS_POTHOLES"),
        ("Blocked pedestrian ramp", "Damaged concrete ramp prevents wheelchair access onto the market sidewalk.", "Medium", "PUBLIC_INFRA"),
        ("Cracked culvert apron", "Concrete slab on the roadside culvert approach shows widening structural cracks.", "High", "PUBLIC_INFRA"),
        ("Peeling patch work", "Cold-mix pothole patch applied last month came loose within two weeks.", "Medium", "ROADS_POTHOLES"),
        ("Overhanging sign frame", "Bent iron signboard leans over the narrow turn affecting bus visibility.", "Medium", "PUBLIC_INFRA"),
        ("Narrowed corner road", "Abandoned road-repair gravel heaps block one lane of the two-way street.", "Medium", "ROADS_POTHOLES"),
        ("Damaged bus bay slab", "Concrete pad where buses halt developed a wide sunken fracture.", "High", "ROADS_POTHOLES"),
        ("Slippery algae patch", "Constant runoff across the lane left thick slippery moss on concrete paving.", "High", "ROADS_POTHOLES"),
        ("Missing lane reflector", "Cat-eye reflectors along the poorly lit stretch are missing or broken.", "Low", "ROADS_POTHOLES"),
        ("Damaged retaining wall", "Low roadside retaining wall beside the slope is leaning slightly outward.", "Urgent", "PUBLIC_INFRA"),
        ("Sunken cross-drain grill", "Iron cross-road drainage grill dipped below road level causing wheel damage.", "High", "ROADS_POTHOLES"),
    ],
    "HEALTH": [
        ("Mosquito fogging needed", "Heavy mosquito breeding reported near stagnant puddles; evening fogging urgently requested.", "High", "PUBLIC_HEALTH"),
        ("Clinic medicine shortage", "Basic fever tablets and oral rehydration packets are out of stock at the health center.", "Urgent", "PUBLIC_HEALTH"),
        ("Dengue awareness camp", "Three suspected dengue cases in the ward; residents request larvicide spraying and checks.", "Urgent", "PUBLIC_HEALTH"),
        ("Stagnant breeding pit", "Open empty plot filled with green stagnant water breeding mosquitoes beside homes.", "High", "PUBLIC_HEALTH"),
        ("Doctor absent at clinic", "Morning outpatient shift at the urban primary health center started two hours late.", "High", "PUBLIC_HEALTH"),
        ("Irregular waste bins", "Used cotton and bandages spotted outside the small dispensary waste container.", "Urgent", "PUBLIC_HEALTH"),
        ("Drinking water testing", "Several families reported stomach discomfort and request immediate water chlorine checks.", "High", "PUBLIC_HEALTH"),
        ("Broken waiting benches", "Patients at the maternal care clinic have insufficient shaded seating.", "Medium", "PUBLIC_HEALTH"),
        ("Pharmacy queue delay", "Only one counter operating at the clinic pharmacy causes long waits for seniors.", "Medium", "PUBLIC_HEALTH"),
        ("Stray dog menace", "Repeated dog bite scares near the vegetable lane; vaccination drive requested.", "High", "PUBLIC_HEALTH"),
        ("Unclean clinic washroom", "Primary health center outpatient restroom lacks running water and disinfectant.", "High", "PUBLIC_HEALTH"),
        ("Larvicide spray skipped", "Anti-larval spraying team did not visit the canal-side lane during the weekly round.", "Medium", "PUBLIC_HEALTH"),
        ("Vaccine cold-chain alert", "Backup inverter battery at the immunization room needs prompt inspection.", "Urgent", "PUBLIC_HEALTH"),
        ("Lab test kit shortage", "Basic blood-sugar and rapid fever testing strips unavailable at the local lab.", "High", "PUBLIC_HEALTH"),
        ("Food hygiene complaint", "Uncovered street food stall near the school operates beside an open drain.", "Medium", "PUBLIC_HEALTH"),
        ("No ambulance parking", "Blocked clinic driveway slows down emergency ambulance arrival and turnaround.", "High", "PUBLIC_HEALTH"),
        ("Maternity ward fan fault", "Two ceiling fans in the postnatal waiting hall stopped working during warm weather.", "Medium", "PUBLIC_HEALTH"),
        ("Open water storage drums", "Unclosed rainwater barrels at the construction site are full of mosquito larvae.", "High", "PUBLIC_HEALTH"),
        ("Missing health notice", "Updated vaccination schedule board outside the anganwadi center is torn and unreadable.", "Low", "PUBLIC_HEALTH"),
        ("Foul clinic drainage", "Wastewater drain behind the health sub-center is overflowing slightly.", "High", "PUBLIC_HEALTH"),
        ("Broken stretcher wheel", "Patient transport stretcher at the clinic entrance has a jammed front wheel.", "Medium", "PUBLIC_HEALTH"),
        ("Malaria screening request", "Residents near the low-lying pond request a weekend rapid screening camp.", "Medium", "PUBLIC_HEALTH"),
        ("Unfiltered cooler water", "Drinking water dispenser for clinic visitors needs cartridge cleaning.", "Low", "PUBLIC_HEALTH"),
        ("Pesticide spray schedule", "Ward families request advance notice before fogging so seniors can close windows.", "Low", "PUBLIC_HEALTH"),
    ],
}

FALLBACK_POOL = {
    "DRAINAGE": COMPLAINT_TEMPLATES["SANITATION"],
    "LIGHTING": COMPLAINT_TEMPLATES["ELECTRICITY"],
}

DEMO_ACCOUNTS_SPEC = {
    "admins": [
        ("state.admin.demo@example.com", "9810000001", "Ananya Deshmukh", "en"),
    ],
    "officers": [
        ("water.officer.demo@example.com", "9810000101", "Prakash Rao", "OFF-DEMO-WT", "Executive Engineer", "WATER", "NORTH"),
        ("electrical.officer.demo@example.com", "9810000102", "Sandeep Kulkarni", "OFF-DEMO-EL", "Divisional Engineer", "ELECTRICITY", "SOUTH"),
        ("sanitation.officer.demo@example.com", "9810000103", "Meenakshi Iyer", "OFF-DEMO-SN", "Municipal Sanitation Officer", "SANITATION", "EAST"),
        ("roads.officer.demo@example.com", "9810000104", "Arjun Nair", "OFF-DEMO-RD", "Superintending Engineer", "ROADS", "WEST"),
        ("health.officer.demo@example.com", "9810000105", "Kavitha Menon", "OFF-DEMO-HL", "District Health Officer", "HEALTH", "NORTH"),
    ],
    "employees": [
        ("water.emp1.demo@example.com", "9810000201", "Ramesh Babu", "EMP-DEMO-WT1", "Pipeline Technician", "WATER", "NORTH"),
        ("water.emp2.demo@example.com", "9810000202", "Swathi Reddy", "EMP-DEMO-WT2", "Water Quality Inspector", "WATER", "NORTH"),
        ("electrical.emp1.demo@example.com", "9810000203", "Harish Sharma", "EMP-DEMO-EL1", "Lineman Supervisor", "ELECTRICITY", "SOUTH"),
        ("electrical.emp2.demo@example.com", "9810000204", "Deepak Verma", "EMP-DEMO-EL2", "Substation Technician", "ELECTRICITY", "SOUTH"),
        ("sanitation.emp1.demo@example.com", "9810000205", "Latha Kumari", "EMP-DEMO-SN1", "Sanitation Inspector", "SANITATION", "EAST"),
        ("sanitation.emp2.demo@example.com", "9810000206", "Gopal Krishna", "EMP-DEMO-SN2", "Ward Cleaning Supervisor", "SANITATION", "EAST"),
        ("roads.emp1.demo@example.com", "9810000207", "Mallika Devi", "EMP-DEMO-RD1", "Civil Site Inspector", "ROADS", "WEST"),
        ("roads.emp2.demo@example.com", "9810000208", "Aarav Patel", "EMP-DEMO-RD2", "Road Crew Lead", "ROADS", "WEST"),
        ("health.emp1.demo@example.com", "9810000209", "Padma Latha", "EMP-DEMO-HL1", "Public Health Inspector", "HEALTH", "NORTH"),
        ("health.emp2.demo@example.com", "9810000210", "Nikhil Joshi", "EMP-DEMO-HL2", "Vector Control Lead", "HEALTH", "NORTH"),
    ],
    "citizens": [
        ("citizen.en.demo@example.com", "9810000301", "Aarav Mehta", "en", "NORTH"),
        ("citizen.te.demo@example.com", "9810000302", "Keerthi Naidu", "te", "NORTH"),
        ("citizen.hi.demo@example.com", "9810000303", "Pooja Sharma", "hi", "SOUTH"),
        ("citizen.ta.demo@example.com", "9810000304", "Karthik Sundaram", "ta", "EAST"),
        ("citizen.kn.demo@example.com", "9810000305", "Mallika Gowda", "kn", "WEST"),
    ],
}


def _generate_strong_password(prefix: str = "Smx") -> str:
    """Generate a unique development/demo password with upper, lower, digit, and symbol."""
    chars = string.ascii_letters + string.digits
    tail = "".join(secrets.choice(chars) for _ in range(8))
    return f"{prefix}@{tail}9!"


def _ensure_user(db, *, email: str, mobile: str, full_name: str, role: str, lang: str, password: str, created_creds: list, label: str) -> User:
    existing = db.query(User).filter(User.email == email).first()
    if existing:
        return existing
    if mobile and db.query(User).filter(User.mobile == mobile).first():
        mobile = None
    u = User(
        email=email,
        mobile=mobile,
        full_name=full_name,
        password_hash=hash_password(password),
        role=role,
        is_active=True,
        is_demo=True,
        must_change_password=True,
        preferred_language=lang,
        consent_accepted=True,
        consent_accepted_at=utcnow(),
    )
    db.add(u)
    db.flush()
    created_creds.append((label, role, email, password))
    return u


def _write_credentials_file(creds_path: Path, creds: List[Tuple[str, str, str, str]]) -> None:
    lines = [
        "# SAMADHANX Local Development Demo Credentials",
        "",
        "> **WARNING — DEVELOPMENT / DEMO ONLY**",
        "> - This file is gitignored and must **never** be committed or deployed publicly.",
        "> - Every account below uses a reserved `example.com` email address and a freshly generated bcrypt-hashed password.",
        "> - All seeded demo accounts are marked `is_demo=True` and `must_change_password=True`.",
        "> - **Change all passwords or remove demo accounts before any production use.**",
        "",
        "## How to Use",
        "1. Start the SAMADHANX server locally (`uvicorn backend.main:app --reload`).",
        "2. Open `/login` in your browser.",
        "3. Enter any Email and Password from the table below.",
        "4. After signing in, change the password via the Profile page before any real usage.",
        "",
        "## Generated Demo Accounts",
        "",
        "| Department / Scope | Role | Email | Password |",
        "|--------------------|------|-------|----------|",
    ]
    for label, role, email, pw in creds:
        lines.append(f"| {label} | `{role}` | `{email}` | `{pw}` |")
    lines.append("")
    creds_path.write_text("\n".join(lines), encoding="utf-8")


def seed_demo_portal(force_demo: bool = False) -> None:
    if settings.APP_ENV.lower() == "production" and not force_demo:
        raise RuntimeError(
            "Refusing to seed demo accounts/complaints when APP_ENV=production. "
            "Pass --force-demo only in an isolated demo environment."
        )

    run_migrations()
    db = SessionLocal()
    created_creds: List[Tuple[str, str, str, str]] = []
    complaints_created_per_officer: Dict[str, int] = {}

    try:
        depts = {d.code: d for d in db.query(Department).all()}
        regions = {r.code: r for r in db.query(Region).all()}
        default_region = regions.get("NORTH") or next(iter(regions.values()))
        categories = {c.code: c for c in db.query(ComplaintCategory).all()}

        # Build realistic locality pool from DB hierarchy
        loc_pool = []
        for v in db.query(Village).limit(60).all():
            m = db.query(Mandal).filter(Mandal.id == v.mandal_id).first()
            d = db.query(District).filter(District.id == m.district_id).first() if m else None
            if m and d:
                loc_pool.append((d.state, d.id, d.name, m.id, m.name, v.id, v.name, d.region_id or default_region.id))
        if not loc_pool:
            loc_pool.append(("Andhra Pradesh", None, "Visakhapatnam", None, "Visakhapatnam Rural", None, "Madhurawada", default_region.id))

        # 1. Seed example.com demo accounts (never overwrite existing accounts)
        for email, mob, name, lang in DEMO_ACCOUNTS_SPEC["admins"]:
            pw = _generate_strong_password("Adm")
            _ensure_user(db, email=email, mobile=mob, full_name=name, role="admin", lang=lang, password=pw, created_creds=created_creds, label="State Administration")

        for email, mob, name, emp_code, desig, dcode, rcode in DEMO_ACCOUNTS_SPEC["officers"]:
            dept = depts.get(dcode)
            reg = regions.get(rcode) or default_region
            if not dept:
                continue
            pw = _generate_strong_password("Off")
            u = _ensure_user(db, email=email, mobile=mob, full_name=name, role="officer", lang="en", password=pw, created_creds=created_creds, label=dept.name)
            if not db.query(OfficerProfile).filter(OfficerProfile.user_id == u.id).first():
                code = emp_code if not db.query(OfficerProfile).filter(OfficerProfile.employee_code == emp_code).first() else f"{emp_code}-{u.id}"
                db.add(OfficerProfile(
                    user_id=u.id,
                    employee_code=code,
                    designation=desig,
                    department_id=dept.id,
                    region_id=reg.id,
                    is_available=True,
                ))
                db.flush()

        for email, mob, name, emp_code, desig, dcode, rcode in DEMO_ACCOUNTS_SPEC["employees"]:
            dept = depts.get(dcode)
            reg = regions.get(rcode) or default_region
            if not dept:
                continue
            pw = _generate_strong_password("Emp")
            u = _ensure_user(db, email=email, mobile=mob, full_name=name, role="employee", lang="en", password=pw, created_creds=created_creds, label=dept.name)
            emp = db.query(DepartmentEmployee).filter(DepartmentEmployee.employee_code == emp_code).first()
            if not emp:
                emp = DepartmentEmployee(
                    employee_code=emp_code,
                    full_name=name,
                    email=email,
                    mobile=mob,
                    designation=desig,
                    department_id=dept.id,
                    region_id=reg.id,
                    user_id=u.id,
                    is_available=True,
                    is_active=True,
                )
                db.add(emp)
                db.flush()
            elif not emp.user_id:
                emp.user_id = u.id

        demo_citizens: List[User] = []
        for email, mob, name, lang, rcode in DEMO_ACCOUNTS_SPEC["citizens"]:
            reg = regions.get(rcode) or default_region
            pw = _generate_strong_password("Cit")
            u = _ensure_user(db, email=email, mobile=mob, full_name=name, role="citizen", lang=lang, password=pw, created_creds=created_creds, label=f"Citizen ({lang.upper()})")
            if not db.query(CitizenProfile).filter(CitizenProfile.user_id == u.id).first():
                db.add(CitizenProfile(user_id=u.id, region_id=reg.id, state_name="Andhra Pradesh", address=f"Demo Colony, {reg.district or reg.name}"))
                db.flush()
            demo_citizens.append(u)

        db.commit()

        # 2. Create 24 realistic demo complaints for EVERY officer account in the DB
        all_officers = db.query(User).filter(User.role == "officer", User.is_active == True).order_by(User.id.asc()).all()
        now = utcnow()
        lang_names = {"en": "English", "te": "Telugu", "hi": "Hindi", "ta": "Tamil", "kn": "Kannada", "ml": "Malayalam", "mr": "Marathi", "bn": "Bengali"}

        for off_idx, officer in enumerate(all_officers):
            op = officer.officer_profile
            if not op or not op.department_id:
                continue
            dept = db.query(Department).filter(Department.id == op.department_id).first()
            if not dept:
                continue

            # Ensure at least 1 active employee exists for this department
            dept_emps = db.query(DepartmentEmployee).filter(
                DepartmentEmployee.department_id == dept.id,
                DepartmentEmployee.is_active == True,
            ).order_by(DepartmentEmployee.id.asc()).all()
            if not dept_emps:
                emp_code = f"EMP-{dept.code[:3]}-D{officer.id}"
                emp = DepartmentEmployee(
                    employee_code=emp_code,
                    full_name=f"{dept.code.title()} Field Officer",
                    designation="Field Engineer",
                    department_id=dept.id,
                    region_id=op.region_id or default_region.id,
                    officer_user_id=officer.id,
                    is_available=True,
                    is_active=True,
                )
                db.add(emp)
                db.flush()
                dept_emps = [emp]

            pool = COMPLAINT_TEMPLATES.get(dept.code) or FALLBACK_POOL.get(dept.code) or COMPLAINT_TEMPLATES["ROADS"]
            tag = f"{dept.code[:3]}{officer.id:02d}"
            created_for_off = 0

            # Flatten the exact 24 statuses
            statuses: List[str] = []
            for st_name, cnt in STATUS_MIX:
                statuses.extend([st_name] * cnt)

            for idx, target_status in enumerate(statuses):
                code = f"SMX-DEMO-{tag}-{idx + 1:03d}"
                if db.query(Complaint).filter(Complaint.complaint_code == code).first():
                    continue

                title, desc, priority, cat_code = pool[idx % len(pool)]
                citizen = demo_citizens[(off_idx + idx) % len(demo_citizens)]
                emp = dept_emps[idx % len(dept_emps)]
                state_n, dist_id, dist_n, mand_id, mand_n, vill_id, vill_n, loc_reg_id = loc_pool[(off_idx * 7 + idx) % len(loc_pool)]
                cat = categories.get(cat_code)

                age_days = 2 + (idx % 18)
                created_at = now - timedelta(days=age_days, hours=(idx * 3) % 24)
                due_date = created_at + timedelta(days=dept.sla_days or 7)
                resolved_at = (created_at + timedelta(days=min(age_days - 1, 4))) if target_status == "Citizen-Verified Resolved" else None

                comp = Complaint(
                    complaint_code=code,
                    citizen_id=citizen.id,
                    title=title,
                    original_description=f"{desc} (Locality: {vill_n}, {mand_n}.)",
                    declared_language=citizen.preferred_language or "en",
                    submitted_language="en",
                    translated_description=desc,
                    translation_provider="none",
                    translation_status="not_needed",
                    contact_phone=citizen.mobile,
                    contact_email=citizen.email,
                    region_id=op.region_id or loc_reg_id,
                    state_name=state_n,
                    district_id=dist_id,
                    district_name=dist_n,
                    mandal_id=mand_id,
                    mandal_name=mand_n,
                    village_id=vill_id,
                    village_name=vill_n,
                    location_text=f"{vill_n}, {mand_n}, {dist_n}",
                    category_id=cat.id if cat else None,
                    department_id=dept.id,
                    assigned_officer_id=officer.id,
                    assigned_employee_id=emp.id,
                    status=target_status,
                    priority=priority,
                    reopen_count=1 if target_status == "Reopened" else 0,
                    is_overdue=bool(due_date < now and target_status not in ("Citizen-Verified Resolved", "Awaiting Citizen Verification", "Rejected")),
                    is_demo=True,
                    due_date=due_date,
                    estimated_resolution_date=due_date,
                    resolved_at=resolved_at,
                    last_public_note=f"Demo record — status: {target_status}",
                    created_at=created_at,
                    updated_at=now - timedelta(hours=idx % 12),
                )
                db.add(comp)
                db.flush()

                # AI Analysis record for complete analytics consistency
                db.add(ComplaintAIAnalysis(
                    complaint_id=comp.id,
                    detected_language="en",
                    language_name=lang_names.get("en", "English"),
                    language_confidence=0.98,
                    normalized_text=desc,
                    summary=title,
                    predicted_category_id=cat.id if cat else None,
                    predicted_category_name=cat.name if cat else dept.name,
                    category_confidence=0.89,
                    classification_explanation=f"Matched to {dept.name} (seeded demo complaint).",
                    recommended_department_id=dept.id,
                    recommended_department_name=dept.name,
                    suggested_priority=priority,
                    priority_reason="Based on service impact and safety priority.",
                    routing_decision="auto_assigned",
                    processing_mode="demo_seed",
                    model_name="demo_seed",
                    is_fallback=False,
                    resolution_quality_status="looks_relevant" if target_status in ("Awaiting Citizen Verification", "Citizen-Verified Resolved") else "not_checked",
                    analyzed_at=created_at + timedelta(minutes=2),
                ))

                # Assignment record (valid officer & employee)
                db.add(ComplaintAssignment(
                    complaint_id=comp.id,
                    department_id=dept.id,
                    region_id=comp.region_id,
                    officer_id=officer.id,
                    employee_id=emp.id,
                    assigned_by_id=officer.id,
                    assignment_type="officer_to_employee",
                    employee_status=(
                        "Completed" if target_status in ("Awaiting Officer Approval", "Awaiting Citizen Verification", "Citizen-Verified Resolved")
                        else "Working" if target_status in ("In Progress", "Reopened")
                        else "Assigned"
                    ),
                    work_notes=f"Assigned to {emp.full_name} ({emp.designation}) in {dept.name}.",
                    reason=f"Assigned to {dept.name} — {officer.full_name}.",
                    is_current=True,
                    created_at=created_at + timedelta(hours=1),
                ))

                # Consistent chronological status history
                db.add(ComplaintStatusHistory(
                    complaint_id=comp.id, from_status=None, to_status="Submitted",
                    changed_by_id=citizen.id, changed_by_role="citizen",
                    note="Complaint submitted by citizen.", is_public=True, created_at=created_at,
                ))
                if target_status != "Submitted":
                    db.add(ComplaintStatusHistory(
                        complaint_id=comp.id, from_status="Submitted", to_status="Assigned",
                        changed_by_id=officer.id, changed_by_role="officer",
                        note=f"Assigned to {dept.name} and officer {officer.full_name}.",
                        is_public=True, created_at=created_at + timedelta(hours=2),
                    ))
                if target_status in ("In Progress", "Awaiting Officer Approval", "Awaiting Citizen Verification", "Citizen-Verified Resolved", "Reopened"):
                    db.add(ComplaintStatusHistory(
                        complaint_id=comp.id, from_status="Assigned", to_status="In Progress",
                        changed_by_id=officer.id, changed_by_role="officer",
                        note=f"Work started by field staff {emp.full_name}.",
                        is_public=True, created_at=created_at + timedelta(hours=6),
                    ))
                if target_status in ("Awaiting Officer Approval", "Awaiting Citizen Verification", "Citizen-Verified Resolved", "Reopened"):
                    db.add(ComplaintStatusHistory(
                        complaint_id=comp.id, from_status="In Progress", to_status="Awaiting Officer Approval",
                        changed_by_id=emp.user_id or officer.id, changed_by_role="employee" if emp.user_id else "officer",
                        note=f"Field completion report submitted by {emp.full_name}.",
                        is_public=True, created_at=created_at + timedelta(days=1),
                    ))
                    rec = ResolutionRecord(
                        complaint_id=comp.id,
                        submitted_by_officer_id=officer.id,
                        employee_id=emp.id,
                        explanation=f"Field team inspected {vill_n} and completed corrective work for '{title.lower()}'. Site verified operational.",
                        action_taken=f"Resolved on site by {emp.full_name} ({dept.name}).",
                        work_completed=f"Completed repair/service work for {title.lower()} at {vill_n}.",
                        remarks="Photo verification pending/completed per field SOP.",
                        resolution_date=created_at + timedelta(days=1),
                        submission_type="employee_submission",
                        approval_status="pending" if target_status == "Awaiting Officer Approval" else "approved",
                        approved_by_officer_id=None if target_status == "Awaiting Officer Approval" else officer.id,
                        approved_at=None if target_status == "Awaiting Officer Approval" else created_at + timedelta(days=1, hours=4),
                        submitted_by_employee_name=emp.full_name,
                        citizen_verified=(target_status == "Citizen-Verified Resolved"),
                        created_at=created_at + timedelta(days=1),
                    )
                    db.add(rec)
                if target_status in ("Awaiting Citizen Verification", "Citizen-Verified Resolved", "Reopened"):
                    db.add(ComplaintStatusHistory(
                        complaint_id=comp.id, from_status="Awaiting Officer Approval", to_status="Awaiting Citizen Verification",
                        changed_by_id=officer.id, changed_by_role="officer",
                        note="Completed work approved by officer. Waiting for citizen confirmation.",
                        is_public=True, created_at=created_at + timedelta(days=1, hours=4),
                    ))
                if target_status == "Citizen-Verified Resolved":
                    db.add(ComplaintStatusHistory(
                        complaint_id=comp.id, from_status="Awaiting Citizen Verification", to_status="Citizen-Verified Resolved",
                        changed_by_id=citizen.id, changed_by_role="citizen",
                        note="Citizen confirmed that the problem is solved.",
                        is_public=True, created_at=resolved_at or (created_at + timedelta(days=2)),
                    ))
                    db.add(CitizenVerification(
                        complaint_id=comp.id, citizen_id=citizen.id, is_resolved=True,
                        satisfaction_rating=4 + (idx % 2),
                        feedback_comment="Checked on site and confirmed the issue is resolved.",
                        created_at=resolved_at or (created_at + timedelta(days=2)),
                    ))
                if target_status == "Reopened":
                    db.add(ComplaintStatusHistory(
                        complaint_id=comp.id, from_status="Awaiting Citizen Verification", to_status="Reopened",
                        changed_by_id=citizen.id, changed_by_role="citizen",
                        note="Issue returned after temporary fix. Sent back to department for further attention.",
                        is_public=True, created_at=created_at + timedelta(days=2),
                    ))
                    db.add(CitizenVerification(
                        complaint_id=comp.id, citizen_id=citizen.id, is_resolved=False,
                        reopen_reason="The problem reoccurred the next day and needs permanent repair.",
                        created_at=created_at + timedelta(days=2),
                    ))
                    db.add(ComplaintResponse(
                        complaint_id=comp.id, author_id=citizen.id, author_role="citizen",
                        response_type="reopen_reason",
                        message="The problem reoccurred after the initial repair. Please inspect permanently.",
                        is_internal=False, created_at=created_at + timedelta(days=2),
                    ))

                created_for_off += 1

            complaints_created_per_officer[f"{officer.email} ({dept.code})"] = created_for_off

        db.commit()

        # Write local gitignored credentials file ONLY if new accounts were generated
        creds_path = ROOT / "demo_credentials.local.md"
        if created_creds:
            _write_credentials_file(creds_path, created_creds)

        print("Demo portal seeding complete.")
        print(f"New demo accounts created: {len(created_creds)}")
        if created_creds:
            print(f"Credentials written to: {creds_path} (gitignored — do NOT commit)")
        print("Demo complaints created per officer:")
        for k, v in complaints_created_per_officer.items():
            print(f"  - {k}: {v}")
    finally:
        db.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Seed development/demo accounts and complaints for SAMADHANX.")
    parser.add_argument("--force-demo", action="store_true", help="Allow running even if APP_ENV=production.")
    args = parser.parse_args()
    seed_demo_portal(force_demo=args.force_demo)
