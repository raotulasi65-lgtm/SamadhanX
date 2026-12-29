"""
Idempotent schema migration & reference data bootstrapper for SAMADHANX.
Safely adds missing columns to existing SQLite/PostgreSQL tables and ensures
new departments, categories, location hierarchies, and sample department
employees exist without deleting or overwriting existing records.
"""
import json
import logging
from sqlalchemy import inspect, text
from sqlalchemy.orm import Session

from backend.auth import hash_password
from backend.database import Base, SessionLocal, engine
from backend.models import (
    CitizenProfile,
    CitizenVerification,
    Complaint,
    ComplaintAIAnalysis,
    ComplaintAssignment,
    ComplaintCategory,
    ComplaintCluster,
    ComplaintStatusHistory,
    Department,
    DepartmentEmployee,
    District,
    DuplicateMatch,
    Mandal,
    OfficerProfile,
    Region,
    ResolutionRecord,
    User,
    Village,
    utcnow,
)

logger = logging.getLogger("samadhanx.migrations")

# (table_name, column_name, sql_definition_sqlite_compatible)
COLUMN_ADDITIONS = [
    # complaint_clusters
    ("complaint_clusters", "department_id", "INTEGER"),
    ("complaint_clusters", "locality_name", "VARCHAR(200)"),
    ("complaint_clusters", "priority", "VARCHAR(20) DEFAULT 'Medium'"),
    ("complaint_clusters", "officer_notified_at", "DATETIME"),
    # complaints
    ("complaints", "submitted_language", "VARCHAR(20)"),
    ("complaints", "translated_description", "TEXT"),
    ("complaints", "translation_provider", "VARCHAR(60)"),
    ("complaints", "translation_status", "VARCHAR(40)"),
    ("complaints", "contact_phone", "VARCHAR(25)"),
    ("complaints", "contact_email", "VARCHAR(255)"),
    ("complaints", "state_name", "VARCHAR(120)"),
    ("complaints", "district_id", "INTEGER"),
    ("complaints", "district_name", "VARCHAR(120)"),
    ("complaints", "mandal_id", "INTEGER"),
    ("complaints", "mandal_name", "VARCHAR(120)"),
    ("complaints", "village_id", "INTEGER"),
    ("complaints", "village_name", "VARCHAR(150)"),
    ("complaints", "department_hint_id", "INTEGER"),
    ("complaints", "assigned_employee_id", "INTEGER"),
    ("complaints", "delay_reason", "TEXT"),
    ("complaints", "delayed_notified_at", "DATETIME"),
    ("complaints", "deadline_alerted_at", "DATETIME"),
    ("complaints", "estimated_resolution_date", "DATETIME"),
    # complaint_assignments
    ("complaint_assignments", "employee_id", "INTEGER"),
    ("complaint_assignments", "employee_status", "VARCHAR(40)"),
    ("complaint_assignments", "work_notes", "TEXT"),
    # department_employees
    ("department_employees", "is_available", "BOOLEAN DEFAULT 1"),
    ("department_employees", "user_id", "INTEGER"),
    # citizen_profiles
    ("citizen_profiles", "state_name", "VARCHAR(120)"),
    ("citizen_profiles", "district_id", "INTEGER"),
    ("citizen_profiles", "mandal_id", "INTEGER"),
    ("citizen_profiles", "village_id", "INTEGER"),
    # resolution_records
    ("resolution_records", "work_completed", "TEXT"),
    ("resolution_records", "resolution_date", "DATETIME"),
    ("resolution_records", "remarks", "TEXT"),
    ("resolution_records", "submission_type", "VARCHAR(40) DEFAULT 'employee_submission'"),
    ("resolution_records", "approval_status", "VARCHAR(40) DEFAULT 'approved'"),
    ("resolution_records", "approved_by_officer_id", "INTEGER"),
    ("resolution_records", "approved_at", "DATETIME"),
    ("resolution_records", "review_reason", "TEXT"),
    ("resolution_records", "submitted_by_employee_name", "VARCHAR(150)"),
    # safe demo / security flags
    ("users", "is_demo", "BOOLEAN DEFAULT 0"),
    ("users", "must_change_password", "BOOLEAN DEFAULT 0"),
    ("users", "is_email_verified", "BOOLEAN DEFAULT 0"),
    ("users", "email_verified_at", "DATETIME"),
    ("complaints", "is_demo", "BOOLEAN DEFAULT 0"),
]

# Clean official names (remove "(Demo)" suffixes from existing rows idempotently)
CLEAN_DEPARTMENT_NAMES = {
    "ROADS": "Roads and Public Works Department",
    "WATER": "Water Supply Department",
    "ELECTRICITY": "Electrical Department",
    "SANITATION": "Municipal and Sanitation Department",
    "DRAINAGE": "Drainage and Sewerage Department",
    "LIGHTING": "Street Lighting Department",
    "HEALTH": "Health Department",
    "TRANSPORT": "Public Transport Department",
    "SERVICES": "Citizen Services Department",
    "INFRA": "Public Infrastructure Department",
    "EDUCATION": "Education Department",
    "SOCIAL_WELFARE": "Social Welfare Department",
    "POLICE": "Police Department",
}

CLEAN_REGION_NAMES = {
    "NORTH": ("North Zone", "Visakhapatnam", "Andhra Pradesh"),
    "SOUTH": ("South Zone", "NTR (Vijayawada)", "Andhra Pradesh"),
    "EAST": ("East Zone", "Guntur", "Andhra Pradesh"),
    "WEST": ("West Zone", "Tirupati", "Andhra Pradesh"),
}

CORE_REGIONS = [
    ("NORTH", "North Zone", "Visakhapatnam", "Andhra Pradesh", "Zone-A", 17.6868, 83.2185),
    ("SOUTH", "South Zone", "NTR (Vijayawada)", "Andhra Pradesh", "Zone-B", 16.5062, 80.6480),
    ("EAST", "East Zone", "Guntur", "Andhra Pradesh", "Zone-C", 16.3067, 80.4365),
    ("WEST", "West Zone", "Tirupati", "Andhra Pradesh", "Zone-D", 13.6288, 79.4192),
]

CORE_DEPARTMENTS = [
    ("ROADS", "Roads and Public Works Department", "Maintenance of public roads, potholes, footpaths, and street surfaces.", "roads@samadhanx.demo", "1800-000-0101", 7),
    ("WATER", "Water Supply Department", "Potable drinking water supply, pipelines, overhead tanks, and leakages.", "water@samadhanx.demo", "1800-000-0102", 5),
    ("ELECTRICITY", "Electrical Department", "Electricity outages, fallen wires, transformers, and voltage issues.", "power@samadhanx.demo", "1800-000-0103", 3),
    ("SANITATION", "Municipal and Sanitation Department", "Garbage collection, street sweeping, solid waste bins, and cleanliness.", "sanitation@samadhanx.demo", "1800-000-0104", 3),
    ("DRAINAGE", "Drainage and Sewerage Department", "Stormwater drains, sewer blockages, manholes, and waterlogging.", "drainage@samadhanx.demo", "1800-000-0105", 5),
    ("LIGHTING", "Street Lighting Department", "Public streetlights, dark lanes, timers, and lamp pole repairs.", "lighting@samadhanx.demo", "1800-000-0106", 4),
    ("HEALTH", "Health Department", "Community clinics, mosquito fogging, sanitation health hazards.", "health@samadhanx.demo", "1800-000-0107", 5),
    ("TRANSPORT", "Public Transport Department", "Bus stops, commuter facilities, and local transit issues.", "transport@samadhanx.demo", "1800-000-0108", 7),
    ("SERVICES", "Citizen Services Department", "Delays in certificates, pensions, ration cards, and queues.", "services@samadhanx.demo", "1800-000-0109", 10),
    ("INFRA", "Public Infrastructure Department", "Community parks, public libraries, schools, walls, and bridges.", "infra@samadhanx.demo", "1800-000-0110", 10),
]

CORE_CATEGORIES = [
    ("ROADS_POTHOLES", "Roads and Potholes", "Damaged roads, potholes, broken asphalt, uneven footpaths", "ROADS", "High", 7, ["road damaged big pothole asphalt broken accident risk"]),
    ("WATER_SUPPLY", "Water Supply", "No drinking water, pipeline leak, low pressure, dirty tap water", "WATER", "High", 5, ["no drinking water supply pipeline leakage tap water dirty low pressure"]),
    ("ELECTRICITY", "Electricity", "Power cut, fallen live wire, sparking transformer, voltage fluctuation", "ELECTRICITY", "Urgent", 3, ["power cut electricity outage transformer spark fallen electric wire voltage"]),
    ("SANITATION", "Sanitation and Waste Management", "Garbage pile, overflowing dustbin, waste not collected, dirty street", "SANITATION", "Medium", 3, ["garbage pile not collected overflowing dustbin waste sanitation sweeping"]),
    ("DRAINAGE", "Drainage and Sewage", "Blocked drain, overflowing sewage, open manhole, waterlogging", "DRAINAGE", "High", 5, ["drainage blocked sewage overflow open manhole dirty waterlogging gutter"]),
    ("STREETLIGHTS", "Streetlights", "Streetlight not working, dark road at night, broken lamp pole", "LIGHTING", "Medium", 4, ["streetlights not working lamp broken dark lane unsafe at night"]),
    ("PUBLIC_HEALTH", "Public Health Services", "Mosquito breeding, fogging needed, clinic medicine shortage", "HEALTH", "High", 5, ["mosquito fogging dengue clinic medicine doctor shortage health hazard"]),
    ("PUBLIC_TRANSPORT", "Public Transport", "Bus stop shelter broken, irregular buses, commuter issue", "TRANSPORT", "Low", 7, ["bus stop broken irregular public transport bus delay commuter shelter"]),
    ("GOV_DELAYS", "Government Service Delays", "Pending certificate, pension delay, ration card issue", "SERVICES", "Medium", 10, ["certificate delayed pension not received ration card application pending"]),
    ("PUBLIC_INFRA", "Public Infrastructure", "Park maintenance, damaged library, school wall, bridge crack", "INFRA", "Medium", 10, ["public park damaged community building wall crack bridge school maintenance"]),
    ("OTHER", "Other / Unclassified", "Unclear, miscellaneous, or unclassified civic grievance requiring human review", None, "Low", 7, ["other miscellaneous unclear general query feedback"]),
]

# Dedicated officer accounts for the 5 major departments
FIVE_DEPT_OFFICERS = [
    ("water.officer@samadhanx.gov", "9000100001", "Lakshmi Narayana", "OFF-WT-01", "Assistant Executive Engineer", "WATER", "NORTH"),
    ("electrical.officer@samadhanx.gov", "9000100002", "Suresh Reddy", "OFF-EL-01", "Divisional Electrical Engineer", "ELECTRICITY", "NORTH"),
    ("municipal.officer@samadhanx.gov", "9000100003", "Raghava Rao", "OFF-MN-01", "Municipal Sanitation Officer", "SANITATION", "NORTH"),
    ("roads.officer@samadhanx.gov", "9000100004", "Rajesh Verma", "OFF-RD-01", "Executive Engineer (PWD)", "ROADS", "NORTH"),
    ("health.officer@samadhanx.gov", "9000100005", "Dr. Kavitha Devi", "OFF-HL-01", "District Health Officer", "HEALTH", "NORTH"),
]

# Additional required departments & categories (added only if missing)
EXTRA_DEPARTMENTS = [
    ("EDUCATION", "Education Department", "Government schools, teacher attendance, classrooms, scholarships, and educational facilities.", "education@samadhanx.demo", "1800-000-0111", 7),
    ("SOCIAL_WELFARE", "Social Welfare Department", "Old-age pensions, ration cards, welfare benefits, and citizen subsidies.", "welfare@samadhanx.demo", "1800-000-0112", 10),
    ("POLICE", "Police Department", "Public safety, law and order, patrolling, traffic safety, and emergency police assistance.", "police@samadhanx.demo", "1800-000-0113", 2),
]

EXTRA_CATEGORIES = [
    (
        "EDUCATION",
        "Schools & Education",
        "Government schools, missing teachers, broken classrooms, mid-day meals, textbooks, scholarships",
        "EDUCATION",
        "Medium",
        7,
        [
            "school teacher absent classroom roof leaking students no books scholarship",
            "పాఠశాలలో ఉపాధ్యాయులు లేరు తరగతి గది పాడైంది విద్య స్కాలర్‌షిప్",
            "स्कूल में शिक्षक नहीं हैं कक्षा टूटी है शिक्षा छात्रवृत्ति",
            "பள்ளியில் ஆசிரியர் இல்லை வகுப்பறை சேதம் கல்வி",
            "ಶಾಲೆಯಲ್ಲಿ ಶಿಕ್ಷಕರಿಲ್ಲ ತರಗತಿ ಕೊಠಡಿ ಹಾಳಾಗಿದೆ ಶಿಕ್ಷಣ",
            "സ്കൂളിൽ അധ്യാപകരില്ല ക്ലാസ് റൂം തകർന്നു വിദ്യാഭ്യാസം",
            "शाळेत शिक्षक नाहीत वर्गखोली खराब शिक्षण",
            "স্কুলে শিক্ষক নেই শ্রেণিকক্ষ নষ্ট শিক্ষা",
        ],
    ),
    (
        "SOCIAL_WELFARE",
        "Pension, Ration & Welfare Benefits",
        "Pension delay, ration card issues, welfare scheme benefits, subsidy pending",
        "SOCIAL_WELFARE",
        "Medium",
        10,
        [
            "pension not received ration card issue welfare benefit subsidy pending",
            "పెన్షన్ రాలేదు రేషన్ కార్డు సమస్య సంక్షేమ పథకం సహాయం",
            "पेंशन नहीं मिली राशन कार्ड समस्या कल्याण योजना लाभ",
            "ஓய்வூதியம் வரவில்லை ரேஷன் கார்டு பிரச்சினை நலத்திட்டம்",
            "ಪಿಂಚಣಿ ಬಂದಿಲ್ಲ ರೇಷನ್ ಕಾರ್ಡ್ ಸಮಸ್ಯೆ ಕಲ್ಯಾಣ ಯೋಜನೆ",
            "പെൻഷൻ ലഭിച്ചില്ല റേഷൻ കാർഡ് പ്രശ്നം ക്ഷേമ പദ്ധതി",
            "पेन्शन मिळाले नाही रेशन कार्ड समस्या कल्याण योजना",
            "পেনশন আসেনি রেশন কার্ড সমস্যা কল্যাণ প্রকল্প",
        ],
    ),
    (
        "POLICE_SAFETY",
        "Police & Public Safety",
        "Public safety concern, theft, night patrolling, traffic hazard, harassment, emergency safety",
        "POLICE",
        "High",
        2,
        [
            "police public safety theft crime harassment patrol traffic danger",
            "పోలీసు భద్రత దొంగతనం ప్రమాదం రక్షణ గస్తీ",
            "पुलिस सुरक्षा चोरी अपराध गश्त खतरा",
            "காவல்துறை பாதுகாப்பு திருட்டு குற்றம் ரோந்து",
            "ಪೊಲೀಸ್ ಸುರಕ್ಷತೆ ಕಳ್ಳತನ ಅಪರಾಧ ಗಸ್ತು",
            "പോലീസ് സുരക്ഷ മോഷണം കുറ്റകൃത്യം പട്രോളിംഗ്",
            "पोलीस सुरक्षा चोरी गुन्हा गस्त",
            "পুলিশ নিরাপত্তা চুরি অপরাধ টহল",
        ],
    ),
]

# Realistic Indian State -> District -> Mandal -> Village demo hierarchy
LOCATION_SEED = [
    {
        "code": "VSP",
        "name": "Visakhapatnam",
        "state": "Andhra Pradesh",
        "region_code": "NORTH",
        "mandals": [
            ("Visakhapatnam Rural", [("Madhurawada", "530048"), ("PM Palem", "530041"), ("Kommadi", "530048"), ("Rushikonda", "530045")]),
            ("Gajuwaka", [("Gajuwaka Main", "530026"), ("Kurmannapalem", "530046"), ("Auto Nagar", "530012")]),
            ("Bheemunipatnam", [("Bheemili Town", "531163"), ("Tagarapuvalasa", "531162")]),
        ],
    },
    {
        "code": "VJA",
        "name": "NTR (Vijayawada)",
        "state": "Andhra Pradesh",
        "region_code": "SOUTH",
        "mandals": [
            ("Vijayawada Urban", [("Benz Circle", "520010"), ("Patamata", "520010"), ("Gunadala", "520004")]),
            ("Ibrahimpatnam", [("Ibrahimpatnam Town", "521456"), ("Kondapalli", "521228")]),
        ],
    },
    {
        "code": "GNT",
        "name": "Guntur",
        "state": "Andhra Pradesh",
        "region_code": "EAST",
        "mandals": [
            ("Guntur East", [("Arundelpet", "522002"), ("Brodipet", "522002"), ("Pattabhipuram", "522006")]),
            ("Mangalagiri", [("Mangalagiri Town", "522503"), ("Tadepalli", "522501")]),
        ],
    },
    {
        "code": "TPT",
        "name": "Tirupati",
        "state": "Andhra Pradesh",
        "region_code": "WEST",
        "mandals": [
            ("Tirupati Urban", [("Alipiri", "517507"), ("Korlagunta", "517501"), ("KT Road", "517501")]),
            ("Chandragiri", [("Chandragiri Town", "517101"), ("Renigunta", "517520")]),
            ("Srikalahasti", [("Srikalahasti Town", "517644"), ("Thottambedu", "517536")]),
        ],
    },
    {
        "code": "SKL",
        "name": "Srikakulam",
        "state": "Andhra Pradesh",
        "region_code": "NORTH",
        "mandals": [
            ("Srikakulam Urban", [("Srikakulam Town", "532001"), ("Arasavalli", "532001")]),
            ("Amadalavalasa", [("Amadalavalasa Town", "532185"), ("Ponduru", "532168")]),
        ],
    },
    {
        "code": "VZM",
        "name": "Vizianagaram",
        "state": "Andhra Pradesh",
        "region_code": "NORTH",
        "mandals": [
            ("Vizianagaram Urban", [("Fort Area", "535002"), ("Cantonment", "535003")]),
            ("Bobbili", [("Bobbili Town", "535558"), ("Salur", "535591")]),
        ],
    },
    {
        "code": "KKD",
        "name": "Kakinada",
        "state": "Andhra Pradesh",
        "region_code": "EAST",
        "mandals": [
            ("Kakinada Urban", [("Sarpavaram", "533005"), ("Jagannaickpur", "533002"), ("Bhanugudi", "533003")]),
            ("Samalkot", [("Samalkot Town", "533440"), ("Peddapuram", "533437")]),
        ],
    },
    {
        "code": "EGV",
        "name": "East Godavari (Rajamahendravaram)",
        "state": "Andhra Pradesh",
        "region_code": "EAST",
        "mandals": [
            ("Rajamahendravaram Urban", [("Danavaipeta", "533103"), ("Morampudi", "533107")]),
            ("Kovvur", [("Kovvur Town", "534350"), ("Nidadavole", "534301")]),
        ],
    },
    {
        "code": "ELR",
        "name": "Eluru",
        "state": "Andhra Pradesh",
        "region_code": "SOUTH",
        "mandals": [
            ("Eluru Urban", [("Powerpet", "534002"), ("Sanivarapupeta", "534003")]),
            ("Jangareddygudem", [("Jangareddygudem Town", "534447"), ("Chintalapudi", "534460")]),
        ],
    },
    {
        "code": "KRS",
        "name": "Krishna",
        "state": "Andhra Pradesh",
        "region_code": "SOUTH",
        "mandals": [
            ("Machilipatnam", [("Chilakalapudi", "521002"), ("Machilipatnam Town", "521001")]),
            ("Gudivada", [("Gudivada Town", "521301"), ("Pamarru", "521157")]),
        ],
    },
    {
        "code": "PKM",
        "name": "Prakasam (Ongole)",
        "state": "Andhra Pradesh",
        "region_code": "EAST",
        "mandals": [
            ("Ongole Urban", [("Ongole Town", "523001"), ("Kurnool Road", "523002")]),
            ("Markapur", [("Markapur Town", "523316"), ("Giddalur", "523357")]),
        ],
    },
    {
        "code": "NLR",
        "name": "SPSR Nellore",
        "state": "Andhra Pradesh",
        "region_code": "WEST",
        "mandals": [
            ("Nellore Urban", [("Magunta Layout", "524003"), ("Stonehousepet", "524002")]),
            ("Kavali", [("Kavali Town", "524201"), ("Atmakur", "524322")]),
        ],
    },
    {
        "code": "CTR",
        "name": "Chittoor",
        "state": "Andhra Pradesh",
        "region_code": "WEST",
        "mandals": [
            ("Chittoor Urban", [("Kattamanchi", "517001"), ("Greamspet", "517002")]),
            ("Madanapalle", [("Madanapalle Town", "517325"), ("Palamaner", "517408")]),
        ],
    },
    {
        "code": "ATP",
        "name": "Ananthapuramu",
        "state": "Andhra Pradesh",
        "region_code": "WEST",
        "mandals": [
            ("Ananthapuramu Urban", [("Sai Nagar", "515001"), ("Kamalanagar", "515001")]),
            ("Tadipatri", [("Tadipatri Town", "515411"), ("Gooty", "515401")]),
        ],
    },
    {
        "code": "KNL",
        "name": "Kurnool",
        "state": "Andhra Pradesh",
        "region_code": "WEST",
        "mandals": [
            ("Kurnool Urban", [("Budhawarapet", "518002"), ("Camp Area", "518002")]),
            ("Adoni", [("Adoni Town", "518301"), ("Yemmiganur", "518360")]),
        ],
    },
    {
        "code": "KDP",
        "name": "YSR Kadapa",
        "state": "Andhra Pradesh",
        "region_code": "WEST",
        "mandals": [
            ("Kadapa Urban", [("Nagarajupeta", "516001"), ("RIMS Area", "516002")]),
            ("Proddatur", [("Proddatur Town", "516360"), ("Pulivendula", "516390")]),
        ],
    },
    {
        "code": "HYD",
        "name": "Hyderabad",
        "state": "Telangana",
        "region_code": "NORTH",
        "mandals": [
            ("Kukatpally", [("KPHB Colony", "500072"), ("Moosapet", "500018")]),
            ("Serilingampally", [("Gachibowli", "500032"), ("Madhapur", "500081")]),
        ],
    },
    {
        "code": "CHN",
        "name": "Chennai",
        "state": "Tamil Nadu",
        "region_code": "SOUTH",
        "mandals": [
            ("Mylapore", [("Mylapore East", "600004"), ("Alwarpet", "600018")]),
            ("Adyar", [("Adyar Main", "600020"), ("Besant Nagar", "600090")]),
        ],
    },
    {
        "code": "BLR",
        "name": "Bengaluru Urban",
        "state": "Karnataka",
        "region_code": "WEST",
        "mandals": [
            ("Bengaluru East", [("Whitefield", "560066"), ("Indiranagar", "560038")]),
            ("Bengaluru South", [("Jayanagar", "560041"), ("Koramangala", "560034")]),
        ],
    },
]

DEMO_EMPLOYEES_BY_DEPT = {
    "ROADS": [
        ("EMP-RD-01", "Ramesh Naidu", "Assistant Engineer (Roads)", "ramesh.rd@samadhanx.gov", "9100001001"),
        ("EMP-RD-02", "Kavitha Rao", "Junior Civil Inspector", "kavitha.rd@samadhanx.gov", "9100001002"),
        ("EMP-RD-03", "Srinivasulu M", "Road Maintenance Supervisor", "srinivas.rd@samadhanx.gov", "9100001003"),
        ("EMP-RD-04", "Venkata Rao P", "Asphalt Crew Lead", "venkata.rd@samadhanx.gov", "9100001004"),
        ("EMP-RD-05", "Anand Kumar", "Site Survey Engineer", "anand.rd@samadhanx.gov", "9100001005"),
        ("EMP-RD-06", "Swapna Reddy", "Quality Control Inspector", "swapna.rd@samadhanx.gov", "9100001006"),
    ],
    "WATER": [
        ("EMP-WT-01", "Prasad Babu", "Pipeline Technician", "prasad.wt@samadhanx.gov", "9100002001"),
        ("EMP-WT-02", "Anitha Devi", "Water Quality Inspector", "anitha.wt@samadhanx.gov", "9100002002"),
        ("EMP-WT-03", "Venkatesh K", "Supply Line Supervisor", "venkatesh.wt@samadhanx.gov", "9100002003"),
        ("EMP-WT-04", "Bhaskar Rao", "Pump Station Operator", "bhaskar.wt@samadhanx.gov", "9100002004"),
        ("EMP-WT-05", "Narasimha M", "Valve Maintenance Lead", "narasimha.wt@samadhanx.gov", "9100002005"),
        ("EMP-WT-06", "Swathi Kumari", "Distribution Inspector", "swathi.wt@samadhanx.gov", "9100002006"),
    ],
    "ELECTRICITY": [
        ("EMP-EL-01", "Suresh Kumar", "Lineman Supervisor", "suresh.el@samadhanx.gov", "9100003001"),
        ("EMP-EL-02", "Deepak Verma", "Substation Technician", "deepak.el@samadhanx.gov", "9100003002"),
        ("EMP-EL-03", "Mohan Reddy", "Junior Electrical Engineer", "mohan.el@samadhanx.gov", "9100003003"),
        ("EMP-EL-04", "Ravi Teja", "Transformer Maintenance Lead", "ravi.el@samadhanx.gov", "9100003004"),
        ("EMP-EL-05", "Kiran Babu", "Pole Repair Technician", "kiran.el@samadhanx.gov", "9100003005"),
        ("EMP-EL-06", "Jyothi S", "Grid Fault Inspector", "jyothi.el@samadhanx.gov", "9100003006"),
    ],
    "SANITATION": [
        ("EMP-SN-01", "Raju Yadav", "Sanitation Inspector", "raju.sn@samadhanx.gov", "9100004001"),
        ("EMP-SN-02", "Latha Kumari", "Waste Collection Coordinator", "latha.sn@samadhanx.gov", "9100004002"),
        ("EMP-SN-03", "Gopal Krishna", "Ward Cleaning Supervisor", "gopal.sn@samadhanx.gov", "9100004003"),
        ("EMP-SN-04", "Saroja Devi", "Solid Waste Inspector", "saroja.sn@samadhanx.gov", "9100004004"),
        ("EMP-SN-05", "Naresh G", "Drainage Clearing Lead", "naresh.sn@samadhanx.gov", "9100004005"),
        ("EMP-SN-06", "Madhavi R", "Sanitation Field Officer", "madhavi.sn@samadhanx.gov", "9100004006"),
    ],
    "DRAINAGE": [
        ("EMP-DR-01", "Mahesh Sharma", "Drainage Maintenance Lead", "mahesh.dr@samadhanx.gov", "9100005001"),
        ("EMP-DR-02", "Sunitha Nair", "Sewerage Inspector", "sunitha.dr@samadhanx.gov", "9100005002"),
    ],
    "LIGHTING": [
        ("EMP-LT-01", "Harish G", "Streetlight Technician", "harish.lt@samadhanx.gov", "9100006001"),
        ("EMP-LT-02", "Pavan Kalyan R", "LED Maintenance Officer", "pavan.lt@samadhanx.gov", "9100006002"),
    ],
    "HEALTH": [
        ("EMP-HL-01", "Dr. Padma Latha", "Public Health Inspector", "padma.hl@samadhanx.gov", "9100007001"),
        ("EMP-HL-02", "Dr. Aravind K", "Medical Field Officer", "aravind.hl@samadhanx.gov", "9100007002"),
        ("EMP-HL-03", "Rekha Kumari", "Community Health Supervisor", "rekha.hl@samadhanx.gov", "9100007003"),
        ("EMP-HL-04", "Sandeep Kumar", "Vector Control Lead", "sandeep.hl@samadhanx.gov", "9100007004"),
        ("EMP-HL-05", "Vani Priya", "Clinic Inspection Officer", "vani.hl@samadhanx.gov", "9100007005"),
        ("EMP-HL-06", "Murthy Rao", "Sanitary Health Worker", "murthy.hl@samadhanx.gov", "9100007006"),
    ],
    "EDUCATION": [
        ("EMP-ED-01", "Narayana Murthy", "Mandal Education Officer", "narayana.ed@samadhanx.demo", "9100008001"),
    ],
    "SOCIAL_WELFARE": [
        ("EMP-SW-01", "Sujatha K", "Welfare Scheme Coordinator", "sujatha.sw@samadhanx.demo", "9100009001"),
    ],
    "POLICE": [
        ("EMP-PL-01", "SI Karthik Reddy", "Sub-Inspector (Public Safety)", "karthik.pl@samadhanx.demo", "9100010001"),
    ],
}


def _dialect_sql_def(sql_def: str, dialect_name: str) -> str:
    """Adapt SQLite-style column DDL to PostgreSQL safely."""
    if dialect_name == "postgresql":
        s = sql_def.replace("BOOLEAN DEFAULT 0", "BOOLEAN DEFAULT FALSE")
        s = s.replace("BOOLEAN DEFAULT 1", "BOOLEAN DEFAULT TRUE")
        s = s.replace("DATETIME", "TIMESTAMP")
        return s
    return sql_def


def run_migrations() -> None:
    """Create missing tables and safely add new nullable columns."""
    Base.metadata.create_all(bind=engine)

    insp = inspect(engine)
    existing_tables = set(insp.get_table_names())
    dialect_name = engine.dialect.name

    for table, col, sql_def in COLUMN_ADDITIONS:
        if table not in existing_tables:
            continue
        existing_cols = {c["name"] for c in insp.get_columns(table)}
        if col in existing_cols:
            continue
        adapted_def = _dialect_sql_def(sql_def, dialect_name)
        try:
            with engine.begin() as conn:
                conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {col} {adapted_def}"))
            logger.info("Added column %s.%s (%s)", table, col, adapted_def)
        except Exception as exc:
            logger.warning("Could not add column %s.%s: %s", table, col, exc)

    # Seed reference data idempotently
    db = SessionLocal()
    try:
        _ensure_reference_data(db)
        db.commit()
    except Exception as exc:
        db.rollback()
        logger.warning("Reference data bootstrap warning: %s", exc)
    finally:
        db.close()


def _ensure_reference_data(db: Session) -> None:
    from backend.config import settings
    # Always guarantee an active initial admin account exists (uses configurable env vars)
    if not db.query(User).filter(User.role == "admin", User.is_active == True).first():
        existing_admin = db.query(User).filter(User.email == settings.INITIAL_ADMIN_EMAIL).first()
        if existing_admin:
            existing_admin.role = "admin"
            existing_admin.is_active = True
        else:
            db.add(
                User(
                    email=settings.INITIAL_ADMIN_EMAIL,
                    full_name=settings.INITIAL_ADMIN_NAME,
                    password_hash=hash_password(settings.INITIAL_ADMIN_PASSWORD),
                    role="admin",
                    is_active=True,
                    consent_accepted=True,
                    consent_accepted_at=utcnow(),
                )
            )
        db.flush()

    # Bootstrap core regions, departments, and categories on an empty fresh database (e.g., Vercel/Supabase)
    if db.query(Region).count() == 0:
        for code, name, dist, state, zone, lat, lng in CORE_REGIONS:
            db.add(
                Region(
                    code=code,
                    name=name,
                    district=dist,
                    state=state,
                    zone=zone,
                    center_lat=lat,
                    center_lng=lng,
                    is_active=True,
                )
            )
        db.flush()

    existing_depts = {d.code: d for d in db.query(Department).all()}
    if not existing_depts:
        for code, name, desc, email, phone, sla in CORE_DEPARTMENTS:
            d = Department(
                code=code,
                name=name,
                description=desc,
                contact_email=email,
                contact_phone=phone,
                sla_days=sla,
                is_active=True,
            )
            db.add(d)
            db.flush()
            existing_depts[code] = d

    if db.query(ComplaintCategory).count() == 0:
        for code, name, desc, dept_code, pri, sla, examples in CORE_CATEGORIES:
            dept = existing_depts.get(dept_code) if dept_code else None
            db.add(
                ComplaintCategory(
                    code=code,
                    name=name,
                    description=desc,
                    department_id=dept.id if dept else None,
                    default_priority=pri,
                    sla_days=sla,
                    semantic_examples=json.dumps(examples, ensure_ascii=False),
                    is_active=True,
                )
            )
        db.flush()

    # 0. Remove "(Demo)" suffixes cleanly from departments and regions
    for code, clean_name in CLEAN_DEPARTMENT_NAMES.items():
        d = existing_depts.get(code)
        if d and ("(Demo)" in (d.name or "") or d.name != clean_name):
            conflict = db.query(Department).filter(Department.name == clean_name, Department.id != d.id).first()
            if not conflict:
                d.name = clean_name
    for r in db.query(Region).all():
        if r.code in CLEAN_REGION_NAMES:
            rname, dist_n, state_n = CLEAN_REGION_NAMES[r.code]
            if "(Demo)" in (r.name or "") or "Demo" in (r.name or "") or "Demo" in (r.state or ""):
                conflict = db.query(Region).filter(Region.name == rname, Region.id != r.id).first()
                if not conflict:
                    r.name = rname
                r.district = dist_n
                r.state = state_n

    # Also clean "(Demo ...)" labels from existing seeded user full names
    for u in db.query(User).all():
        if u.full_name and "(Demo" in u.full_name:
            u.full_name = u.full_name.split("(Demo")[0].strip()

    # 1. Extra departments
    for code, name, desc, email, phone, sla in EXTRA_DEPARTMENTS:
        if code not in existing_depts:
            # Also check by name
            by_name = db.query(Department).filter(Department.name == name).first()
            if by_name:
                existing_depts[code] = by_name
                continue
            d = Department(
                code=code,
                name=name,
                description=desc,
                contact_email=email,
                contact_phone=phone,
                sla_days=sla,
                is_active=True,
            )
            db.add(d)
            db.flush()
            existing_depts[code] = d

    # 2. Extra categories
    existing_cats = {c.code for c in db.query(ComplaintCategory).all()}
    for code, name, desc, dept_code, pri, sla, examples in EXTRA_CATEGORIES:
        if code not in existing_cats and not db.query(ComplaintCategory).filter(ComplaintCategory.name == name).first():
            dept = existing_depts.get(dept_code)
            db.add(
                ComplaintCategory(
                    code=code,
                    name=name,
                    description=desc,
                    department_id=dept.id if dept else None,
                    default_priority=pri,
                    sla_days=sla,
                    semantic_examples=json.dumps(examples, ensure_ascii=False),
                    is_active=True,
                )
            )

    # 3. Regions map for linking districts
    regions_by_code = {r.code: r for r in db.query(Region).all()}
    existing_districts = {d.code: d for d in db.query(District).all()}
    for spec in LOCATION_SEED:
        dist = existing_districts.get(spec["code"])
        if not dist:
            reg = regions_by_code.get(spec["region_code"])
            dist = District(
                code=spec["code"],
                name=spec["name"],
                state=spec["state"],
                region_id=reg.id if reg else None,
                is_active=True,
            )
            db.add(dist)
            db.flush()
            existing_districts[spec["code"]] = dist
        existing_mandals = {m.name: m for m in db.query(Mandal).filter(Mandal.district_id == dist.id).all()}
        for m_name, villages in spec["mandals"]:
            mandal = existing_mandals.get(m_name)
            if not mandal:
                mandal = Mandal(district_id=dist.id, name=m_name, is_active=True)
                db.add(mandal)
                db.flush()
                existing_mandals[m_name] = mandal
            existing_villages = {v.name for v in db.query(Village).filter(Village.mandal_id == mandal.id).all()}
            for v_name, pincode in villages:
                if v_name not in existing_villages:
                    db.add(Village(mandal_id=mandal.id, name=v_name, pincode=pincode, is_active=True))

    # 4. Demo department employees (linked to officers where available)
    existing_emp_codes = {e.employee_code for e in db.query(DepartmentEmployee).all()}
    officers_by_dept = {}
    for op in db.query(OfficerProfile).all():
        if op.department_id and op.department_id not in officers_by_dept:
            officers_by_dept[op.department_id] = op

    for dept_code, emp_list in DEMO_EMPLOYEES_BY_DEPT.items():
        dept = existing_depts.get(dept_code)
        if not dept:
            continue
        op = officers_by_dept.get(dept.id)
        for emp_code, full_name, desig, email, mobile in emp_list:
            if emp_code in existing_emp_codes:
                continue
            db.add(
                DepartmentEmployee(
                    employee_code=emp_code,
                    full_name=full_name,
                    designation=desig,
                    email=email,
                    mobile=mobile,
                    department_id=dept.id,
                    region_id=op.region_id if op else None,
                    officer_user_id=op.user_id if op else None,
                    is_available=True,
                    is_active=True,
                )
            )
            existing_emp_codes.add(emp_code)

    # 5. Ensure dedicated department officer login accounts exist for the 5 major departments
    for email, mobile, full_name, emp_code, desig, dcode, rcode in FIVE_DEPT_OFFICERS:
        dept = existing_depts.get(dcode)
        reg = regions_by_code.get(rcode)
        if not dept:
            continue
        u = db.query(User).filter(User.email == email).first()
        if not u:
            if db.query(User).filter(User.mobile == mobile).first():
                mobile = None
            u = User(
                email=email,
                mobile=mobile,
                full_name=full_name,
                password_hash=hash_password("Officer@123"),
                role="officer",
                is_active=True,
                is_email_verified=True,
                consent_accepted=True,
                consent_accepted_at=utcnow(),
            )
            db.add(u)
            db.flush()
        else:
            u.role = "officer"
            u.is_active = True
            if not u.password_hash:
                u.password_hash = hash_password("Officer@123")
        if not db.query(OfficerProfile).filter(OfficerProfile.user_id == u.id).first():
            if db.query(OfficerProfile).filter(OfficerProfile.employee_code == emp_code).first():
                emp_code = f"{emp_code}-{u.id}"
            db.add(
                OfficerProfile(
                    user_id=u.id,
                    employee_code=emp_code,
                    designation=desig,
                    department_id=dept.id,
                    region_id=reg.id if reg else None,
                    is_available=True,
                )
            )

    # 6. Ensure one field employee login per core department for end-to-end Submit Completed Work RBAC
    first_emp_by_dept = {
        "WATER": "EMP-WT-01",
        "ELECTRICITY": "EMP-EL-01",
        "SANITATION": "EMP-SN-01",
        "ROADS": "EMP-RD-01",
        "HEALTH": "EMP-HL-01",
    }
    for dcode, ecode in first_emp_by_dept.items():
        emp = db.query(DepartmentEmployee).filter(DepartmentEmployee.employee_code == ecode).first()
        if not emp or not emp.email:
            continue
        if emp.user_id:
            continue
        eu = db.query(User).filter(User.email == emp.email).first()
        if not eu:
            mob = emp.mobile if (emp.mobile and not db.query(User).filter(User.mobile == emp.mobile).first()) else None
            eu = User(
                email=emp.email,
                mobile=mob,
                full_name=emp.full_name,
                password_hash=hash_password("Employee@123"),
                role="employee",
                is_active=True,
                consent_accepted=True,
                consent_accepted_at=utcnow(),
            )
            db.add(eu)
            db.flush()
        emp.user_id = eu.id

    # 7. Seed demo citizen accounts + realistic per-department complaints & same-locality clusters
    #    ONLY when no complaints exist yet (never touches or duplicates existing complaints).
    _ensure_demo_users_and_clusters(db, existing_depts, regions_by_code)


def _ensure_demo_users_and_clusters(
    db: Session,
    existing_depts: dict,
    regions_by_code: dict,
) -> None:
    from datetime import timedelta
    from backend.services.ai_service import ai_engine

    demo_citizens_spec = [
        ("citizen.aarav@example.com", "9820000001", "Aarav Mehta", "en", "NORTH"),
        ("citizen.keerthi@example.com", "9820000002", "Keerthi Naidu", "te", "NORTH"),
        ("citizen.pooja@example.com", "9820000003", "Pooja Sharma", "hi", "SOUTH"),
        ("citizen.karthik@example.com", "9820000004", "Karthik Sundaram", "ta", "EAST"),
        ("citizen.mallika@example.com", "9820000005", "Mallika Gowda", "kn", "WEST"),
    ]
    citizens = []
    default_reg = regions_by_code.get("NORTH") or next(iter(regions_by_code.values()), None)
    for email, mobile, full_name, lang, rcode in demo_citizens_spec:
        u = db.query(User).filter(User.email == email).first()
        if not u:
            mob = mobile if not db.query(User).filter(User.mobile == mobile).first() else None
            reg = regions_by_code.get(rcode) or default_reg
            u = User(
                email=email,
                mobile=mob,
                full_name=full_name,
                password_hash=hash_password("Citizen@123"),
                role="citizen",
                is_active=True,
                is_demo=True,
                is_email_verified=True,
                preferred_language=lang,
                consent_accepted=True,
                consent_accepted_at=utcnow(),
            )
            db.add(u)
            db.flush()
            db.add(CitizenProfile(
                user_id=u.id,
                region_id=reg.id if reg else None,
                state_name=reg.state if reg else "Andhra Pradesh",
            ))
        citizens.append(u)

    if not citizens:
        return

    cats_by_code = {c.code: c for c in db.query(ComplaintCategory).all()}
    officers_by_dept = {}
    for op in db.query(OfficerProfile).all():
        if op.department_id and op.department_id not in officers_by_dept:
            officers_by_dept[op.department_id] = op.user_id
    emps_by_dept = {}
    for emp in db.query(DepartmentEmployee).all():
        if emp.department_id and emp.department_id not in emps_by_dept:
            emps_by_dept[emp.department_id] = emp

    # Each of the 5 core departments gets 10 complaints (50 total) from 5 different citizens:
    #   - 3 clustered complaints (same locality, same issue, 3 different citizens)
    #   - 2 Waiting for Citizen Approval (Awaiting Citizen Verification)
    #   - 3 Completed with past dates (Citizen-Verified Resolved)
    #   - 2 individual active complaints (Assigned / In Progress, varied AI priorities)
    dept_specs = [
        {
            "dept_code": "WATER",
            "cat_code": "WATER_SUPPLY",
            "region_code": "NORTH",
            "cluster_title": "Main Water Pipeline Burst — Madhurawada",
            "locality": "Madhurawada, Visakhapatnam",
            "district": "Visakhapatnam",
            "mandal": "Visakhapatnam (Rural)",
            "village": "Madhurawada",
            "clustered": [
                (0, "Main drinking water pipeline burst", "Main drinking water pipeline burst near Madhurawada bus stop, clean water gushing onto the road since morning.", "Assigned"),
                (1, "Water pipeline leak flooding street", "Drinking water supply pipe ruptured at Madhurawada junction; households have no morning tap water.", "In Progress"),
                (2, "No drinking water due to pipe burst", "Broken main water line in Madhurawada stopped drinking water supply for our entire lane for two days.", "Assigned"),
            ],
            "others": [
                (3, "Contaminated tap water near school", "Drinking water from the tap is muddy with sewage contamination smell; children at school are falling sick.", "Assigned", "Gajuwaka, Visakhapatnam", "Gajuwaka", 2),
                (4, "Notice board missing at water tank", "Routine maintenance schedule notice board at the community water tank is faded and needs repainting.", "In Progress", "Bheemunipatnam, Visakhapatnam", "Bheemunipatnam", 3),
                (0, "Valve chamber leakage repaired", "Underground gate valve chamber near PM Palem was leaking continuously.", "Awaiting Citizen Verification", "PM Palem, Visakhapatnam", "PM Palem", 4),
                (2, "Community borewell pump restored", "Neighborhood hand-pump and community borewell motor stopped working.", "Awaiting Citizen Verification", "Kommadi, Visakhapatnam", "Kommadi", 3),
                (1, "Broken community tap fixed", "Public drinking water tap near primary school was broken and wasting water.", "Citizen-Verified Resolved", "Rushikonda, Visakhapatnam", "Rushikonda", 12),
                (3, "Low water pressure resolved", "Overhead tank supply pressure dropped sharply for upper-floor households.", "Citizen-Verified Resolved", "Madhurawada, Visakhapatnam", "Madhurawada", 9),
                (4, "Cracked standpost riser pipe replaced", "Standpost riser pipe near bus shelter cracked and leaked.", "Citizen-Verified Resolved", "Auto Nagar, Visakhapatnam", "Auto Nagar", 7),
            ],
        },
        {
            "dept_code": "ELECTRICITY",
            "cat_code": "ELECTRICITY",
            "region_code": "NORTH",
            "cluster_title": "Sparking Transformer & Power Outage — Gajuwaka",
            "locality": "Gajuwaka, Visakhapatnam",
            "district": "Visakhapatnam",
            "mandal": "Gajuwaka",
            "village": "Gajuwaka",
            "clustered": [
                (1, "Sparking electric transformer hazard", "Distribution transformer near Gajuwaka market is sparking loudly and leaking oil; live wire danger.", "Assigned"),
                (2, "Frequent power outage from sparking transformer", "Power cut in Gajuwaka main road after the transformer started sparking and tripping repeatedly.", "In Progress"),
                (3, "Live electrical sparks near shops", "Electrical transformer at Gajuwaka junction emits sparks every evening causing voltage surge.", "Assigned"),
            ],
            "others": [
                (0, "Fallen live electric wire on road", "Live electric wire snapped and fell near pedestrians causing immediate electrocution danger.", "Assigned", "Madhurawada, Visakhapatnam", "Madhurawada", 1),
                (4, "Blinking streetlight outside park", "Corner LED street lamp outside the walking park blinks occasionally at night.", "In Progress", "Bheemunipatnam, Visakhapatnam", "Bheemunipatnam", 3),
                (1, "Broken fuse box cover replaced", "Roadside feeder pillar door was missing near the market.", "Awaiting Citizen Verification", "Kurmannapalem, Visakhapatnam", "Kurmannapalem", 4),
                (3, "Sagging overhead wire tightened", "Loose service wire was hanging low over the narrow street entrance.", "Awaiting Citizen Verification", "Gajuwaka, Visakhapatnam", "Gajuwaka", 3),
                (0, "Leaning electric pole straightened", "Concrete electricity pole tilted badly after strong winds.", "Citizen-Verified Resolved", "Bheemili, Visakhapatnam", "Bheemili", 14),
                (2, "Single-phase power outage restored", "Half the residential lane had a dead phase since midnight.", "Citizen-Verified Resolved", "Auto Nagar, Visakhapatnam", "Auto Nagar", 10),
                (4, "Dark lane LED lamps replaced", "Twelve LED pole lights along the walking stretch were off.", "Citizen-Verified Resolved", "Madhurawada, Visakhapatnam", "Madhurawada", 6),
            ],
        },
        {
            "dept_code": "SANITATION",
            "cat_code": "SANITATION",
            "region_code": "SOUTH",
            "cluster_title": "Overflowing Garbage & Blocked Drain — Benz Circle",
            "locality": "Benz Circle, Vijayawada",
            "district": "NTR",
            "mandal": "Vijayawada Central",
            "village": "Benz Circle",
            "clustered": [
                (2, "Overflowing garbage dump at Benz Circle", "Garbage pile not collected for four days near Benz Circle; foul smell and stray dogs around bins.", "Assigned"),
                (3, "Uncollected street waste pile", "Community dustbin at Benz Circle is overflowing onto the footpath blocking pedestrians.", "In Progress"),
                (4, "Sanitation waste rotting near homes", "Municipal garbage has piled up at Benz Circle lane without sweeping for five days.", "Assigned"),
            ],
            "others": [
                (0, "Open manhole and sewage overflow", "Open manhole cover on the main walking path with raw sewage overflowing into nearby houses.", "Assigned", "Patamata, Vijayawada", "Patamata", 1),
                (1, "Damaged compost bin lid", "Minor crack on the plastic lid of the park segregation bin.", "In Progress", "Gunadala, Vijayawada", "Gunadala", 2),
                (2, "Blocked stormwater drain cleared", "Plastic bottles and silt blocked the roadside drain.", "Awaiting Citizen Verification", "Benz Circle, Vijayawada", "Benz Circle", 4),
                (4, "Market waste dump cleared", "Decomposing vegetable waste piled behind the market stalls.", "Awaiting Citizen Verification", "Patamata, Vijayawada", "Patamata", 3),
                (0, "Clogged culvert grate cleaned", "Iron grill over street culvert was packed with dry leaves and mud.", "Citizen-Verified Resolved", "Gunadala, Vijayawada", "Gunadala", 13),
                (1, "Public toilet block sanitized", "Community toilet block near bus stop lacked water and daily cleaning.", "Citizen-Verified Resolved", "Ibrahimpatnam, Vijayawada", "Ibrahimpatnam", 9),
                (3, "Silt pile removed from road edge", "Desilted drain mud was left along the road edge.", "Citizen-Verified Resolved", "Kondapalli, Vijayawada", "Kondapalli", 6),
            ],
        },
        {
            "dept_code": "ROADS",
            "cat_code": "ROADS_POTHOLES",
            "region_code": "EAST",
            "cluster_title": "Deep Road Potholes — Arundelpet",
            "locality": "Arundelpet, Guntur",
            "district": "Guntur",
            "mandal": "Guntur East",
            "village": "Arundelpet",
            "clustered": [
                (0, "Deep dangerous potholes on Arundelpet road", "Multiple deep potholes on Arundelpet main road caused two scooter accidents this week.", "Assigned"),
                (2, "Broken road surface causing skids", "Cracked asphalt and deep potholes at Arundelpet turning make driving unsafe for commuters.", "In Progress"),
                (4, "Road potholes flooded with rainwater", "Large potholes in Arundelpet are hidden under rainwater and damaging two-wheelers daily.", "Assigned"),
            ],
            "others": [
                (1, "Collapsed culvert bridge railing", "Bridge guardrail collapsed leaving an open drop beside the busy road.", "Assigned", "Brodipet, Guntur", "Brodipet", 1),
                (3, "Faded zebra crossing paint", "Zebra crossing paint outside the library has faded and needs minor repainting.", "In Progress", "Pattabhipuram, Guntur", "Pattabhipuram", 2),
                (0, "Unfilled trench patch concreted", "Pipe-laying trench cut across the lane was left unfilled.", "Awaiting Citizen Verification", "Arundelpet, Guntur", "Arundelpet", 4),
                (2, "Broken footpath tiles replaced", "Concrete walkway tiles cracked unevenly for elderly pedestrians.", "Awaiting Citizen Verification", "Mangalagiri, Guntur", "Mangalagiri", 3),
                (1, "Damaged speed breaker repaired", "Chipped concrete speed hump with exposed steel edge repaired.", "Citizen-Verified Resolved", "Tadepalli, Guntur", "Tadepalli", 15),
                (3, "Missing curve warning sign installed", "Warning board near railway underpass had fallen down.", "Citizen-Verified Resolved", "Brodipet, Guntur", "Brodipet", 11),
                (4, "Sunken cross-drain grill leveled", "Iron cross-road drainage grill dipped below road level.", "Citizen-Verified Resolved", "Pattabhipuram, Guntur", "Pattabhipuram", 8),
            ],
        },
        {
            "dept_code": "HEALTH",
            "cat_code": "PUBLIC_HEALTH",
            "region_code": "WEST",
            "cluster_title": "Mosquito Breeding & Dengue Risk — Alipiri",
            "locality": "Alipiri, Tirupati",
            "district": "Tirupati",
            "mandal": "Tirupati Urban",
            "village": "Alipiri",
            "clustered": [
                (1, "Dengue outbreak & mosquito breeding", "Three suspected dengue cases in Alipiri; stagnant water pit breeding mosquitoes urgently needs fogging.", "Assigned"),
                (3, "Heavy mosquito menace near Alipiri homes", "Evening mosquito swarms from stagnant water in Alipiri; residents request larvicide fogging.", "In Progress"),
                (4, "Stagnant water breeding dengue mosquitoes", "Open stagnant plot in Alipiri is full of mosquito larvae causing fever cases among children.", "Assigned"),
            ],
            "others": [
                (0, "Clinic medicine shortage", "Primary health clinic is out of fever medicines and oral rehydration packets; urgent restock needed.", "Assigned", "Korlagunta, Tirupati", "Korlagunta", 1),
                (2, "Broken waiting bench at dispensary", "One wooden waiting bench at the outpatient clinic has a loose leg and needs minor repair.", "In Progress", "KT Road, Tirupati", "KT Road", 2),
                (1, "Larvicide spraying completed", "Anti-larval spraying requested along the canal-side lane.", "Awaiting Citizen Verification", "Chandragiri, Tirupati", "Chandragiri", 4),
                (3, "Clinic washroom water restored", "Primary health center outpatient restroom lacked running water.", "Awaiting Citizen Verification", "Renigunta, Tirupati", "Renigunta", 3),
                (0, "Water chlorine testing completed", "Families requested immediate drinking water chlorine checks.", "Citizen-Verified Resolved", "Alipiri, Tirupati", "Alipiri", 14),
                (2, "Bio-waste bins sanitized", "Dispensary waste container needed proper sealed disposal.", "Citizen-Verified Resolved", "Korlagunta, Tirupati", "Korlagunta", 9),
                (4, "Maternity ward ceiling fans repaired", "Two ceiling fans in postnatal waiting hall stopped working.", "Citizen-Verified Resolved", "Srikalahasti, Tirupati", "Srikalahasti", 7),
            ],
        },
    ]

    now = utcnow()
    comp_seq = 1
    clu_seq = 1
    for spec in dept_specs:
        dept = existing_depts.get(spec["dept_code"])
        cat = cats_by_code.get(spec["cat_code"])
        reg = regions_by_code.get(spec["region_code"]) or default_reg
        if not dept or not reg:
            continue
        officer_id = officers_by_dept.get(dept.id)
        dept_emp = emps_by_dept.get(dept.id)

        clu_code = f"CLU-2026-{clu_seq:04d}"
        clu_seq += 1
        cluster = db.query(ComplaintCluster).filter(ComplaintCluster.cluster_code == clu_code).first()
        if not cluster:
            cluster = ComplaintCluster(
                cluster_code=clu_code,
                title=spec["cluster_title"],
                category_id=cat.id if cat else None,
                department_id=dept.id,
                region_id=reg.id,
                locality_name=spec["locality"],
                priority="Urgent" if spec["dept_code"] in ("ELECTRICITY", "HEALTH") else "High",
                status="Active",
                complaint_count=len(spec["clustered"]),
                avg_similarity=0.84,
                summary=f"{len(spec['clustered'])} different citizens in {spec['locality']} reported the same issue. Grouped automatically for faster single-team resolution.",
                created_at=now - timedelta(days=2),
                updated_at=now - timedelta(hours=4),
            )
            db.add(cluster)
            db.flush()

        clustered_objs = []
        for idx_c, (cit_idx, title, desc, st) in enumerate(spec["clustered"]):
            cit = citizens[cit_idx % len(citizens)]
            code = f"SMX-DEMO-{comp_seq:05d}"
            comp_seq += 1
            existing_c = db.query(Complaint).filter(Complaint.complaint_code == code).first()
            if existing_c:
                clustered_objs.append(existing_c)
                continue
            pri, pri_reason = ai_engine.suggest_priority(
                f"{title}. {desc}",
                cat.default_priority if cat else "Medium",
                affected_people_estimate=120,
                issue_duration_days=4,
            )
            if pri in ("Low", "Medium"):
                pri = "High"
                pri_reason = f"{pri_reason} Elevated to High because {len(spec['clustered'])} citizens in {spec['locality']} reported the same issue."
            created_at = now - timedelta(days=2, hours=idx_c)
            comp = Complaint(
                complaint_code=code,
                citizen_id=cit.id,
                title=title,
                original_description=desc,
                declared_language="en",
                submitted_language="en",
                region_id=reg.id,
                state_name="Andhra Pradesh",
                district_name=spec["district"],
                mandal_name=spec["mandal"],
                village_name=spec["village"],
                location_text=spec["locality"],
                category_id=cat.id if cat else None,
                department_id=dept.id,
                assigned_officer_id=officer_id,
                assigned_employee_id=dept_emp.id if (dept_emp and st == "In Progress") else None,
                cluster_id=cluster.id,
                status=st,
                priority=pri,
                is_demo=True,
                due_date=created_at + timedelta(days=dept.sla_days or 5),
                estimated_resolution_date=created_at + timedelta(days=dept.sla_days or 5),
                last_public_note=f"Grouped under {cluster.cluster_code} and routed to {dept.name}.",
                created_at=created_at,
                updated_at=now - timedelta(hours=4),
            )
            db.add(comp)
            db.flush()
            db.add(ComplaintAIAnalysis(
                complaint_id=comp.id,
                detected_language="en",
                language_name="English",
                summary=desc[:140],
                predicted_category_id=cat.id if cat else None,
                predicted_category_name=cat.name if cat else None,
                category_confidence=0.88,
                recommended_department_id=dept.id,
                recommended_department_name=dept.name,
                suggested_priority=pri,
                priority_reason=pri_reason,
                routing_decision="auto_assigned",
                processing_mode="problem_aware_priority",
                is_fallback=False,
            ))
            db.add(ComplaintAssignment(
                complaint_id=comp.id,
                department_id=dept.id,
                region_id=reg.id,
                officer_id=officer_id,
                employee_id=dept_emp.id if (dept_emp and st == "In Progress") else None,
                assignment_type="officer_to_employee" if (dept_emp and st == "In Progress") else "auto_ai",
                employee_status="Working" if st == "In Progress" else None,
                reason=f"Assigned to {dept.name} (Priority: {pri})",
                is_current=True,
                created_at=created_at + timedelta(hours=2) if st == "In Progress" else created_at,
            ))
            db.add(ComplaintStatusHistory(
                complaint_id=comp.id, from_status=None, to_status="Submitted",
                changed_by_id=cit.id, changed_by_role="citizen",
                note="Complaint submitted by citizen.", is_public=True, created_at=created_at,
            ))
            if st == "In Progress":
                db.add(ComplaintStatusHistory(
                    complaint_id=comp.id, from_status="Assigned", to_status="In Progress",
                    changed_by_id=officer_id, changed_by_role="officer",
                    note=f"Assigned to field staff in {dept.name}.", is_public=True, created_at=created_at + timedelta(hours=2),
                ))
            clustered_objs.append(comp)

        if len(clustered_objs) >= 2:
            base_c = clustered_objs[0]
            for other_c in clustered_objs[1:]:
                if not db.query(DuplicateMatch).filter(
                    DuplicateMatch.source_complaint_id == other_c.id,
                    DuplicateMatch.matched_complaint_id == base_c.id,
                ).first():
                    db.add(DuplicateMatch(
                        source_complaint_id=other_c.id,
                        matched_complaint_id=base_c.id,
                        similarity_score=0.84,
                        same_region=True,
                        same_category=True,
                        match_method="same_locality_semantic_cluster",
                        review_status="confirmed_cluster",
                    ))

        for cit_idx, title, desc, st, loc_text, village, days_ago in spec["others"]:
            cit = citizens[cit_idx % len(citizens)]
            code = f"SMX-DEMO-{comp_seq:05d}"
            comp_seq += 1
            if db.query(Complaint).filter(Complaint.complaint_code == code).first():
                continue
            pri, pri_reason = ai_engine.suggest_priority(
                f"{title}. {desc}",
                cat.default_priority if cat else "Medium",
                affected_people_estimate=None,
                issue_duration_days=None,
            )
            created_at = now - timedelta(days=days_ago)
            assigned_at = created_at + timedelta(hours=3)
            approved_at = created_at + timedelta(days=1, hours=4)
            resolved_at = (created_at + timedelta(days=2)) if st == "Citizen-Verified Resolved" else None

            needs_emp = st in ("In Progress", "Awaiting Citizen Verification", "Citizen-Verified Resolved")
            comp = Complaint(
                complaint_code=code,
                citizen_id=cit.id,
                title=title,
                original_description=desc,
                declared_language="en",
                submitted_language="en",
                region_id=reg.id,
                state_name="Andhra Pradesh",
                district_name=spec["district"],
                mandal_name=spec["mandal"],
                village_name=village,
                location_text=loc_text,
                category_id=cat.id if cat else None,
                department_id=dept.id,
                assigned_officer_id=officer_id,
                assigned_employee_id=dept_emp.id if (dept_emp and needs_emp) else None,
                status=st,
                priority=pri,
                is_demo=True,
                due_date=created_at + timedelta(days=dept.sla_days or 5),
                estimated_resolution_date=created_at + timedelta(days=dept.sla_days or 5),
                resolved_at=resolved_at,
                last_public_note=f"Status: {st}",
                created_at=created_at,
                updated_at=resolved_at or approved_at,
            )
            db.add(comp)
            db.flush()
            db.add(ComplaintAIAnalysis(
                complaint_id=comp.id,
                detected_language="en",
                language_name="English",
                summary=desc[:140],
                predicted_category_id=cat.id if cat else None,
                predicted_category_name=cat.name if cat else None,
                category_confidence=0.86,
                recommended_department_id=dept.id,
                recommended_department_name=dept.name,
                suggested_priority=pri,
                priority_reason=pri_reason,
                routing_decision="auto_assigned",
                processing_mode="problem_aware_priority",
                is_fallback=False,
            ))
            db.add(ComplaintAssignment(
                complaint_id=comp.id,
                department_id=dept.id,
                region_id=reg.id,
                officer_id=officer_id,
                employee_id=dept_emp.id if (dept_emp and needs_emp) else None,
                assignment_type="officer_to_employee" if needs_emp else "auto_ai",
                employee_status="Completed" if st in ("Awaiting Citizen Verification", "Citizen-Verified Resolved") else ("Working" if st == "In Progress" else None),
                reason=f"Assigned to {dept.name} (Priority: {pri})",
                is_current=True,
                created_at=assigned_at if needs_emp else created_at,
            ))
            db.add(ComplaintStatusHistory(
                complaint_id=comp.id, from_status=None, to_status="Submitted",
                changed_by_id=cit.id, changed_by_role="citizen",
                note="Complaint submitted by citizen.", is_public=True, created_at=created_at,
            ))
            if needs_emp:
                db.add(ComplaintStatusHistory(
                    complaint_id=comp.id, from_status="Assigned", to_status="In Progress",
                    changed_by_id=officer_id, changed_by_role="officer",
                    note="Officer assigned field staff to inspect and resolve.", is_public=True, created_at=assigned_at,
                ))
            if st in ("Awaiting Citizen Verification", "Citizen-Verified Resolved"):
                db.add(ResolutionRecord(
                    complaint_id=comp.id,
                    submitted_by_officer_id=officer_id,
                    employee_id=dept_emp.id if dept_emp else None,
                    explanation=f"Field inspection and repair completed for: {title}.",
                    work_completed=f"Resolved on site at {loc_text}.",
                    submission_type="employee_submission",
                    approval_status="approved",
                    approved_by_officer_id=officer_id,
                    approved_at=approved_at,
                    submitted_by_employee_name=dept_emp.full_name if dept_emp else "Field Engineer",
                    citizen_verified=(st == "Citizen-Verified Resolved"),
                    resolution_date=approved_at,
                    created_at=approved_at - timedelta(hours=2),
                ))
                db.add(ComplaintStatusHistory(
                    complaint_id=comp.id, from_status="In Progress", to_status="Awaiting Citizen Verification",
                    changed_by_id=officer_id, changed_by_role="officer",
                    note="Officer approved completed work. Waiting for citizen confirmation.", is_public=True, created_at=approved_at,
                ))
            if st == "Citizen-Verified Resolved":
                db.add(ComplaintStatusHistory(
                    complaint_id=comp.id, from_status="Awaiting Citizen Verification", to_status="Citizen-Verified Resolved",
                    changed_by_id=cit.id, changed_by_role="citizen",
                    note="Citizen confirmed that the issue is resolved.", is_public=True, created_at=resolved_at,
                ))
                db.add(CitizenVerification(
                    complaint_id=comp.id,
                    citizen_id=cit.id,
                    is_resolved=True,
                    satisfaction_rating=5,
                    feedback_comment="Verified on site. Problem is completely fixed.",
                    created_at=resolved_at,
                ))
