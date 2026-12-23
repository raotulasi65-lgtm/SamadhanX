"""
Seed fictional demo data for SAMADHANX.
ALL accounts, departments, regions, and complaints created here are SYNTHETIC DEMO DATA.
"""
import json
import sys
from datetime import timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from backend.auth import hash_password
from backend.database import Base, SessionLocal, engine
from backend.models import (
    CitizenProfile,
    Complaint,
    ComplaintCategory,
    Department,
    OfficerProfile,
    Region,
    SystemSetting,
    User,
    utcnow,
)
from backend.services.complaint_service import (
    citizen_verify_resolution,
    submit_and_analyze_complaint,
    submit_resolution,
    update_complaint_status,
)

DEMO_DEPARTMENTS = [
    ("ROADS", "Roads & Civic Works (Demo)", "Maintenance of public roads, potholes, footpaths, and street surfaces.", "roads@samadhanx.demo", "1800-000-0101", 7),
    ("WATER", "Water Supply Board (Demo)", "Potable drinking water supply, pipelines, overhead tanks, and leakages.", "water@samadhanx.demo", "1800-000-0102", 5),
    ("ELECTRICITY", "Power Distribution Utility (Demo)", "Electricity outages, fallen wires, transformers, and voltage issues.", "power@samadhanx.demo", "1800-000-0103", 3),
    ("SANITATION", "Sanitation & Waste Management (Demo)", "Garbage collection, street sweeping, solid waste bins, and cleanliness.", "sanitation@samadhanx.demo", "1800-000-0104", 3),
    ("DRAINAGE", "Drainage & Sewerage Cell (Demo)", "Stormwater drains, sewer blockages, manholes, and waterlogging.", "drainage@samadhanx.demo", "1800-000-0105", 5),
    ("LIGHTING", "Municipal Street Lighting (Demo)", "Public streetlights, dark lanes, timers, and lamp pole repairs.", "lighting@samadhanx.demo", "1800-000-0106", 4),
    ("HEALTH", "Public Health Services (Demo)", "Community clinics, mosquito fogging, sanitation health hazards.", "health@samadhanx.demo", "1800-000-0107", 5),
    ("TRANSPORT", "Public Transport Division (Demo)", "Demo bus stops, commuter facilities, and local transit issues.", "transport@samadhanx.demo", "1800-000-0108", 7),
    ("SERVICES", "Citizen Service Facilitation (Demo)", "Delays in demo certificates, pensions, ration cards, and queues.", "services@samadhanx.demo", "1800-000-0109", 10),
    ("INFRA", "Public Infrastructure Wing (Demo)", "Community parks, public libraries, schools, walls, and bridges.", "infra@samadhanx.demo", "1800-000-0110", 10),
]

DEMO_REGIONS = [
    ("NORTH", "North Demo Zone", "Metro North District", "Demo State", "Zone-A", 17.4850, 78.4100),
    ("SOUTH", "South Demo Zone", "Metro South District", "Demo State", "Zone-B", 17.3450, 78.4700),
    ("EAST", "East Demo Zone", "Metro East District", "Demo State", "Zone-C", 17.4100, 78.5500),
    ("WEST", "West Demo Zone", "Metro West District", "Demo State", "Zone-D", 17.4485, 78.3750),
]

DEMO_CATEGORIES = [
    (
        "ROADS_POTHOLES", "Roads and Potholes", "Damaged roads, potholes, broken asphalt, uneven footpaths",
        "ROADS", "High", 7,
        [
            "road damaged big pothole asphalt broken accident risk",
            "రోడ్డుపై పెద్ద గుంతలు రహదారి మరమ్మత్తు ప్రమాదాలు",
            "सड़क टूट गई है बड़ा गड्ढा मरम्मत दुर्घटना",
        ],
    ),
    (
        "WATER_SUPPLY", "Water Supply", "No drinking water, pipeline leak, low pressure, dirty tap water",
        "WATER", "High", 5,
        [
            "no drinking water supply pipeline leakage tap water dirty low pressure",
            "తాగునీరు రావడం లేదు పైపు పగిలిపోయింది నీటి సరఫరా లేదు నల్లా",
            "पीने का पानी नहीं आ रहा पाइप लाइन टूटी नल में गंदा पानी",
        ],
    ),
    (
        "ELECTRICITY", "Electricity", "Power cut, fallen live wire, sparking transformer, voltage fluctuation",
        "ELECTRICITY", "Urgent", 3,
        [
            "power cut electricity outage transformer spark fallen electric wire voltage",
            "కరెంట్ లేదు విద్యుత్ సరఫరా నిలిచిపోయింది వైర్ తెగి పడింది ట్రాన్స్ఫార్మర్",
            "बिजली कटौती करंट नहीं आ रहा तार टूट गया ट्रांसफार्मर खराब",
        ],
    ),
    (
        "SANITATION", "Sanitation and Waste Management", "Garbage pile, overflowing dustbin, waste not collected, dirty street",
        "SANITATION", "Medium", 3,
        [
            "garbage pile not collected overflowing dustbin waste sanitation sweeping",
            "చెత్త కుప్ప ఎత్తడం లేదు చెత్తబుట్ట నిండిపోయింది శుభ్రత లేదు",
            "कचरा नहीं उठाया जा रहा कूड़ा जमा है सफाई नहीं हो रही गंदगी",
        ],
    ),
    (
        "DRAINAGE", "Drainage and Sewage", "Blocked drain, overflowing sewage, open manhole, waterlogging",
        "DRAINAGE", "High", 5,
        [
            "drainage blocked sewage overflow open manhole dirty waterlogging gutter",
            "మురుగునీరు పొంగుతోంది డ్రైనేజ్ జామ్ మ్యాన్ హోల్ తెరిచి ఉంది",
            "नाली जाम सीवेज ओवरफ्लो खुला मैनहोल गंदा पानी जलभराव",
        ],
    ),
    (
        "STREETLIGHTS", "Streetlights", "Streetlight not working, dark road at night, broken lamp pole",
        "LIGHTING", "Medium", 4,
        [
            "streetlights not working lamp broken dark lane unsafe at night",
            "వీధి దీపాలు వెలగడం లేదు రాత్రి చీకటిగా ఉంది లైట్లు పనిచేయడం లేదు",
            "स्ट्रीट लाइट बंद है सड़क पर अंधेरा है बत्ती खराब है",
        ],
    ),
    (
        "PUBLIC_HEALTH", "Public Health Services", "Mosquito breeding, fogging needed, clinic medicine shortage",
        "HEALTH", "High", 5,
        [
            "mosquito fogging dengue clinic medicine doctor shortage health hazard",
            "దోమలు ఎక్కువయ్యాయి ఫాగింగ్ చేయాలి ఆసుపత్రిలో మందులు లేవు",
            "मच्छर बढ़ गए हैं फॉगिंग की जरूरत अस्पताल में दवाइयां नहीं",
        ],
    ),
    (
        "PUBLIC_TRANSPORT", "Public Transport", "Bus stop shelter broken, irregular buses, commuter issue",
        "TRANSPORT", "Low", 7,
        [
            "bus stop broken irregular public transport bus delay commuter shelter",
            "బస్సు స్టాప్ పాడైంది బస్సులు సమయానికి రావడం లేదు రవాణా సమస్య",
            "बस स्टॉप टूटा है बस समय पर नहीं आती सार्वजनिक परिवहन",
        ],
    ),
    (
        "GOV_DELAYS", "Government Service Delays", "Pending certificate, pension delay, ration card issue",
        "SERVICES", "Medium", 10,
        [
            "certificate delayed pension not received ration card application pending",
            "ధృవీకరణ పత్రం ఆలస్యం పెన్షన్ రాలేదు రేషన్ కార్డు పెండింగ్",
            "प्रमाणपत्र में देरी पेंशन नहीं मिली राशन कार्ड लंबित है",
        ],
    ),
    (
        "PUBLIC_INFRA", "Public Infrastructure", "Park maintenance, damaged library, school wall, bridge crack",
        "INFRA", "Medium", 10,
        [
            "public park damaged community building wall crack bridge school maintenance",
            "పార్క్ పాడైంది ప్రభుత్వ భవనం గోడ పగుళ్లు వంతెన మరమ్మత్తు",
            "पार्क खराब है सामुदायिक भवन दीवार दरार पुल मरम्मत",
        ],
    ),
    (
        "OTHER", "Other / Unclassified", "Unclear, miscellaneous, or unclassified civic grievance requiring human review",
        None, "Low", 7,
        ["other miscellaneous unclear general query feedback"],
    ),
]


def seed():
    Base.metadata.create_all(bind=engine)
    db = SessionLocal()
    try:
        if db.query(User).filter(User.email == "admin@samadhanx.demo").first():
            print("Demo data already seeded. Skipping duplicate seeding.")
            return

        # Departments
        dept_map = {}
        for code, name, desc, email, phone, sla in DEMO_DEPARTMENTS:
            d = Department(code=code, name=name, description=desc, contact_email=email, contact_phone=phone, sla_days=sla)
            db.add(d)
            db.flush()
            dept_map[code] = d

        # Regions
        reg_map = {}
        for code, name, dist, state, zone, lat, lng in DEMO_REGIONS:
            r = Region(code=code, name=name, district=dist, state=state, zone=zone, center_lat=lat, center_lng=lng)
            db.add(r)
            db.flush()
            reg_map[code] = r

        # Categories
        for code, name, desc, dept_code, pri, sla, examples in DEMO_CATEGORIES:
            c = ComplaintCategory(
                code=code,
                name=name,
                description=desc,
                department_id=dept_map[dept_code].id if dept_code else None,
                default_priority=pri,
                sla_days=sla,
                semantic_examples=json.dumps(examples, ensure_ascii=False),
            )
            db.add(c)

        # Admin account
        admin = User(
            email="admin@samadhanx.demo",
            mobile="9000000001",
            full_name="Ananya Rao (Demo Admin)",
            password_hash=hash_password("Admin@123"),
            role="admin",
            is_active=True,
            consent_accepted=True,
            consent_accepted_at=utcnow(),
        )
        db.add(admin)

        # Officers mapped across departments and regions
        officer_specs = [
            ("officer.roads@samadhanx.demo", "9000000101", "Rajesh Verma (Demo Officer)", "OFF-101", "Executive Engineer (Demo)", "ROADS", "NORTH"),
            ("officer.water@samadhanx.demo", "9000000102", "Lakshmi Devi (Demo Officer)", "OFF-102", "Water Works Officer (Demo)", "WATER", "SOUTH"),
            ("officer.power@samadhanx.demo", "9000000103", "Suresh Reddy (Demo Officer)", "OFF-103", "Assistant Engineer (Demo)", "ELECTRICITY", "EAST"),
            ("officer.drainage@samadhanx.demo", "9000000104", "Meera Nair (Demo Officer)", "OFF-104", "Drainage Inspector (Demo)", "DRAINAGE", "WEST"),
            ("officer.lighting@samadhanx.demo", "9000000105", "Vikram Singh (Demo Officer)", "OFF-105", "Lighting Supervisor (Demo)", "LIGHTING", "NORTH"),
        ]
        officers = {}
        for email, mob, name, code, desig, dcode, rcode in officer_specs:
            u = User(
                email=email,
                mobile=mob,
                full_name=name,
                password_hash=hash_password("Officer@123"),
                role="officer",
                is_active=True,
                consent_accepted=True,
                consent_accepted_at=utcnow(),
            )
            db.add(u)
            db.flush()
            db.add(OfficerProfile(
                user_id=u.id,
                employee_code=code,
                designation=desig,
                department_id=dept_map[dcode].id,
                region_id=reg_map[rcode].id,
                is_available=True,
            ))
            officers[dcode] = u

        # Citizens
        citizen_specs = [
            ("citizen1@samadhanx.demo", "9800000001", "Kiran Kumar (Demo Citizen)", "te", "NORTH", "Ward 8, Market Road"),
            ("citizen2@samadhanx.demo", "9800000002", "Priya Sharma (Demo Citizen)", "hi", "SOUTH", "Sector 4, Gandhi Nagar"),
            ("citizen3@samadhanx.demo", "9800000003", "Rohan Patel (Demo Citizen)", "en", "WEST", "Block B, Lakeview Colony"),
        ]
        citizens = []
        for email, mob, name, lang, rcode, addr in citizen_specs:
            u = User(
                email=email,
                mobile=mob,
                full_name=name,
                password_hash=hash_password("Citizen@123"),
                role="citizen",
                preferred_language=lang,
                is_active=True,
                consent_accepted=True,
                consent_accepted_at=utcnow(),
            )
            db.add(u)
            db.flush()
            db.add(CitizenProfile(user_id=u.id, region_id=reg_map[rcode].id, address=addr))
            citizens.append(u)

        # Default system settings
        db.add(SystemSetting(key="ai_confidence_threshold", value="0.42", description="Minimum semantic similarity for auto-routing."))
        db.add(SystemSetting(key="ai_duplicate_threshold", value="0.72", description="Similarity threshold for duplicate warnings."))
        db.add(SystemSetting(key="ai_resolution_relevance_threshold", value="0.32", description="Minimum relevance score for officer resolution."))
        db.add(SystemSetting(key="default_sla_days", value="7", description="Default SLA days."))
        db.commit()

        # Seed realistic multilingual complaints through the REAL AI pipeline
        c1 = submit_and_analyze_complaint(
            db, citizens[0], reg_map["NORTH"],
            title="Main Road Potholes (Telugu)",
            description="మా వీధిలోని ప్రధాన రోడ్డుపై పెద్ద గుంతలు ఏర్పడ్డాయి. వర్షం పడినప్పుడు నీరు నిలిచి వాహనదారులు ప్రమాదాలకు గురవుతున్నారు. దయచేసి వెంటనే రోడ్డు మరమ్మత్తు చేయండి.",
            location_text="Ward 8, Main Bazaar Road",
            landmark="Near Primary School",
            latitude=17.4865, longitude=78.4122,
            affected_people_estimate=180, issue_duration_days=12,
        )
        # Duplicate-like Telugu road complaint in same region to show clustering
        c2 = submit_and_analyze_complaint(
            db, citizens[1], reg_map["NORTH"],
            title="Damaged Road Potholes",
            description="మా వీధిలోని ప్రధాన రోడ్డుపై పెద్ద గుంతలు ఉన్నాయి. వాహనాలు నడపడం చాలా ప్రమాదకరంగా మారింది. రోడ్డు మరమ్మత్తు చేయండి.",
            location_text="Ward 8, Main Bazaar Road",
            latitude=17.4870, longitude=78.4129,
            affected_people_estimate=120, issue_duration_days=8,
        )
        # Hindi Water Supply complaint -> submitted resolution awaiting citizen verification
        c3 = submit_and_analyze_complaint(
            db, citizens[1], reg_map["SOUTH"],
            title="Drinking Water Pipeline Leak (Hindi)",
            description="हमारे मोहल्ले में पिछले पांच दिनों से पीने का पानी नहीं आ रहा है। नल की पाइप लाइन टूट गई है और लोगों को बहुत परेशानी हो रही है।",
            location_text="Sector 4, Gandhi Nagar",
            latitude=17.3472, longitude=78.4685,
            affected_people_estimate=90, issue_duration_days=5,
        )
        # English Streetlight complaint -> verified resolved
        c4 = submit_and_analyze_complaint(
            db, citizens[0], reg_map["NORTH"],
            title="Broken Streetlights Near Park",
            description="Six streetlights near the community park are not working for over a week. The lane is completely dark at night and unsafe for pedestrians.",
            location_text="Community Park Lane, North Zone",
            affected_people_estimate=60, issue_duration_days=9,
        )
        # English Drainage complaint (no GPS coordinates to demonstrate honest unmapped handling)
        c5 = submit_and_analyze_complaint(
            db, citizens[2], reg_map["WEST"],
            title="Overflowing Sewage & Open Manhole",
            description="Sewage drain is blocked and overflowing into the lane near Lakeview Colony. There is also an open manhole creating a serious accident danger for children.",
            location_text="Block B, Lakeview Colony",
            affected_people_estimate=150, issue_duration_days=4,
        )
        # English Electricity complaint
        c6 = submit_and_analyze_complaint(
            db, citizens[2], reg_map["EAST"],
            title="Sparking Transformer & Power Outage",
            description="Frequent electricity outage and sparking transformer near East Zone Market. Live electric wire appears loose and poses shock danger.",
            location_text="East Zone Market Cross Road",
            latitude=17.4125, longitude=78.5490,
            affected_people_estimate=250, issue_duration_days=2,
        )
        # Deliberately vague complaint to trigger Admin AI Review Queue
        c7 = submit_and_analyze_complaint(
            db, citizens[0], reg_map["SOUTH"],
            title="General Inquiry",
            description="Need someone from the local office to visit and look into an unusual neighborhood issue soon.",
            location_text="South Zone Main Circle",
        )

        # Advance workflows realistically
        update_complaint_status(db, c1, officers["ROADS"], "In Progress", "Field inspection team dispatched to assess pothole depth and material requirement.", True)
        # Set c5 overdue for realistic admin analytics
        c5.due_date = utcnow() - timedelta(days=2)
        c5.is_overdue = True
        db.commit()

        # Officer submits resolution on c3 -> Awaiting Citizen Verification
        submit_resolution(
            db, c3, officers["WATER"],
            explanation="Water supply pipeline leakage at Sector 4 Gandhi Nagar has been repaired and pressure tested. Regular drinking water supply restored to all households.",
            action_taken="Replaced 4-meter damaged pipe section and sealed joints.",
            preventive_steps="Scheduled pressure monitoring for 7 days.",
        )

        # Officer submits resolution on c4 -> Citizen verifies resolved
        submit_resolution(
            db, c4, officers["LIGHTING"],
            explanation="All six faulty streetlights along Community Park Lane were inspected and replaced with new LED fixtures. Automatic timer tested successfully at dusk.",
            action_taken="Replaced 6 LED streetlight lamps and wiring connectors.",
        )
        citizen_verify_resolution(
            db, c4, citizens[0],
            is_resolved=True, satisfaction_rating=5,
            feedback_comment="Checked at 8 PM tonight — all lights along the park lane are bright and working properly.",
        )

        print("SAMADHANX fictional demo data seeded successfully!")
        print("Created demo complaints:", [c.complaint_code for c in (c1, c2, c3, c4, c5, c6, c7)])
    finally:
        db.close()


if __name__ == "__main__":
    seed()
