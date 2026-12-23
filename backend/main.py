from contextlib import asynccontextmanager
from pathlib import Path
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from backend.config import BASE_DIR, settings
from backend.database import Base, engine
from backend.migrations import run_migrations
from backend.routers import (
    admin_router,
    analytics_router,
    auth_router,
    complaints_router,
    locations_router,
    notifications_router,
    officer_router,
    public_router,
)
from backend.services.ai_service import ai_engine

FRONTEND_DIR = BASE_DIR / "frontend"
STATIC_DIR = FRONTEND_DIR / "static"
PAGES_DIR = FRONTEND_DIR / "pages"


@asynccontextmanager
async def lifespan(app: FastAPI):
    run_migrations()
    if settings.AI_PRELOAD_ON_STARTUP:
        ai_engine.preload_model()
    yield


app = FastAPI(
    title="SAMADHANX API",
    description="AI-Powered Citizen Grievance Redressal Platform (Hackathon Prototype — Demo Data Only)",
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Mount API routers
app.include_router(auth_router.router)
app.include_router(public_router.router)
app.include_router(locations_router.router)
app.include_router(complaints_router.router)
app.include_router(officer_router.router)
app.include_router(notifications_router.router)
app.include_router(analytics_router.router)
app.include_router(admin_router.router)

# Static assets
app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


def _serve(rel_path: str) -> FileResponse:
    target = PAGES_DIR / rel_path
    return FileResponse(str(target), media_type="text/html; charset=utf-8")


@app.get("/health", tags=["Health"])
def health_check():
    return {"status": "ok", "app": settings.APP_NAME, "ai": ai_engine.get_status()}


# --- Public Pages ---
@app.get("/", include_in_schema=False)
def page_home():
    return _serve("index.html")

@app.get("/about", include_in_schema=False)
def page_about():
    return _serve("about.html")

@app.get("/how-it-works", include_in_schema=False)
def page_how_it_works():
    return _serve("how-it-works.html")

@app.get("/track", include_in_schema=False)
def page_track():
    return _serve("track.html")

@app.get("/contact", include_in_schema=False)
def page_contact():
    return _serve("contact.html")

@app.get("/login", include_in_schema=False)
def page_login():
    return _serve("login.html")

@app.get("/register", include_in_schema=False)
def page_register():
    return _serve("register.html")


# --- Citizen Pages ---
@app.get("/citizen/dashboard", include_in_schema=False)
def page_citizen_dashboard():
    return _serve("citizen/dashboard.html")

@app.get("/citizen/submit", include_in_schema=False)
def page_citizen_submit():
    return _serve("citizen/submit.html")

@app.get("/citizen/complaints", include_in_schema=False)
def page_citizen_complaints():
    return _serve("citizen/complaints.html")

@app.get("/citizen/complaints/{complaint_id}", include_in_schema=False)
def page_citizen_detail(complaint_id: int):
    return _serve("citizen/detail.html")

@app.get("/citizen/reopen", include_in_schema=False)
def page_citizen_reopen():
    return _serve("citizen/reopen.html")

@app.get("/citizen/notifications", include_in_schema=False)
def page_citizen_notifications():
    return _serve("citizen/notifications.html")

@app.get("/citizen/profile", include_in_schema=False)
def page_citizen_profile():
    return _serve("citizen/profile.html")

@app.get("/citizen/track", include_in_schema=False)
def page_citizen_track():
    return _serve("citizen/track.html")

@app.get("/citizen/community-issues", include_in_schema=False)
def page_citizen_community_issues():
    return _serve("citizen/community-issues.html")

@app.get("/citizen/help", include_in_schema=False)
def page_citizen_help():
    return _serve("citizen/help.html")


# --- Regional Officer Pages ---
@app.get("/officer/dashboard", include_in_schema=False)
def page_officer_dashboard():
    return _serve("officer/dashboard.html")

@app.get("/officer/complaints", include_in_schema=False)
def page_officer_complaints():
    return _serve("officer/complaints.html")

@app.get("/officer/complaints/{complaint_id}", include_in_schema=False)
def page_officer_detail(complaint_id: int):
    return _serve("officer/detail.html")

@app.get("/officer/groups", include_in_schema=False)
def page_officer_groups():
    return _serve("officer/groups.html")

@app.get("/officer/team", include_in_schema=False)
def page_officer_team():
    return _serve("officer/team.html")

@app.get("/officer/assign", include_in_schema=False)
def page_officer_assign():
    return _serve("officer/assign.html")

@app.get("/officer/delayed", include_in_schema=False)
def page_officer_delayed():
    return _serve("officer/delayed.html")

@app.get("/officer/high-priority", include_in_schema=False)
def page_officer_high_priority():
    return _serve("officer/high-priority.html")

@app.get("/officer/verification", include_in_schema=False)
def page_officer_verification():
    return _serve("officer/verification.html")

@app.get("/officer/resolve", include_in_schema=False)
def page_officer_resolve():
    return _serve("officer/resolve.html")

@app.get("/officer/analytics", include_in_schema=False)
def page_officer_analytics():
    return _serve("officer/analytics.html")

@app.get("/officer/notifications", include_in_schema=False)
def page_officer_notifications():
    return _serve("officer/notifications.html")

@app.get("/officer/profile", include_in_schema=False)
def page_officer_profile():
    return _serve("officer/profile.html")


# --- Admin Pages ---
@app.get("/admin/dashboard", include_in_schema=False)
def page_admin_dashboard():
    return _serve("admin/dashboard.html")

@app.get("/admin/complaints", include_in_schema=False)
def page_admin_complaints():
    return _serve("admin/complaints.html")

@app.get("/admin/complaints/{complaint_id}", include_in_schema=False)
def page_admin_detail(complaint_id: int):
    return _serve("admin/detail.html")

@app.get("/admin/citizens", include_in_schema=False)
def page_admin_citizens():
    return _serve("admin/citizens.html")

@app.get("/admin/officers", include_in_schema=False)
def page_admin_officers():
    return _serve("admin/officers.html")

@app.get("/admin/departments", include_in_schema=False)
def page_admin_departments():
    return _serve("admin/departments.html")

@app.get("/admin/regions", include_in_schema=False)
def page_admin_regions():
    return _serve("admin/regions.html")

@app.get("/admin/categories", include_in_schema=False)
def page_admin_categories():
    return _serve("admin/categories.html")

@app.get("/admin/ai-review", include_in_schema=False)
def page_admin_ai_review():
    return _serve("admin/ai-review.html")

@app.get("/admin/clusters", include_in_schema=False)
def page_admin_clusters():
    return _serve("admin/clusters.html")

@app.get("/admin/escalations", include_in_schema=False)
def page_admin_escalations():
    return _serve("admin/escalations.html")

@app.get("/admin/analytics", include_in_schema=False)
def page_admin_analytics():
    return _serve("admin/analytics.html")

@app.get("/admin/audit-logs", include_in_schema=False)
def page_admin_audit_logs():
    return _serve("admin/audit-logs.html")

@app.get("/admin/notifications", include_in_schema=False)
def page_admin_notifications():
    return _serve("admin/notifications.html")

# --- Quick role root redirects (prevents 404 when users visit /admin, /officer, /citizen) ---
from fastapi.responses import RedirectResponse

@app.get("/admin", include_in_schema=False)
def redirect_admin_root():
    return RedirectResponse(url="/admin/dashboard")

@app.get("/officer", include_in_schema=False)
def redirect_officer_root():
    return RedirectResponse(url="/officer/dashboard")

@app.get("/citizen", include_in_schema=False)
def redirect_citizen_root():
    return RedirectResponse(url="/citizen/dashboard")

@app.get("/citizen/complaints/{complaint_id}/edit", include_in_schema=False)
def page_citizen_edit_complaint(complaint_id: int):
    return _serve("citizen/edit.html")

@app.get("/admin/reassignments", include_in_schema=False)
def page_admin_reassignments():
    return _serve("admin/reassignments.html")

@app.get("/admin/settings", include_in_schema=False)
def page_admin_settings():
    return _serve("admin/settings.html")

@app.get("/admin/districts", include_in_schema=False)
def page_admin_districts():
    return _serve("admin/districts.html")

@app.get("/admin/employees", include_in_schema=False)
def page_admin_employees():
    return _serve("admin/employees.html")

@app.get("/admin/verification", include_in_schema=False)
def page_admin_verification():
    return _serve("admin/verification.html")
