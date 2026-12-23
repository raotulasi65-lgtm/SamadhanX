# SAMADHANX — AI-Powered Citizen Grievance Redressal Platform

**Tagline:** Every Voice. A Better Resolution.  
**Core Slogan:** Just Raise a Complaint. SAMADHANX Finds the Right Department.

> **Disclaimer (Hackathon Prototype):** SAMADHANX uses configurable demo departments, regions, and synthetic data. It is **not** affiliated with any government agency and does not connect to official government systems.

---

## Key Capabilities

1. **Multilingual Complaint Understanding:** Accepts Telugu, Hindi, English, and mixed-language Unicode text. Detects language automatically and preserves original citizen complaints verbatim.
2. **Automatic Department Routing:** Citizens never need to select a department. Semantic AI matches issues to admin-configured category-to-department mappings and routes them to the right regional officer queue.
3. **Human-in-the-Loop AI Review Queue:** Low-confidence classifications, uncertain routing, and flagged resolutions go to the Admin AI Review Queue instead of being blindly processed.
4. **Priority Suggestion:** Transparent Low/Medium/High/Urgent suggestion based on safety semantics, duration, and reported affected people.
5. **Duplicate Detection & Clustering:** Groups potentially similar complaints into clusters for systemic review — **never** automatically rejecting a citizen's complaint.
6. **AI Resolution Quality Check:** Flags brief, generic, or low-relevance officer resolution explanations for admin review.
7. **Citizen-Verified Resolution & Same-ID Reopening:** Officers cannot finally close complaints alone. Citizens verify whether the issue is genuinely fixed or reopen the exact same Complaint ID with updated evidence.
8. **Role-Based Dashboards & Analytics:** Separate dashboards for **Citizens**, **Regional Officers**, and **Admins** with Chart.js graphs, Leaflet/OpenStreetMap verified-pin maps, early-warning insights (clearly separating observed facts vs estimates), CSV export, and audit logging.

---

## 1. Required Software (Windows)

- **Python 3.10 or 3.11+** (recommended 3.11) — check **"Add Python to PATH"** during installation.
- Internet connection (first run only, if installing packages or downloading `paraphrase-multilingual-MiniLM-L12-v2`).

---

## 2. Quick Setup & Launch (One-Click Batch Scripts)

1. Double-click **`setup.bat`** (creates `.venv`, installs dependencies, copies `.env`, creates DB, and seeds fictional demo data).
2. Double-click **`run.bat`** (starts FastAPI on `http://127.0.0.1:8000` and opens your browser).

---

## 3. Manual Windows PowerShell / CMD Instructions

### Create virtual environment
```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
```
*(In CMD, run `.venv\Scripts\activate.bat`)*

### Install dependencies
```powershell
pip install -r requirements.txt
Copy-Item .env.example .env
```

### Initialize the database
```powershell
python scripts\init_db.py
```

### Seed fictional demo data
```powershell
python scripts\seed_db.py
```

### Start the backend server
```powershell
uvicorn backend.main:app --host 127.0.0.1 --port 8000 --reload
```

### Open the website
- Portal Home: `http://127.0.0.1:8000`
- Interactive API Docs (Swagger): `http://127.0.0.1:8000/docs`

---

## 4. Fictional Demo Login Credentials

All accounts below are synthetic local demo accounts created by `scripts/seed_db.py`:

| Role | Email | Password | Scope |
|------|-------|----------|-------|
| **Admin** | `admin@samadhanx.demo` | `Admin@123` | Platform-wide management |
| **Citizen** | `citizen1@samadhanx.demo` | `Citizen@123` | Own complaints (North Zone, Telugu) |
| **Citizen** | `citizen2@samadhanx.demo` | `Citizen@123` | Own complaints (South Zone, Hindi) |
| **Citizen** | `citizen3@samadhanx.demo` | `Citizen@123` | Own complaints (West Zone, English) |
| **Regional Officer** | `officer.roads@samadhanx.demo` | `Officer@123` | Roads & Civic Works • North Demo Zone |
| **Regional Officer** | `officer.water@samadhanx.demo` | `Officer@123` | Water Supply Board • South Demo Zone |
| **Regional Officer** | `officer.power@samadhanx.demo` | `Officer@123` | Power Distribution Utility • East Demo Zone |
| **Regional Officer** | `officer.drainage@samadhanx.demo` | `Officer@123` | Drainage & Sewerage Cell • West Demo Zone |
| **Regional Officer** | `officer.lighting@samadhanx.demo` | `Officer@123` | Municipal Street Lighting • North Demo Zone |

---

## 5. Run Automated Tests

```powershell
pytest -v
```

---

## 6. AI Model & Fallback Behavior

- Configured default: `paraphrase-multilingual-MiniLM-L12-v2` (free, local Hugging Face SentenceTransformer model — no paid API keys required).
- Loaded **once** as a thread-safe lazy singleton.
- If the model is not yet downloaded, fails to load offline, or `sentence-transformers` is not installed, SAMADHANX automatically switches to a **clearly labelled character n-gram TF-IDF fallback** (`tfidf_char_ngram_fallback`) and displays `Fallback Mode (TF-IDF)` badges inside the UI and API responses. It never pretends fallback scores are transformer embeddings.

---

## 7. Known Limitations

- SQLite is used by default for zero-setup local demos. Migrate to PostgreSQL/Supabase simply by setting `DATABASE_URL` in `.env`.
- Leaflet map tiles and Chart.js CDN assets require internet access in the browser; complaints without citizen-provided coordinates are never plotted at fabricated coordinates.
- No live SMS/email delivery — notifications are in-app database alerts.
- Machine translation between Indic languages and English is not executed via a paid cloud API; instead, the original text is preserved verbatim and multilingual semantic embeddings handle cross-lingual understanding.
