from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from backend.config import settings
from backend.database import get_db
from backend.models import Complaint, ComplaintCategory, Department, Region, User
from backend.routers.serializers import _is_ai_history_entry, build_status_timeline
from backend.services.ai_service import ai_engine

router = APIRouter(prefix="/api/public", tags=["Public"])


@router.get("/info")
def public_info(db: Session = Depends(get_db)):
    total_complaints = db.query(Complaint).count()
    resolved = db.query(Complaint).filter(Complaint.status == "Citizen-Verified Resolved").count()
    in_progress = (
        db.query(Complaint)
        .filter(Complaint.status.in_(["Assigned", "In Progress", "Awaiting Additional Information", "Escalated", "Reopened"]))
        .count()
    )
    dept_count = db.query(Department).filter(Department.is_active == True).count()
    region_count = db.query(Region).filter(Region.is_active == True).count()
    cat_count = db.query(ComplaintCategory).filter(ComplaintCategory.is_active == True).count()
    citizen_count = db.query(User).filter(User.role == "citizen").count()

    return {
        "app_name": settings.APP_NAME,
        "tagline": "Every Voice. A Better Resolution.",
        "slogan": "Just Raise a Complaint. SAMADHANX Finds the Right Department.",
        "demo_mode": settings.DEMO_MODE,
        "disclaimer": (
            "Hackathon prototype using configurable demo departments, regions, and synthetic data. "
            "Not affiliated with any official government agency."
        ),
        "ai_status": ai_engine.get_status(),
        "demo_stats": {
            "total_complaints": total_complaints,
            "verified_resolved": resolved,
            "in_progress": in_progress,
            "departments": dept_count,
            "regions": region_count,
            "categories": cat_count,
            "registered_citizens": citizen_count,
            "resolution_rate_percent": round((resolved / total_complaints) * 100, 1) if total_complaints > 0 else 0.0,
        },
    }


@router.get("/regions")
def list_public_regions(db: Session = Depends(get_db)):
    rows = db.query(Region).filter(Region.is_active == True).order_by(Region.name.asc()).all()
    return [
        {
            "id": r.id,
            "code": r.code,
            "name": r.name,
            "district": r.district,
            "state": r.state,
            "zone": r.zone,
            "center_lat": r.center_lat,
            "center_lng": r.center_lng,
        }
        for r in rows
    ]


@router.get("/departments")
def list_public_departments(db: Session = Depends(get_db)):
    rows = db.query(Department).filter(Department.is_active == True).order_by(Department.name.asc()).all()
    return [
        {
            "id": d.id,
            "code": d.code,
            "name": d.name,
            "description": d.description,
            "sla_days": d.sla_days,
        }
        for d in rows
    ]


@router.get("/track/{complaint_code}")
def public_track_complaint(complaint_code: str, db: Session = Depends(get_db)):
    """
    Privacy-safe public tracking endpoint.
    NEVER exposes citizen personal information or private complaint description.
    """
    code = complaint_code.strip().upper()
    complaint = db.query(Complaint).filter(Complaint.complaint_code == code).first()
    if not complaint:
        raise HTTPException(status_code=404, detail=f"No complaint found with Tracking ID '{code}'.")

    public_timeline = [
        {
            "status": h.to_status,
            "timestamp": h.created_at.isoformat() if h.created_at else None,
            "update_label": h.to_status,
        }
        for h in complaint.status_history
        if h.is_public and not _is_ai_history_entry(h)
    ]

    return {
        "complaint_code": complaint.complaint_code,
        "status": complaint.status,
        "priority": complaint.priority,
        "category_name": complaint.category.name if complaint.category else "Under Review",
        "department_name": complaint.department.name if complaint.department else "Awaiting Department Assignment",
        "region_name": complaint.region.name if complaint.region else None,
        "reopen_count": complaint.reopen_count,
        "is_overdue": complaint.is_overdue,
        "submitted_at": complaint.created_at.isoformat() if complaint.created_at else None,
        "last_updated_at": complaint.updated_at.isoformat() if complaint.updated_at else None,
        "timeline": public_timeline,
        "status_timeline": build_status_timeline(complaint),
        "privacy_notice": (
            "Personal details and private descriptions are hidden on public tracking. "
            "Sign in to view full details."
        ),
    }


@router.get("/faqs")
def get_faqs():
    return [
        {
            "question": "Do I need to know which government department handles my issue?",
            "answer": "No. Simply describe your problem in your preferred language. SAMADHANX AI analyzes the issue, identifies the category, and routes it to the configured responsible department and region automatically.",
        },
        {
            "question": "Which languages can I submit complaints in?",
            "answer": "SAMADHANX supports 8 Indian languages: English, Telugu, Hindi, Tamil, Kannada, Malayalam, Marathi, and Bengali. Your original complaint is always preserved in the language you submitted.",
        },
        {
            "question": "What happens if an officer marks my issue as resolved, but it is not actually fixed?",
            "answer": "Officers cannot finally close a complaint alone. You receive a notification to verify the work. If the issue persists, you can reject the resolution and reopen the exact same Complaint ID with updated details and evidence.",
        },
        {
            "question": "What happens when multiple citizens report the same problem?",
            "answer": "SAMADHANX detects potentially similar complaints and groups them into clusters for officer/admin review. It never automatically rejects your complaint — every citizen retains their own Complaint ID.",
        },
        {
            "question": "Is my personal information visible on public complaint tracking?",
            "answer": "No. Public tracking displays only the status, assigned department, region, priority, and timeline timestamps. Personal data, exact descriptions, and uploaded files are strictly private.",
        },
        {
            "question": "Is this an official government website?",
            "answer": "No. SAMADHANX is a hackathon prototype built with configurable demo departments, regions, and synthetic sample data. It does not connect to official government systems.",
        },
    ]
