import csv
import io
from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session

from backend.auth import get_current_user, require_admin, require_officer_or_admin
from backend.database import get_db
from backend.models import Complaint, User
from backend.services.analytics_service import build_detailed_analytics, build_summary_metrics, get_map_points
from backend.services.complaint_service import refresh_overdue_flags

router = APIRouter(prefix="/api/analytics", tags=["Analytics"])


@router.get("/citizen/summary")
def citizen_summary(current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    if current_user.role != "citizen":
        raise HTTPException(status_code=403, detail="Citizen endpoint only.")
    refresh_overdue_flags(db)
    complaints = db.query(Complaint).filter(Complaint.citizen_id == current_user.id).all()
    return build_summary_metrics(db, complaints)


@router.get("/officer")
def officer_analytics(current_user: User = Depends(require_officer_or_admin), db: Session = Depends(get_db)):
    refresh_overdue_flags(db)
    if current_user.role == "admin":
        return build_detailed_analytics(db)
    op = current_user.officer_profile
    if not op:
        raise HTTPException(status_code=403, detail="Officer profile not configured.")
    data = build_detailed_analytics(db, scope_region_id=op.region_id, scope_department_id=op.department_id)
    data["scope"] = {
        "region_name": op.region.name if op.region else None,
        "department_name": op.department.name if op.department else None,
    }
    return data


@router.get("/admin")
def admin_analytics(
    region_id: int | None = Query(default=None),
    department_id: int | None = Query(default=None),
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    refresh_overdue_flags(db)
    return build_detailed_analytics(db, scope_region_id=region_id, scope_department_id=department_id)


@router.get("/map")
def map_points(current_user: User = Depends(require_officer_or_admin), db: Session = Depends(get_db)):
    if current_user.role == "admin":
        return get_map_points(db)
    op = current_user.officer_profile
    if not op:
        return {"verified_points": [], "unmapped_count": 0, "note": "Officer profile not configured."}
    return get_map_points(db, scope_region_id=op.region_id, scope_department_id=op.department_id)


@router.get("/export-csv")
def export_complaints_csv(admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    refresh_overdue_flags(db)
    complaints = db.query(Complaint).order_by(Complaint.created_at.desc()).all()

    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(
        [
            "Complaint ID",
            "Status",
            "Priority",
            "Detected Language",
            "Category",
            "Department",
            "Region",
            "Assigned Officer",
            "AI Confidence",
            "AI Engine Mode",
            "Reopen Count",
            "Is Overdue",
            "Submitted At",
            "Updated At",
        ]
    )
    for c in complaints:
        ai = c.ai_analysis
        writer.writerow(
            [
                c.complaint_code,
                c.status,
                c.priority,
                ai.language_name if ai else "",
                c.category.name if c.category else "Unclassified",
                c.department.name if c.department else "Unassigned",
                c.region.name if c.region else "",
                c.assigned_officer.full_name if c.assigned_officer else "",
                ai.category_confidence if ai and ai.category_confidence is not None else "",
                ai.processing_mode if ai else "",
                c.reopen_count,
                "Yes" if c.is_overdue else "No",
                c.created_at.isoformat() if c.created_at else "",
                c.updated_at.isoformat() if c.updated_at else "",
            ]
        )
    buf.seek(0)
    return StreamingResponse(
        iter([buf.getvalue()]),
        media_type="text/csv",
        headers={"Content-Disposition": 'attachment; filename="samadhanx_complaints_report.csv"'},
    )
