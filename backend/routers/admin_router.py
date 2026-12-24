import json
from typing import Optional
from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy import func
from sqlalchemy.orm import Session

from backend.auth import hash_password, require_admin
from backend.config import settings
from backend.database import get_db
from backend.models import (
    AIReviewQueue,
    AuditLog,
    Complaint,
    ComplaintCategory,
    ComplaintCluster,
    ComplaintResponse,
    Department,
    DepartmentEmployee,
    DepartmentTransfer,
    District,
    DuplicateMatch,
    OfficerProfile,
    Region,
    SystemSetting,
    User,
    utcnow,
)
from backend.routers.serializers import compute_overdue_days, compute_pending_days, serialize_complaint_summary, serialize_user
from backend.schemas import (
    AIReviewResolveRequest,
    CategoryCreateRequest,
    CategoryUpdateRequest,
    DepartmentCreateRequest,
    DepartmentUpdateRequest,
    DuplicateReviewRequest,
    EmployeeCreateRequest,
    EmployeeUpdateRequest,
    OfficerCreateRequest,
    OfficerUpdateRequest,
    RegionCreateRequest,
    RegionUpdateRequest,
    SettingsUpdateRequest,
    TransferDecisionRequest,
    UserStatusUpdateRequest,
)
from backend.services.ai_service import ai_engine
from backend.services.audit_service import log_audit
from backend.services.complaint_service import _pick_regional_officer, _record_status, admin_transfer_or_assign, refresh_overdue_flags
from backend.services.notification_service import create_notification
from backend.services.translation_service import get_translation_status

router = APIRouter(prefix="/api/admin", tags=["Admin"])


# --- Citizens Management ---

@router.get("/citizens")
def list_citizens(admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    users = db.query(User).filter(User.role == "citizen").order_by(User.created_at.desc()).all()
    items = []
    for u in users:
        d = serialize_user(u)
        d["complaint_count"] = db.query(func.count(Complaint.id)).filter(Complaint.citizen_id == u.id).scalar() or 0
        items.append(d)
    return items


@router.patch("/users/{user_id}/status")
def update_user_status(
    user_id: int,
    payload: UserStatusUpdateRequest,
    request: Request,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    if user_id == admin.id:
        raise HTTPException(status_code=400, detail="You cannot deactivate your own admin account.")
    user = db.query(User).filter(User.id == user_id).first()
    if not user:
        raise HTTPException(status_code=404, detail="User not found.")
    user.is_active = payload.is_active
    log_audit(
        db,
        action="admin.user_status_update",
        entity_type="user",
        entity_id=user.id,
        actor=admin,
        details={"email": user.email, "is_active": payload.is_active},
        ip_address=request.client.host if request.client else None,
    )
    db.commit()
    return serialize_user(user)


# --- Officers Management ---

@router.get("/officers")
def list_officers(admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    refresh_overdue_flags(db)
    users = db.query(User).filter(User.role == "officer").order_by(User.created_at.desc()).all()
    items = []
    for u in users:
        d = serialize_user(u)
        comps = db.query(Complaint).filter(Complaint.assigned_officer_id == u.id).all()
        resolved = [c for c in comps if c.status == "Citizen-Verified Resolved"]
        delayed = [c for c in comps if c.is_overdue and c.status not in ("Citizen-Verified Resolved", "Rejected")]
        durs = [(c.resolved_at - c.created_at).total_seconds() / 3600.0 for c in resolved if c.resolved_at and c.created_at]
        d["assigned_count"] = len(comps)
        d["resolved_count"] = len(resolved)
        d["pending_count"] = max(0, len(comps) - len(resolved))
        d["delayed_count"] = len(delayed)
        d["avg_resolution_hours"] = round(sum(durs) / len(durs), 1) if durs else None
        d["district_name"] = u.officer_profile.region.district if u.officer_profile and u.officer_profile.region else "—"
        items.append(d)
    return items


@router.post("/officers", status_code=status.HTTP_201_CREATED)
def create_officer(
    payload: OfficerCreateRequest,
    request: Request,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    email = payload.email.strip().lower()
    if db.query(User).filter(User.email == email).first():
        raise HTTPException(status_code=400, detail="This email address is already registered. Please use a different email.")
    if payload.mobile and db.query(User).filter(User.mobile == payload.mobile).first():
        raise HTTPException(status_code=400, detail="This mobile number is already registered. Please use a different number.")
    if db.query(OfficerProfile).filter(OfficerProfile.employee_code == payload.employee_code.strip()).first():
        raise HTTPException(status_code=400, detail="Employee code already exists.")
    if not db.query(Department).filter(Department.id == payload.department_id).first():
        raise HTTPException(status_code=400, detail="Invalid department.")
    if not db.query(Region).filter(Region.id == payload.region_id).first():
        raise HTTPException(status_code=400, detail="Invalid region.")

    user = User(
        email=email,
        mobile=payload.mobile.strip() if payload.mobile else None,
        full_name=payload.full_name.strip(),
        password_hash=hash_password(payload.password),
        role="officer",
        is_active=True,
        consent_accepted=True,
        consent_accepted_at=utcnow(),
    )
    db.add(user)
    db.flush()

    profile = OfficerProfile(
        user_id=user.id,
        employee_code=payload.employee_code.strip().upper(),
        designation=payload.designation.strip(),
        department_id=payload.department_id,
        region_id=payload.region_id,
        is_available=True,
        max_active_complaints=payload.max_active_complaints,
    )
    db.add(profile)

    log_audit(
        db,
        action="admin.create_officer",
        entity_type="user",
        entity_id=user.id,
        actor=admin,
        details={"email": email, "employee_code": profile.employee_code, "department_id": payload.department_id, "region_id": payload.region_id},
        ip_address=request.client.host if request.client else None,
    )
    db.commit()
    db.refresh(user)
    return serialize_user(user)


@router.put("/officers/{user_id}")
def update_officer(
    user_id: int,
    payload: OfficerUpdateRequest,
    request: Request,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    user = db.query(User).filter(User.id == user_id, User.role == "officer").first()
    if not user or not user.officer_profile:
        raise HTTPException(status_code=404, detail="Officer not found.")

    if payload.full_name:
        user.full_name = payload.full_name.strip()
    if payload.mobile is not None:
        user.mobile = payload.mobile.strip() or None
    if payload.is_active is not None:
        user.is_active = payload.is_active

    op = user.officer_profile
    if payload.designation:
        op.designation = payload.designation.strip()
    if payload.department_id is not None:
        op.department_id = payload.department_id
    if payload.region_id is not None:
        op.region_id = payload.region_id
    if payload.is_available is not None:
        op.is_available = payload.is_available
    if payload.max_active_complaints is not None:
        op.max_active_complaints = payload.max_active_complaints

    log_audit(
        db,
        action="admin.update_officer",
        entity_type="user",
        entity_id=user.id,
        actor=admin,
        details=payload.model_dump(exclude_none=True),
        ip_address=request.client.host if request.client else None,
    )
    db.commit()
    db.refresh(user)
    return serialize_user(user)


# --- Departments Management ---

@router.get("/departments")
def list_departments(admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    rows = db.query(Department).order_by(Department.name.asc()).all()
    out = []
    for d in rows:
        out.append(
            {
                "id": d.id,
                "code": d.code,
                "name": d.name,
                "description": d.description,
                "contact_email": d.contact_email,
                "contact_phone": d.contact_phone,
                "sla_days": d.sla_days,
                "is_active": d.is_active,
                "category_count": len(d.categories),
                "officer_count": len(d.officers),
                "complaint_count": db.query(func.count(Complaint.id)).filter(Complaint.department_id == d.id).scalar() or 0,
            }
        )
    return out


@router.post("/departments", status_code=status.HTTP_201_CREATED)
def create_department(
    payload: DepartmentCreateRequest,
    request: Request,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    code = payload.code.strip().upper()
    if db.query(Department).filter((Department.code == code) | (Department.name == payload.name.strip())).first():
        raise HTTPException(status_code=400, detail="Department code or name already exists.")
    d = Department(
        code=code,
        name=payload.name.strip(),
        description=payload.description,
        contact_email=payload.contact_email,
        contact_phone=payload.contact_phone,
        sla_days=payload.sla_days,
        is_active=payload.is_active,
    )
    db.add(d)
    db.flush()
    log_audit(
        db,
        action="admin.create_department",
        entity_type="department",
        entity_id=d.id,
        actor=admin,
        details={"code": d.code, "name": d.name},
        ip_address=request.client.host if request.client else None,
    )
    db.commit()
    db.refresh(d)
    return {"id": d.id, "code": d.code, "name": d.name, "sla_days": d.sla_days, "is_active": d.is_active}


@router.put("/departments/{dept_id}")
def update_department(
    dept_id: int,
    payload: DepartmentUpdateRequest,
    request: Request,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    d = db.query(Department).filter(Department.id == dept_id).first()
    if not d:
        raise HTTPException(status_code=404, detail="Department not found.")
    for field, val in payload.model_dump(exclude_none=True).items():
        setattr(d, field, val)
    log_audit(
        db,
        action="admin.update_department",
        entity_type="department",
        entity_id=d.id,
        actor=admin,
        details=payload.model_dump(exclude_none=True),
        ip_address=request.client.host if request.client else None,
    )
    db.commit()
    return {"id": d.id, "code": d.code, "name": d.name, "is_active": d.is_active}


# --- Regions Management ---

@router.get("/regions")
def list_regions(admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    rows = db.query(Region).order_by(Region.name.asc()).all()
    out = []
    for r in rows:
        out.append(
            {
                "id": r.id,
                "code": r.code,
                "name": r.name,
                "district": r.district,
                "state": r.state,
                "zone": r.zone,
                "center_lat": r.center_lat,
                "center_lng": r.center_lng,
                "is_active": r.is_active,
                "officer_count": len(r.officers),
                "complaint_count": db.query(func.count(Complaint.id)).filter(Complaint.region_id == r.id).scalar() or 0,
            }
        )
    return out


@router.post("/regions", status_code=status.HTTP_201_CREATED)
def create_region(
    payload: RegionCreateRequest,
    request: Request,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    code = payload.code.strip().upper()
    if db.query(Region).filter((Region.code == code) | (Region.name == payload.name.strip())).first():
        raise HTTPException(status_code=400, detail="Region code or name already exists.")
    r = Region(
        code=code,
        name=payload.name.strip(),
        district=payload.district,
        state=payload.state,
        zone=payload.zone,
        center_lat=payload.center_lat,
        center_lng=payload.center_lng,
        is_active=payload.is_active,
    )
    db.add(r)
    db.flush()
    log_audit(
        db,
        action="admin.create_region",
        entity_type="region",
        entity_id=r.id,
        actor=admin,
        details={"code": r.code, "name": r.name},
        ip_address=request.client.host if request.client else None,
    )
    db.commit()
    db.refresh(r)
    return {"id": r.id, "code": r.code, "name": r.name, "is_active": r.is_active}


@router.put("/regions/{region_id}")
def update_region(
    region_id: int,
    payload: RegionUpdateRequest,
    request: Request,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    r = db.query(Region).filter(Region.id == region_id).first()
    if not r:
        raise HTTPException(status_code=404, detail="Region not found.")
    for field, val in payload.model_dump(exclude_none=True).items():
        setattr(r, field, val)
    log_audit(
        db,
        action="admin.update_region",
        entity_type="region",
        entity_id=r.id,
        actor=admin,
        details=payload.model_dump(exclude_none=True),
        ip_address=request.client.host if request.client else None,
    )
    db.commit()
    return {"id": r.id, "code": r.code, "name": r.name, "is_active": r.is_active}


# --- Categories & AI Configuration ---

@router.get("/categories")
def list_categories(admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    rows = db.query(ComplaintCategory).order_by(ComplaintCategory.name.asc()).all()
    out = []
    for c in rows:
        examples = []
        if c.semantic_examples:
            try:
                examples = json.loads(c.semantic_examples)
            except Exception:
                examples = []
        out.append(
            {
                "id": c.id,
                "code": c.code,
                "name": c.name,
                "description": c.description,
                "semantic_examples": examples,
                "default_priority": c.default_priority,
                "department_id": c.department_id,
                "department_name": c.department.name if c.department else None,
                "sla_days": c.sla_days,
                "is_active": c.is_active,
            }
        )
    return out


@router.post("/categories", status_code=status.HTTP_201_CREATED)
def create_category(
    payload: CategoryCreateRequest,
    request: Request,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    code = payload.code.strip().upper()
    if db.query(ComplaintCategory).filter((ComplaintCategory.code == code) | (ComplaintCategory.name == payload.name.strip())).first():
        raise HTTPException(status_code=400, detail="Category code or name already exists.")
    c = ComplaintCategory(
        code=code,
        name=payload.name.strip(),
        description=payload.description,
        semantic_examples=json.dumps(payload.semantic_examples or [], ensure_ascii=False),
        default_priority=payload.default_priority,
        department_id=payload.department_id,
        sla_days=payload.sla_days,
        is_active=payload.is_active,
    )
    db.add(c)
    db.flush()
    log_audit(
        db,
        action="admin.create_category",
        entity_type="category",
        entity_id=c.id,
        actor=admin,
        details={"code": c.code, "name": c.name, "department_id": c.department_id},
        ip_address=request.client.host if request.client else None,
    )
    db.commit()
    return {"id": c.id, "code": c.code, "name": c.name}


@router.put("/categories/{cat_id}")
def update_category(
    cat_id: int,
    payload: CategoryUpdateRequest,
    request: Request,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    c = db.query(ComplaintCategory).filter(ComplaintCategory.id == cat_id).first()
    if not c:
        raise HTTPException(status_code=404, detail="Category not found.")
    data = payload.model_dump(exclude_none=True)
    if "semantic_examples" in data:
        c.semantic_examples = json.dumps(data.pop("semantic_examples"), ensure_ascii=False)
    for k, v in data.items():
        setattr(c, k, v)
    log_audit(
        db,
        action="admin.update_category",
        entity_type="category",
        entity_id=c.id,
        actor=admin,
        details=payload.model_dump(exclude_none=True),
        ip_address=request.client.host if request.client else None,
    )
    db.commit()
    return {"id": c.id, "code": c.code, "name": c.name}


@router.get("/ai-status")
def get_ai_status(admin: User = Depends(require_admin)):
    return ai_engine.get_status()


@router.post("/ai-preload")
def preload_ai_model(admin: User = Depends(require_admin)):
    return ai_engine.preload_model()


# --- AI Review Queue ---

@router.get("/ai-review")
def list_ai_review_queue(
    status_filter: str = Query(default="open", alias="status"),
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    q = db.query(AIReviewQueue)
    if status_filter != "all":
        q = q.filter(AIReviewQueue.status == status_filter)
    rows = q.order_by(AIReviewQueue.created_at.desc()).all()
    items = []
    for r in rows:
        c = r.complaint
        items.append(
            {
                "id": r.id,
                "complaint_id": r.complaint_id,
                "complaint_code": c.complaint_code if c else None,
                "complaint_status": c.status if c else None,
                "region_name": c.region.name if c and c.region else None,
                "department_name": c.department.name if c and c.department else None,
                "predicted_category": c.ai_analysis.predicted_category_name if c and c.ai_analysis else None,
                "confidence": c.ai_analysis.category_confidence if c and c.ai_analysis else None,
                "is_fallback": c.ai_analysis.is_fallback if c and c.ai_analysis else False,
                "summary": c.ai_analysis.summary if c and c.ai_analysis else None,
                "review_reason": r.review_reason,
                "details": r.details,
                "status": r.status,
                "resolution_notes": r.resolution_notes,
                "created_at": r.created_at.isoformat() if r.created_at else None,
                "resolved_at": r.resolved_at.isoformat() if r.resolved_at else None,
            }
        )
    return items


@router.post("/ai-review/{review_id}/resolve")
def resolve_ai_review(
    review_id: int,
    payload: AIReviewResolveRequest,
    request: Request,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    item = db.query(AIReviewQueue).filter(AIReviewQueue.id == review_id).first()
    if not item:
        raise HTTPException(status_code=404, detail="AI review item not found.")

    item.status = "dismissed" if payload.status == "dismissed" else "resolved"
    item.resolved_by_id = admin.id
    item.resolution_notes = payload.resolution_notes.strip()
    item.resolved_at = utcnow()

    if item.status == "resolved" and (payload.department_id or payload.category_id or payload.officer_id or payload.priority):
        complaint = item.complaint
        if complaint:
            admin_transfer_or_assign(
                db=db,
                complaint=complaint,
                admin=admin,
                reason=f"AI Review approved: {payload.resolution_notes.strip()}",
                department_id=payload.department_id,
                officer_id=payload.officer_id,
                category_id=payload.category_id,
                priority=payload.priority,
                assignment_type="admin_assign",
                ip_address=request.client.host if request.client else None,
            )
            return {"message": "AI review resolved and complaint assigned."}

    log_audit(
        db,
        action="admin.resolve_ai_review",
        entity_type="ai_review_queue",
        entity_id=item.id,
        actor=admin,
        details={"status": item.status, "notes": item.resolution_notes},
        ip_address=request.client.host if request.client else None,
    )
    db.commit()
    return {"message": f"AI review item marked {item.status}."}


# --- Duplicate Clusters & Matches ---

@router.get("/clusters")
def list_clusters(admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    clusters = db.query(ComplaintCluster).order_by(ComplaintCluster.updated_at.desc()).all()
    cluster_items = []
    for cl in clusters:
        cluster_items.append(
            {
                "id": cl.id,
                "cluster_code": cl.cluster_code,
                "title": cl.title,
                "category_name": cl.category.name if cl.category else None,
                "region_name": cl.region.name if cl.region else None,
                "status": cl.status,
                "complaint_count": cl.complaint_count,
                "avg_similarity": cl.avg_similarity,
                "summary": cl.summary,
                "complaints": [serialize_complaint_summary(c, include_citizen=True) for c in cl.complaints],
                "created_at": cl.created_at.isoformat() if cl.created_at else None,
            }
        )

    dups = db.query(DuplicateMatch).order_by(DuplicateMatch.created_at.desc()).limit(50).all()
    match_items = []
    for dm in dups:
        match_items.append(
            {
                "id": dm.id,
                "source_complaint_id": dm.source_complaint_id,
                "source_code": dm.source_complaint.complaint_code if dm.source_complaint else None,
                "matched_complaint_id": dm.matched_complaint_id,
                "matched_code": dm.matched_complaint.complaint_code if dm.matched_complaint else None,
                "similarity_score": dm.similarity_score,
                "same_region": dm.same_region,
                "same_category": dm.same_category,
                "match_method": dm.match_method,
                "review_status": dm.review_status,
                "created_at": dm.created_at.isoformat() if dm.created_at else None,
            }
        )
    return {"clusters": cluster_items, "duplicate_matches": match_items}


@router.post("/duplicates/{match_id}/review")
def review_duplicate_match(
    match_id: int,
    payload: DuplicateReviewRequest,
    request: Request,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    dm = db.query(DuplicateMatch).filter(DuplicateMatch.id == match_id).first()
    if not dm:
        raise HTTPException(status_code=404, detail="Duplicate match not found.")
    if payload.review_status not in {"confirmed_cluster", "dismissed"}:
        raise HTTPException(status_code=400, detail="Invalid review status.")
    dm.review_status = payload.review_status
    dm.reviewed_by_id = admin.id
    dm.reviewed_at = utcnow()
    log_audit(
        db,
        action="admin.review_duplicate",
        entity_type="duplicate_match",
        entity_id=dm.id,
        actor=admin,
        details={"review_status": dm.review_status},
        ip_address=request.client.host if request.client else None,
    )
    db.commit()
    return {"message": f"Duplicate match updated to {dm.review_status}."}


# --- Transfers & Escalations ---

@router.get("/escalations")
def list_escalations(admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    escalated = (
        db.query(Complaint)
        .filter(
            (Complaint.status.in_(["Escalated", "Transferred", "Reopened"]))
            | ((Complaint.is_overdue == True) & (Complaint.status != "Citizen-Verified Resolved"))
        )
        .order_by(Complaint.updated_at.desc())
        .all()
    )
    requests = (
        db.query(ComplaintResponse)
        .filter(ComplaintResponse.response_type == "escalation_request")
        .order_by(ComplaintResponse.created_at.desc())
        .limit(40)
        .all()
    )
    return {
        "complaints": [serialize_complaint_summary(c, include_citizen=True) for c in escalated],
        "requests": [
            {
                "id": r.id,
                "complaint_id": r.complaint_id,
                "complaint_code": r.complaint.complaint_code if r.complaint else None,
                "author_name": r.author.full_name if r.author else "Officer",
                "message": r.message,
                "created_at": r.created_at.isoformat() if r.created_at else None,
            }
            for r in requests
        ],
    }


# --- Audit Logs ---

@router.get("/audit-logs")
def list_audit_logs(
    action: Optional[str] = Query(default=None),
    limit: int = Query(default=150, ge=1, le=500),
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    q = db.query(AuditLog)
    if action and action.strip():
        q = q.filter(AuditLog.action.ilike(f"%{action.strip()}%"))
    rows = q.order_by(AuditLog.created_at.desc()).limit(limit).all()
    return [
        {
            "id": a.id,
            "actor_email": a.actor_email,
            "actor_role": a.actor_role,
            "action": a.action,
            "entity_type": a.entity_type,
            "entity_id": a.entity_id,
            "details_json": a.details_json,
            "ip_address": a.ip_address,
            "created_at": a.created_at.isoformat() if a.created_at else None,
        }
        for a in rows
    ]


# --- System Settings ---

DEFAULT_SETTINGS = {
    "ai_confidence_threshold": (str(settings.AI_CONFIDENCE_THRESHOLD), "Minimum AI similarity score for auto-routing."),
    "ai_duplicate_threshold": (str(settings.AI_DUPLICATE_THRESHOLD), "Similarity threshold for flagging duplicate complaints."),
    "ai_resolution_relevance_threshold": (str(settings.AI_RESOLUTION_RELEVANCE_THRESHOLD), "Minimum relevance score for AI resolution quality check."),
    "default_sla_days": (str(settings.DEFAULT_SLA_DAYS), "Default SLA turnaround time in days."),
    "auto_escalate_overdue_days": ("3", "Days past SLA before admin escalation alert."),
    "portal_announcement": ("Hackathon demo prototype — all departments, regions, and records are synthetic.", "Banner notice displayed on portal."),
}


@router.get("/settings")
def get_settings(admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    rows = db.query(SystemSetting).all()
    existing = {r.key: r for r in rows}
    out = {}
    for key, (default_val, desc) in DEFAULT_SETTINGS.items():
        if key in existing:
            out[key] = {"value": existing[key].value, "description": existing[key].description or desc}
        else:
            out[key] = {"value": default_val, "description": desc}
    out["ai_engine_status"] = ai_engine.get_status()
    out["translation_status"] = get_translation_status()
    return out


@router.put("/settings")
def update_settings(
    payload: SettingsUpdateRequest,
    request: Request,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    for key, val in payload.settings.items():
        if key not in DEFAULT_SETTINGS:
            continue
        row = db.query(SystemSetting).filter(SystemSetting.key == key).first()
        if row:
            row.value = str(val)
            row.updated_by_id = admin.id
        else:
            db.add(
                SystemSetting(
                    key=key,
                    value=str(val),
                    description=DEFAULT_SETTINGS[key][1],
                    updated_by_id=admin.id,
                )
            )
    log_audit(
        db,
        action="admin.update_settings",
        entity_type="system_settings",
        entity_id="global",
        actor=admin,
        details=payload.settings,
        ip_address=request.client.host if request.client else None,
    )
    db.commit()
    return {"message": "Settings updated successfully."}


# --- State Admin Overview, District & Department Performance, Delayed, Employees ---

@router.get("/state-overview")
def admin_state_overview(admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    refresh_overdue_flags(db)
    all_c = db.query(Complaint).all()
    total = len(all_c)
    resolved = [c for c in all_c if c.status == "Citizen-Verified Resolved"]
    delayed = [c for c in all_c if c.is_overdue and c.status not in ("Citizen-Verified Resolved", "Rejected")]
    pending = [c for c in all_c if c.status not in ("Citizen-Verified Resolved", "Rejected")]
    durs = [(c.resolved_at - c.created_at).total_seconds() / 3600.0 for c in resolved if c.resolved_at and c.created_at]
    active_officers = db.query(func.count(User.id)).filter(User.role == "officer", User.is_active == True).scalar() or 0
    total_depts = db.query(func.count(Department.id)).filter(Department.is_active == True).scalar() or 0
    total_districts = db.query(func.count(District.id)).filter(District.is_active == True).scalar() or 0
    if total_districts == 0:
        total_districts = db.query(func.count(Region.id)).filter(Region.is_active == True).scalar() or 0

    # District-wise stats
    dist_map = {}
    for d in db.query(District).filter(District.is_active == True).all():
        dist_map[d.name] = {"district": d.name, "state": d.state, "total": 0, "resolved": 0, "pending": 0, "delayed": 0}
    for c in all_c:
        dname = c.district_name or (c.region.district if c.region and c.region.district else (c.region.name if c.region else "Unknown"))
        if dname not in dist_map:
            dist_map[dname] = {"district": dname, "state": c.state_name or "Andhra Pradesh", "total": 0, "resolved": 0, "pending": 0, "delayed": 0}
        dist_map[dname]["total"] += 1
        if c.status == "Citizen-Verified Resolved":
            dist_map[dname]["resolved"] += 1
        elif c.status != "Rejected":
            dist_map[dname]["pending"] += 1
        if c.is_overdue and c.status not in ("Citizen-Verified Resolved", "Rejected"):
            dist_map[dname]["delayed"] += 1

    districts_list = sorted(dist_map.values(), key=lambda x: (-x["total"], x["district"]))
    for row in districts_list:
        row["resolution_rate"] = round((row["resolved"] / row["total"]) * 100, 1) if row["total"] else 0.0

    return {
        "total_complaints": total,
        "resolved_complaints": len(resolved),
        "pending_complaints": len(pending),
        "delayed_complaints": len(delayed),
        "awaiting_department_assignment": sum(1 for c in all_c if c.department_id is None and c.status not in ("Citizen-Verified Resolved", "Rejected")),
        "awaiting_officer_assignment": sum(1 for c in all_c if c.department_id is not None and c.assigned_officer_id is None and c.status not in ("Citizen-Verified Resolved", "Rejected")),
        "in_progress": sum(1 for c in all_c if c.status == "In Progress"),
        "awaiting_verification": sum(1 for c in all_c if c.status in ("Awaiting Citizen Verification", "Resolution Submitted")),
        "citizen_verified": len(resolved),
        "reopened": sum(1 for c in all_c if c.status == "Reopened"),
        "pending_transfers": db.query(func.count(DepartmentTransfer.id)).filter(DepartmentTransfer.transfer_status == "pending").scalar() or 0,
        "active_officers": active_officers,
        "total_departments": total_depts,
        "total_districts": total_districts,
        "avg_resolution_hours": round(sum(durs) / len(durs), 1) if durs else None,
        "districts": districts_list,
    }


@router.get("/districts/{district_name}/performance")
def admin_district_performance(district_name: str, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    refresh_overdue_flags(db)
    target = district_name.strip().lower()
    all_c = db.query(Complaint).all()
    comps = [
        c for c in all_c
        if (c.district_name and c.district_name.strip().lower() == target)
        or (c.region and c.region.district and c.region.district.strip().lower() == target)
        or (c.region and c.region.name and c.region.name.strip().lower() == target)
    ]
    resolved = [c for c in comps if c.status == "Citizen-Verified Resolved"]
    delayed = [c for c in comps if c.is_overdue and c.status not in ("Citizen-Verified Resolved", "Rejected")]
    pending = [c for c in comps if c.status not in ("Citizen-Verified Resolved", "Rejected")]

    dept_buckets = {}
    off_buckets = {}
    for c in comps:
        dn = c.department.name if c.department else "Unassigned"
        if dn not in dept_buckets:
            dept_buckets[dn] = {"department": dn, "total": 0, "resolved": 0, "pending": 0, "delayed": 0}
        dept_buckets[dn]["total"] += 1
        if c.status == "Citizen-Verified Resolved":
            dept_buckets[dn]["resolved"] += 1
        elif c.status != "Rejected":
            dept_buckets[dn]["pending"] += 1
        if c.is_overdue and c.status not in ("Citizen-Verified Resolved", "Rejected"):
            dept_buckets[dn]["delayed"] += 1

        if c.assigned_officer:
            on = c.assigned_officer.full_name
            if on not in off_buckets:
                off_buckets[on] = {"officer": on, "department": dn, "total": 0, "resolved": 0, "pending": 0, "delayed": 0}
            off_buckets[on]["total"] += 1
            if c.status == "Citizen-Verified Resolved":
                off_buckets[on]["resolved"] += 1
            elif c.status != "Rejected":
                off_buckets[on]["pending"] += 1
            if c.is_overdue and c.status not in ("Citizen-Verified Resolved", "Rejected"):
                off_buckets[on]["delayed"] += 1

    return {
        "district": district_name,
        "total_complaints": len(comps),
        "resolved_complaints": len(resolved),
        "pending_complaints": len(pending),
        "delayed_complaints": len(delayed),
        "department_performance": list(dept_buckets.values()),
        "officer_performance": list(off_buckets.values()),
    }


@router.get("/department-performance")
def admin_department_performance(admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    refresh_overdue_flags(db)
    depts = db.query(Department).order_by(Department.name.asc()).all()
    out = []
    for d in depts:
        comps = db.query(Complaint).filter(Complaint.department_id == d.id).all()
        resolved = [c for c in comps if c.status == "Citizen-Verified Resolved"]
        awaiting_verify = [c for c in comps if c.status in ("Awaiting Citizen Verification", "Resolution Submitted")]
        high_pri = [c for c in comps if c.priority in ("High", "Urgent") and c.status not in ("Citizen-Verified Resolved", "Rejected")]
        delayed = [c for c in comps if c.is_overdue and c.status not in ("Citizen-Verified Resolved", "Rejected")]
        durs = [(c.resolved_at - c.created_at).total_seconds() / 3600.0 for c in resolved if c.resolved_at and c.created_at]
        out.append({
            "id": d.id,
            "code": d.code,
            "name": d.name,
            "total": len(comps),
            "resolved": len(resolved),
            "citizen_verified": len(resolved),
            "awaiting_verification": len(awaiting_verify),
            "high_priority": len(high_pri),
            "pending": max(0, len(comps) - len(resolved)),
            "delayed": len(delayed),
            "resolution_rate": round((len(resolved) / len(comps)) * 100, 1) if comps else 0.0,
            "avg_resolution_hours": round(sum(durs) / len(durs), 1) if durs else None,
        })
    return out


@router.get("/five-departments")
def admin_five_departments(admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    """Dynamic statewide metrics for the 5 primary departments with mutually exclusive status counts."""
    from backend.routers.serializers import DEPT_STATUS_GROUPS, get_status_group

    refresh_overdue_flags(db)
    codes = ["WATER", "ELECTRICITY", "SANITATION", "ROADS", "HEALTH"]
    out = []
    for code in codes:
        d = db.query(Department).filter(Department.code == code).first()
        if not d:
            continue
        comps = db.query(Complaint).filter(Complaint.department_id == d.id).all()
        buckets = {k: 0 for k in DEPT_STATUS_GROUPS}
        for c in comps:
            buckets[get_status_group(c.status)] += 1

        verified = buckets["citizen_verified"]
        awaiting = buckets["awaiting_citizen_confirmation"]
        high = sum(1 for c in comps if c.priority in ("High", "Urgent") and c.status not in ("Citizen-Verified Resolved", "Rejected"))
        delayed = sum(1 for c in comps if c.is_overdue and c.status not in ("Citizen-Verified Resolved", "Rejected"))
        pending = sum(1 for c in comps if c.status not in ("Citizen-Verified Resolved", "Rejected"))
        emp_count = db.query(func.count(DepartmentEmployee.id)).filter(DepartmentEmployee.department_id == d.id).scalar() or 0
        out.append({
            "id": d.id,
            "code": d.code,
            "name": d.name,
            "total": len(comps),
            "newly_submitted": buckets["newly_submitted"],
            "assigned": buckets["assigned"],
            "in_progress": buckets["in_progress"],
            "awaiting_officer_approval": buckets["awaiting_officer_approval"],
            "awaiting_citizen_confirmation": awaiting,
            "citizen_verified": verified,
            "reopened": buckets["reopened"],
            "rejected": buckets["rejected"],
            # Backward-compatible fields used by existing pages/tests
            "pending": pending,
            "high_priority": high,
            "delayed": delayed,
            "resolved": verified,
            "awaiting_verification": awaiting,
            "employee_count": emp_count,
        })
    return out


@router.get("/statewide-issues")
def admin_statewide_issues(admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    """Dynamic statewide complaint groups table."""
    clusters = db.query(ComplaintCluster).order_by(ComplaintCluster.complaint_count.desc(), ComplaintCluster.updated_at.desc()).all()
    items = []
    for cl in clusters:
        comps = cl.complaints or []
        items.append({
            "id": cl.id,
            "cluster_code": cl.cluster_code,
            "issue": cl.title,
            "department": cl.department.name if cl.department else "Under Review",
            "locality": cl.locality_name or (cl.region.name if cl.region else "—"),
            "affected_citizens": max(cl.complaint_count or 0, len(comps)),
            "priority": cl.priority or "Medium",
            "status": cl.status,
        })
    return items


@router.get("/transfer-requests")
def admin_list_transfer_requests(
    status_filter: str = Query(default="all", alias="status"),
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    q = db.query(DepartmentTransfer)
    if status_filter and status_filter != "all":
        q = q.filter(DepartmentTransfer.transfer_status == status_filter)
    rows = q.order_by(DepartmentTransfer.created_at.desc()).limit(200).all()
    return [
        {
            "id": t.id,
            "complaint_id": t.complaint_id,
            "complaint_code": t.complaint.complaint_code if t.complaint else None,
            "complaint_title": (t.complaint.title or t.complaint.original_description[:80]) if t.complaint else None,
            "original_department_id": t.original_department_id,
            "original_department_name": t.original_department.name if t.original_department else "Unassigned",
            "recommended_department_id": t.recommended_department_id,
            "recommended_department_name": t.recommended_department.name if t.recommended_department else "Admin Review Queue",
            "final_department_id": t.final_department_id,
            "final_department_name": t.final_department.name if t.final_department else None,
            "reason": t.reason,
            "transfer_status": t.transfer_status,
            "requested_by_name": t.requested_by.full_name if t.requested_by else "Officer",
            "approved_by_name": t.approved_by.full_name if t.approved_by else None,
            "decision_notes": t.decision_notes,
            "created_at": t.created_at.isoformat() if t.created_at else None,
            "decided_at": t.decided_at.isoformat() if t.decided_at else None,
        }
        for t in rows
    ]


@router.post("/transfer-requests/{transfer_id}/decide")
def admin_decide_transfer_request(
    transfer_id: int,
    payload: TransferDecisionRequest,
    request: Request,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    tr = db.query(DepartmentTransfer).filter(DepartmentTransfer.id == transfer_id).first()
    if not tr:
        raise HTTPException(status_code=404, detail="Transfer request not found.")
    if tr.transfer_status != "pending":
        raise HTTPException(status_code=400, detail=f"Transfer request already decided ({tr.transfer_status}).")
    complaint = tr.complaint
    if not complaint:
        raise HTTPException(status_code=404, detail="Associated complaint not found.")

    decision = payload.decision.strip().lower()
    if decision not in ("approve", "reject"):
        raise HTTPException(status_code=400, detail="Decision must be 'approve' or 'reject'.")

    tr.approved_by_id = admin.id
    tr.decision_notes = payload.decision_notes.strip() if payload.decision_notes else None
    tr.decided_at = utcnow()

    if decision == "approve":
        target_id = payload.final_department_id or tr.recommended_department_id
        if not target_id:
            raise HTTPException(status_code=400, detail="Please specify the target department to approve transfer.")
        target_dept = db.query(Department).filter(Department.id == target_id, Department.is_active == True).first()
        if not target_dept:
            raise HTTPException(status_code=404, detail="Target department not found.")

        old_dept_name = tr.original_department.name if tr.original_department else "Unassigned"
        tr.final_department_id = target_dept.id
        tr.transfer_status = "approved"

        for a in complaint.assignments:
            if a.is_current:
                a.is_current = False

        complaint.department_id = target_dept.id
        complaint.assigned_employee_id = None
        new_officer = _pick_regional_officer(db, target_dept.id, complaint.region_id)
        if not new_officer:
            op_fb = (
                db.query(OfficerProfile)
                .join(User, OfficerProfile.user_id == User.id)
                .filter(User.is_active == True, OfficerProfile.department_id == target_dept.id)
                .first()
            )
            new_officer = op_fb.user if op_fb else None
        complaint.assigned_officer_id = new_officer.id if new_officer else None

        from backend.models import ComplaintAssignment
        db.add(
            ComplaintAssignment(
                complaint_id=complaint.id,
                department_id=target_dept.id,
                region_id=complaint.region_id,
                officer_id=new_officer.id if new_officer else None,
                assigned_by_id=admin.id,
                assignment_type="transfer",
                reason=f"Transfer approved by Admin from {old_dept_name} to {target_dept.name}. Reason: {tr.reason}",
                is_current=True,
            )
        )
        _record_status(db, complaint, "Transferred", admin, f"Transfer approved from {old_dept_name} to {target_dept.name}.", True)
        _record_status(db, complaint, "Assigned", admin, f"Assigned to {target_dept.name} queue.", True)

        if new_officer:
            create_notification(
                db,
                user_id=new_officer.id,
                notification_type="transfer_approved",
                title=f"Transfer Approved: {complaint.complaint_code}",
                message=f"Transferred from {old_dept_name} to {target_dept.name}. Reason: {tr.reason[:160]}",
                complaint_id=complaint.id,
                link_url=f"/officer/complaints/{complaint.id}",
            )
        if tr.requested_by_id:
            create_notification(
                db,
                user_id=tr.requested_by_id,
                notification_type="transfer_approved",
                title=f"Transfer Approved: {complaint.complaint_code}",
                message=f"Your transfer recommendation to {target_dept.name} was approved.",
                complaint_id=complaint.id,
            )
        create_notification(
            db,
            user_id=complaint.citizen_id,
            notification_type="status_changed",
            title=f"Department Updated: {complaint.complaint_code}",
            message=f"Your complaint has been transferred to {target_dept.name}.",
            complaint_id=complaint.id,
            link_url=f"/citizen/complaints/{complaint.id}",
        )
        log_audit(
            db,
            action="admin.approve_transfer",
            entity_type="department_transfer",
            entity_id=tr.id,
            actor=admin,
            details={"complaint_code": complaint.complaint_code, "from": old_dept_name, "to": target_dept.name},
            ip_address=request.client.host if request.client else None,
        )
        db.commit()
        return {"message": f"Transfer approved. Complaint {complaint.complaint_code} moved to {target_dept.name}.", "transfer_status": "approved"}

    tr.transfer_status = "rejected"
    if tr.requested_by_id:
        create_notification(
            db,
            user_id=tr.requested_by_id,
            notification_type="transfer_rejected",
            title=f"Transfer Recommendation Rejected: {complaint.complaint_code}",
            message=payload.decision_notes.strip() if payload.decision_notes else "Admin kept the complaint in your department.",
            complaint_id=complaint.id,
            link_url=f"/officer/complaints/{complaint.id}",
        )
    log_audit(
        db,
        action="admin.reject_transfer",
        entity_type="department_transfer",
        entity_id=tr.id,
        actor=admin,
        details={"complaint_code": complaint.complaint_code, "decision_notes": payload.decision_notes},
        ip_address=request.client.host if request.client else None,
    )
    db.commit()
    return {"message": f"Transfer recommendation rejected for {complaint.complaint_code}.", "transfer_status": "rejected"}


@router.get("/reassignments")
def admin_list_reassignments(admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    from backend.models import ComplaintAssignment
    rows = (
        db.query(ComplaintAssignment)
        .filter(ComplaintAssignment.assignment_type.in_(["wrong_department_reassign", "wrong_dept_admin_review", "transfer"]))
        .order_by(ComplaintAssignment.created_at.desc())
        .limit(100)
        .all()
    )
    return [
        {
            "id": a.id,
            "complaint_id": a.complaint_id,
            "complaint_code": a.complaint.complaint_code if a.complaint else None,
            "new_department": a.department.name if a.department else "Pending Verification",
            "assigned_by": a.assigned_by.full_name if a.assigned_by else "System",
            "assignment_type": a.assignment_type,
            "reason": a.reason,
            "created_at": a.created_at.isoformat() if a.created_at else None,
        }
        for a in rows
    ]


@router.get("/verification-monitoring")
def admin_verification_monitoring(admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    """Statewide citizen verification monitoring, resolution details & high-rejection department alerts."""
    from backend.models import CitizenVerification
    all_c = db.query(Complaint).all()
    awaiting = [c for c in all_c if c.status in ("Awaiting Citizen Verification", "Resolution Submitted")]
    verified = [c for c in all_c if c.status == "Citizen-Verified Resolved"]
    reopened = [c for c in all_c if c.status == "Reopened" or (c.reopen_count or 0) > 0]
    rejected_by_citizen = db.query(CitizenVerification).filter(CitizenVerification.is_resolved == False).order_by(CitizenVerification.created_at.desc()).all()

    dept_stats = []
    high_rejection_depts = []
    for d in db.query(Department).order_by(Department.name.asc()).all():
        d_comps = [c for c in all_c if c.department_id == d.id]
        if not d_comps:
            continue
        comp_ids = [c.id for c in d_comps]
        verifs = db.query(CitizenVerification).filter(CitizenVerification.complaint_id.in_(comp_ids)).all()
        ratings = [v.satisfaction_rating for v in verifs if v.satisfaction_rating is not None]
        sat_yes = sum(1 for v in verifs if v.is_resolved)
        sat_no = sum(1 for v in verifs if not v.is_resolved)
        total_v = sat_yes + sat_no
        rej_rate = round((sat_no / total_v) * 100, 1) if total_v else 0.0
        is_high_rej = sat_no >= 2 or (total_v >= 1 and rej_rate >= 50.0)
        entry = {
            "department": d.name,
            "verified_count": sat_yes,
            "rejected_count": sat_no,
            "rejection_rate": rej_rate,
            "high_rejection_flag": is_high_rej,
            "avg_rating": round(sum(ratings) / len(ratings), 2) if ratings else None,
        }
        dept_stats.append(entry)
        if is_high_rej:
            high_rejection_depts.append(entry)

    def _enrich(c: Complaint):
        d = serialize_complaint_summary(c, include_citizen=True)
        lr = c.resolution_records[0] if c.resolution_records else None
        d["resolution_summary"] = lr.explanation if lr else None
        d["resolution_date"] = (lr.resolution_date.isoformat() if (lr and getattr(lr, "resolution_date", None)) else (lr.created_at.isoformat() if lr else None))
        d["officer_remarks"] = getattr(lr, "remarks", None) if lr else None
        return d

    return {
        "counts": {
            "awaiting_verification": len(awaiting),
            "citizen_verified": len(verified),
            "rejected_by_citizen": len(rejected_by_citizen),
            "reopened": len(reopened),
        },
        "awaiting": [_enrich(c) for c in awaiting[:40]],
        "verified": [_enrich(c) for c in verified[:40]],
        "reopened": [_enrich(c) for c in reopened[:40]],
        "rejected_responses": [
            {
                "id": v.id,
                "complaint_id": v.complaint_id,
                "complaint_code": v.complaint.complaint_code if v.complaint else None,
                "department_name": v.complaint.department.name if (v.complaint and v.complaint.department) else "—",
                "reopen_reason": v.reopen_reason or v.feedback_comment,
                "created_at": v.created_at.isoformat() if v.created_at else None,
            }
            for v in rejected_by_citizen[:40]
        ],
        "department_satisfaction": dept_stats,
        "high_rejection_departments": high_rejection_depts,
    }


@router.get("/delayed")
def admin_delayed_complaints(admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    refresh_overdue_flags(db)
    rows = (
        db.query(Complaint)
        .filter(Complaint.is_overdue == True, Complaint.status.notin_(["Citizen-Verified Resolved", "Rejected"]))
        .order_by(Complaint.due_date.asc())
        .all()
    )
    return [
        {
            "id": c.id,
            "complaint_code": c.complaint_code,
            "department_name": c.department.name if c.department else "Unassigned",
            "district_name": c.district_name or (c.region.district if c.region else "—"),
            "locality": c.village_name or c.location_text or "—",
            "officer_name": c.assigned_officer.full_name if c.assigned_officer else "Unassigned",
            "employee_name": c.assigned_employee.full_name if c.assigned_employee else "Unassigned",
            "pending_days": compute_pending_days(c),
            "overdue_days": compute_overdue_days(c),
            "priority": c.priority,
            "status": c.status,
            "delay_reason": c.delay_reason or "Exceeded expected resolution deadline",
        }
        for c in rows
    ]


@router.post("/complaints/{complaint_id}/escalate")
def admin_escalate_complaint(
    complaint_id: int,
    request: Request,
    reason: str = Query(default="Escalated by State Administrator due to unresolved delay."),
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    c = db.query(Complaint).filter(Complaint.id == complaint_id).first()
    if not c:
        raise HTTPException(status_code=404, detail="Complaint not found.")
    c.priority = "Urgent"
    c.delay_reason = reason
    _record_status(db, c, "Escalated", admin, f"Admin Escalation: {reason}", True)
    log_audit(
        db,
        action="admin.escalate_complaint",
        entity_type="complaint",
        entity_id=c.complaint_code,
        actor=admin,
        details={"reason": reason},
        ip_address=request.client.host if request.client else None,
    )
    db.commit()
    return {"message": f"Complaint {c.complaint_code} escalated to Urgent priority."}


@router.get("/employees")
def admin_list_employees(admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    rows = db.query(DepartmentEmployee).order_by(DepartmentEmployee.department_id.asc(), DepartmentEmployee.full_name.asc()).all()
    out = []
    for e in rows:
        assigned = db.query(func.count(Complaint.id)).filter(Complaint.assigned_employee_id == e.id).scalar() or 0
        completed = db.query(func.count(Complaint.id)).filter(
            Complaint.assigned_employee_id == e.id,
            Complaint.status.in_(["Citizen-Verified Resolved", "Awaiting Citizen Verification"]),
        ).scalar() or 0
        out.append({
            "id": e.id,
            "employee_code": e.employee_code,
            "full_name": e.full_name,
            "designation": e.designation,
            "email": e.email,
            "mobile": e.mobile,
            "department_id": e.department_id,
            "department_name": e.department.name if e.department else "—",
            "region_name": e.region.name if e.region else "—",
            "is_active": e.is_active,
            "assigned_workload": assigned,
            "active_tasks": max(0, assigned - completed),
            "completed_tasks": completed,
        })
    return out


@router.post("/employees", status_code=status.HTTP_201_CREATED)
def admin_create_employee(
    payload: EmployeeCreateRequest,
    request: Request,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    code = payload.employee_code.strip().upper()
    if db.query(DepartmentEmployee).filter(DepartmentEmployee.employee_code == code).first():
        raise HTTPException(status_code=400, detail="Employee code already exists.")
    emp = DepartmentEmployee(
        employee_code=code,
        full_name=payload.full_name.strip(),
        designation=payload.designation.strip(),
        email=payload.email.strip() if payload.email else None,
        mobile=payload.mobile.strip() if payload.mobile else None,
        department_id=payload.department_id,
        region_id=payload.region_id,
        district_id=payload.district_id,
        is_active=True,
    )
    db.add(emp)
    db.flush()
    log_audit(
        db,
        action="admin.create_employee",
        entity_type="department_employee",
        entity_id=emp.employee_code,
        actor=admin,
        details={"full_name": emp.full_name, "department_id": emp.department_id},
        ip_address=request.client.host if request.client else None,
    )
    db.commit()
    return {"id": emp.id, "employee_code": emp.employee_code, "full_name": emp.full_name}


@router.put("/employees/{emp_id}")
def admin_update_employee(
    emp_id: int,
    payload: EmployeeUpdateRequest,
    request: Request,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    emp = db.query(DepartmentEmployee).filter(DepartmentEmployee.id == emp_id).first()
    if not emp:
        raise HTTPException(status_code=404, detail="Employee not found.")
    for k, v in payload.model_dump(exclude_none=True).items():
        setattr(emp, k, v)
    log_audit(
        db,
        action="admin.update_employee",
        entity_type="department_employee",
        entity_id=emp.employee_code,
        actor=admin,
        details=payload.model_dump(exclude_none=True),
        ip_address=request.client.host if request.client else None,
    )
    db.commit()
    return {"id": emp.id, "is_active": emp.is_active}
