from typing import Optional
from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Request, UploadFile, status
from fastapi.responses import FileResponse, JSONResponse
from sqlalchemy import or_
from sqlalchemy.orm import Session

from backend.auth import get_current_user, require_citizen, require_officer_or_admin, require_staff
from backend.config import settings
from backend.database import get_db
from backend.models import (
    Complaint,
    ComplaintCluster,
    ComplaintEvidence,
    ComplaintResponse,
    Department,
    DepartmentEmployee,
    District,
    DuplicateAttempt,
    Mandal,
    Region,
    User,
    Village,
)
from backend.routers.serializers import DEPT_STATUS_GROUPS, serialize_complaint_detail, serialize_complaint_summary
from backend.schemas import (
    AdminTransferRequest,
    CitizenAdditionalInfoRequest,
    CitizenVerificationRequest,
    ComplaintCreateRequest,
    ComplaintUpdateRequest,
    EscalationRecommendRequest,
    NoteCreateRequest,
    ResolutionSubmitRequest,
    StatusUpdateRequest,
)
from backend.services.ai_service import ai_engine
from backend.services.audit_service import log_audit
from backend.services.civic_filter import assess_civic_relevance
from backend.services.location_data_service import upsert_location_to_db
from backend.services.complaint_service import (
    _load_categories_for_ai,
    _pick_regional_officer,
    _record_status,
    _attach_cross_language_cluster,
    admin_transfer_or_assign,
    citizen_verify_resolution,
    find_citizen_duplicate,
    refresh_overdue_flags,
    submit_and_analyze_complaint,
    submit_resolution,
    update_complaint_status,
)
from backend.services.notification_service import create_notification, notify_admins
from backend.services.upload_service import save_evidence_file
import json

router = APIRouter(prefix="/api/complaints", tags=["Complaints"])

# Strict department family mapping so related sub-departments route to the right core officer
DEPARTMENT_FAMILY_CODES = {
    "WATER": ["WATER"],
    "ELECTRICITY": ["ELECTRICITY", "LIGHTING"],
    "LIGHTING": ["LIGHTING"],
    "SANITATION": ["SANITATION", "DRAINAGE"],
    "DRAINAGE": ["DRAINAGE"],
    "ROADS": ["ROADS", "INFRA"],
    "HEALTH": ["HEALTH"],
}

EDITABLE_COMPLAINT_STATUSES = {
    "Submitted",
    "Under AI Analysis",
    "Awaiting Admin Review",
    "Assigned",
    "Pending",
    "New",
    "Delayed",
}


def get_allowed_department_ids(db: Session, department_id: Optional[int]) -> list[int]:
    if not department_id:
        return []
    dept = db.query(Department).filter(Department.id == department_id).first()
    if not dept:
        return [department_id]
    codes = DEPARTMENT_FAMILY_CODES.get(dept.code, [dept.code])
    rows = db.query(Department.id).filter(Department.code.in_(codes)).all()
    return [r[0] for r in rows] or [department_id]


def _check_complaint_access(complaint: Complaint, user: User, db: Optional[Session] = None) -> None:
    if user.role == "admin":
        return
    if user.role == "citizen":
        if complaint.citizen_id != user.id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Access denied. Citizens can only access their own complaints.",
            )
        return
    if user.role == "employee":
        emp_rec = db.query(DepartmentEmployee).filter(DepartmentEmployee.user_id == user.id).first() if db else None
        if not emp_rec:
            raise HTTPException(status_code=403, detail="Employee profile not configured.")
        allowed_depts = get_allowed_department_ids(db, emp_rec.department_id) if db else ([emp_rec.department_id] if emp_rec.department_id else [])
        if complaint.assigned_employee_id == emp_rec.id or (complaint.department_id and complaint.department_id in allowed_depts):
            return
        raise HTTPException(status_code=403, detail="Access denied. Employees can only access complaints in their department.")
    if user.role == "officer":
        op = user.officer_profile
        if not op:
            raise HTTPException(status_code=403, detail="Officer profile not configured.")
        allowed_depts = get_allowed_department_ids(db, op.department_id) if db else ([op.department_id] if op.department_id else [])
        in_dept = bool(complaint.department_id and complaint.department_id in allowed_depts)
        is_direct = (complaint.assigned_officer_id == user.id and in_dept)
        if not (is_direct or in_dept):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Access denied. Officers can only access complaints belonging to their own department.",
            )
        return
    raise HTTPException(status_code=403, detail="Unauthorized role.")


@router.post("", status_code=status.HTTP_201_CREATED)
def create_complaint(
    payload: ComplaintCreateRequest,
    request: Request,
    citizen: User = Depends(require_citizen),
    db: Session = Depends(get_db),
):
    # Resolve region either directly or from district_id / citizen profile / default active region
    region = None
    if payload.region_id:
        region = db.query(Region).filter(Region.id == payload.region_id, Region.is_active == True).first()

    cp = citizen.citizen_profile
    eff_district_id = payload.district_id or (cp.district_id if cp and not payload.district_name else None)
    eff_mandal_id = payload.mandal_id or (cp.mandal_id if cp and not payload.mandal_name else None)
    eff_village_id = payload.village_id or (cp.village_id if cp and not payload.village_name else None)

    district_name = payload.district_name
    mandal_name = payload.mandal_name
    village_name = payload.village_name
    state_name = payload.state_name or (cp.state_name if cp else None)

    if eff_district_id:
        dist = db.query(District).filter(District.id == eff_district_id).first()
        if dist:
            district_name = district_name or dist.name
            state_name = state_name or dist.state
            if not region and dist.region_id:
                region = db.query(Region).filter(Region.id == dist.region_id, Region.is_active == True).first()

    if eff_mandal_id:
        m = db.query(Mandal).filter(Mandal.id == eff_mandal_id).first()
        if m:
            mandal_name = mandal_name or m.name

    if eff_village_id:
        v = db.query(Village).filter(Village.id == eff_village_id).first()
        if v:
            village_name = village_name or v.name

    if payload.district_code or (payload.district_name and payload.state_name):
        resolved = upsert_location_to_db(
            db,
            state_name=state_name,
            district_code=payload.district_code,
            district_name=district_name,
            mandal_code=payload.mandal_code,
            mandal_name=mandal_name,
            village_code=payload.village_code,
            village_name=village_name,
        )
        if resolved.get("district_id"):
            eff_district_id = resolved["district_id"]
            district_name = resolved.get("district_name") or district_name
            state_name = resolved.get("state_name") or state_name
        if resolved.get("mandal_id"):
            eff_mandal_id = resolved["mandal_id"]
            mandal_name = resolved.get("mandal_name") or mandal_name
        if resolved.get("village_id"):
            eff_village_id = resolved["village_id"]
            village_name = resolved.get("village_name") or village_name
        if not region and resolved.get("region_id"):
            region = db.query(Region).filter(Region.id == resolved["region_id"], Region.is_active == True).first()

    if not region and cp and cp.region_id:
        region = db.query(Region).filter(Region.id == cp.region_id, Region.is_active == True).first()
    if not region:
        region = db.query(Region).filter(Region.is_active == True).first()
    if not region:
        raise HTTPException(status_code=400, detail="Selected region is invalid or inactive.")

    is_civic, reject_reason = assess_civic_relevance(payload.title, payload.description)
    if not is_civic:
        raise HTTPException(status_code=400, detail=reject_reason)

    # Same-citizen duplicate detection (prevents unnecessary active duplicates & logs attempt)
    if not payload.allow_duplicate:
        dup_found = find_citizen_duplicate(
            db=db,
            citizen_id=citizen.id,
            description=payload.description,
            title=payload.title,
            village_name=village_name,
            location_text=payload.location_text,
            latitude=payload.latitude,
            longitude=payload.longitude,
        )
        if dup_found:
            orig, sim_score = dup_found
            db.add(
                DuplicateAttempt(
                    citizen_id=citizen.id,
                    original_complaint_id=orig.id,
                    attempted_title=payload.title.strip() if payload.title else None,
                    attempted_description=payload.description.strip(),
                    similarity_score=sim_score,
                    location_text=payload.location_text or village_name,
                    latitude=payload.latitude,
                    longitude=payload.longitude,
                )
            )
            db.commit()
            return JSONResponse(
                status_code=status.HTTP_200_OK,
                content={
                    "is_duplicate": True,
                    "existing_complaint_id": orig.id,
                    "existing_complaint_code": orig.complaint_code,
                    "department_name": orig.department.name if orig.department else "Under Verification",
                    "status": orig.status,
                    "similarity_score": sim_score,
                    "message": (
                        f"This complaint appears to have already been registered. "
                        f"Your existing complaint ID is {orig.complaint_code}. You can track its progress here."
                    ),
                },
            )

    complaint = submit_and_analyze_complaint(
        db=db,
        citizen=citizen,
        region=region,
        description=payload.description,
        title=payload.title,
        declared_language=payload.declared_language,
        location_text=payload.location_text,
        landmark=payload.landmark,
        latitude=payload.latitude,
        longitude=payload.longitude,
        affected_people_estimate=payload.affected_people_estimate,
        issue_duration_days=payload.issue_duration_days,
        ip_address=request.client.host if request.client else None,
        state_name=state_name,
        district_id=eff_district_id,
        district_name=district_name,
        mandal_id=eff_mandal_id,
        mandal_name=mandal_name,
        village_id=eff_village_id,
        village_name=village_name,
        department_hint_id=payload.department_id,
        contact_phone=payload.contact_phone,
        contact_email=payload.contact_email,
    )
    return serialize_complaint_detail(db, complaint, viewer_role="citizen")


@router.get("/community-issues")
def list_community_issues(
    region_id: Optional[int] = Query(default=None),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Privacy-safe list of grouped community civic issues (no personal citizen info exposed)."""
    q = db.query(ComplaintCluster)
    if region_id:
        q = q.filter(ComplaintCluster.region_id == region_id)
    clusters = q.order_by(ComplaintCluster.complaint_count.desc(), ComplaintCluster.updated_at.desc()).limit(50).all()
    items = []
    for cl in clusters:
        items.append(
            {
                "id": cl.id,
                "cluster_code": cl.cluster_code,
                "title": cl.title,
                "locality": cl.locality_name or (cl.region.name if cl.region else "Local Area"),
                "department_name": cl.department.name if cl.department else (cl.category.department.name if cl.category and cl.category.department else "Under Review"),
                "category_name": cl.category.name if cl.category else "Civic Issue",
                "affected_citizens": max(cl.complaint_count or 0, len(cl.complaints or [])),
                "priority": cl.priority or "Medium",
                "status": cl.status,
                "summary": cl.summary,
                "updated_at": cl.updated_at.isoformat() if cl.updated_at else None,
            }
        )
    return items


@router.get("")
def list_complaints(
    status_filter: Optional[str] = Query(default=None, alias="status"),
    status_group: Optional[str] = Query(default=None),
    priority: Optional[str] = Query(default=None),
    region_id: Optional[int] = Query(default=None),
    department_id: Optional[int] = Query(default=None),
    category_id: Optional[int] = Query(default=None),
    overdue_only: bool = Query(default=False),
    search: Optional[str] = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    refresh_overdue_flags(db)
    q = db.query(Complaint)

    if current_user.role == "citizen":
        q = q.filter(Complaint.citizen_id == current_user.id)
    elif current_user.role == "employee":
        emp = db.query(DepartmentEmployee).filter(DepartmentEmployee.user_id == current_user.id).first()
        if not emp or not emp.department_id:
            return {"total": 0, "items": []}
        allowed_depts = get_allowed_department_ids(db, emp.department_id)
        q = q.filter(Complaint.department_id.in_(allowed_depts))
    elif current_user.role == "officer":
        op = current_user.officer_profile
        if not op:
            return {"total": 0, "items": []}
        allowed_depts = get_allowed_department_ids(db, op.department_id)
        if not allowed_depts:
            return {"total": 0, "items": []}
        q = q.filter(Complaint.department_id.in_(allowed_depts))
    elif current_user.role == "admin":
        if region_id:
            q = q.filter(Complaint.region_id == region_id)
        if department_id:
            q = q.filter(Complaint.department_id == department_id)

    if status_group and status_group in DEPT_STATUS_GROUPS:
        q = q.filter(Complaint.status.in_(DEPT_STATUS_GROUPS[status_group]))
    elif status_filter:
        q = q.filter(Complaint.status == status_filter)
    if priority:
        q = q.filter(Complaint.priority == priority)
    if category_id:
        q = q.filter(Complaint.category_id == category_id)
    if overdue_only:
        q = q.filter(Complaint.is_overdue == True, Complaint.status != "Citizen-Verified Resolved")
    if search and search.strip():
        term = f"%{search.strip()}%"
        q = q.filter(
            or_(
                Complaint.complaint_code.ilike(term),
                Complaint.title.ilike(term),
                Complaint.original_description.ilike(term),
                Complaint.location_text.ilike(term),
            )
        )

    total = q.count()
    rows = q.order_by(Complaint.created_at.desc()).offset(offset).limit(limit).all()
    include_citizen = current_user.role in ("officer", "employee", "admin")
    include_ai = current_user.role == "admin"
    return {
        "total": total,
        "items": [serialize_complaint_summary(c, include_citizen=include_citizen, include_ai=include_ai) for c in rows],
    }


@router.get("/awaiting-verification")
def list_awaiting_verification(
    citizen: User = Depends(require_citizen),
    db: Session = Depends(get_db),
):
    """Return complaints submitted by the current citizen that are awaiting their verification."""
    rows = (
        db.query(Complaint)
        .filter(
            Complaint.citizen_id == citizen.id,
            Complaint.status.in_(["Awaiting Citizen Verification", "Resolution Submitted"]),
        )
        .order_by(Complaint.updated_at.desc())
        .all()
    )
    items = []
    for c in rows:
        latest_res = (
            next((r for r in (c.resolution_records or []) if getattr(r, "approval_status", None) == "approved"), None)
            or (c.resolution_records[0] if c.resolution_records else None)
        )
        res_evidence = [
            {
                "id": e.id,
                "original_filename": e.original_filename,
                "content_type": e.content_type,
                "download_url": f"/api/complaints/{c.id}/evidence/{e.id}",
                "created_at": e.created_at.isoformat() if e.created_at else None,
            }
            for e in (c.evidence_files or [])
            if e.evidence_stage in ("resolution", "completion")
        ]
        items.append(
            {
                "id": c.id,
                "complaint_code": c.complaint_code,
                "title": c.title or (c.original_description[:80] if c.original_description else c.complaint_code),
                "department_name": c.department.name if c.department else "Awaiting Assignment",
                "locality": c.village_name or c.mandal_name or c.location_text or (c.region.name if c.region else "—"),
                "status": c.status,
                "resolution_description": latest_res.explanation if latest_res else c.last_public_note,
                "work_completed": getattr(latest_res, "work_completed", None) if latest_res else None,
                "officer_remarks": getattr(latest_res, "remarks", None) if latest_res else None,
                "resolution_date": (
                    latest_res.resolution_date.isoformat()
                    if (latest_res and getattr(latest_res, "resolution_date", None))
                    else (latest_res.created_at.isoformat() if (latest_res and latest_res.created_at) else None)
                ),
                "officer_name": (
                    latest_res.submitted_by_officer.full_name
                    if (latest_res and latest_res.submitted_by_officer)
                    else "Department Officer"
                ),
                "evidence_files": res_evidence,
            }
        )
    return items


@router.get("/{complaint_id}")
def get_complaint_detail(
    complaint_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    complaint = db.query(Complaint).filter(Complaint.id == complaint_id).first()
    if not complaint:
        raise HTTPException(status_code=404, detail="Complaint not found.")
    _check_complaint_access(complaint, current_user, db)
    return serialize_complaint_detail(db, complaint, viewer_role=current_user.role)


@router.put("/{complaint_id}")
def edit_complaint(
    complaint_id: int,
    payload: ComplaintUpdateRequest,
    request: Request,
    citizen: User = Depends(require_citizen),
    db: Session = Depends(get_db),
):
    complaint = db.query(Complaint).filter(Complaint.id == complaint_id).first()
    if not complaint:
        raise HTTPException(status_code=404, detail="Complaint not found.")
    if complaint.citizen_id != citizen.id:
        raise HTTPException(status_code=403, detail="You can only edit your own complaints.")
    if complaint.status not in EDITABLE_COMPLAINT_STATUSES:
        raise HTTPException(
            status_code=400,
            detail=(
                f"This complaint cannot be edited because its status is '{complaint.status}'. "
                "Please add an additional clarification or update instead."
            ),
        )

    old_desc = complaint.original_description
    complaint.title = payload.title.strip() if payload.title else complaint.title
    complaint.original_description = payload.description.strip()
    if payload.declared_language:
        complaint.declared_language = payload.declared_language
    if payload.village_name is not None:
        complaint.village_name = payload.village_name.strip() or None
    if payload.location_text is not None:
        complaint.location_text = payload.location_text.strip() or complaint.village_name
    elif payload.village_name:
        complaint.location_text = payload.village_name.strip()
    if payload.state_name is not None:
        complaint.state_name = payload.state_name.strip() or None
    if payload.district_name is not None:
        complaint.district_name = payload.district_name.strip() or None
    if payload.mandal_name is not None:
        complaint.mandal_name = payload.mandal_name.strip() or None
    if payload.latitude is not None and payload.longitude is not None:
        complaint.latitude = payload.latitude
        complaint.longitude = payload.longitude
        complaint.has_verified_coordinates = True
    if payload.contact_phone is not None:
        complaint.contact_phone = payload.contact_phone.strip() or None

    # Re-run multilingual classification, department routing & clustering when edited
    cats = _load_categories_for_ai(db)
    res = ai_engine.analyze_complaint(
        title=complaint.title,
        description=complaint.original_description,
        location_text=complaint.location_text,
        categories=cats,
        existing_complaints=[],
        region_id=complaint.region_id,
        affected_people_estimate=complaint.affected_people_estimate,
        issue_duration_days=complaint.issue_duration_days,
    )
    complaint.submitted_language = res["detected_language"]
    complaint.translated_description = res.get("translated_description")
    complaint.translation_provider = res.get("translation_provider")
    complaint.translation_status = res.get("translation_status")
    if complaint.ai_analysis:
        complaint.ai_analysis.detected_language = res["detected_language"]
        complaint.ai_analysis.language_name = res["language_name"]
        complaint.ai_analysis.normalized_text = res["normalized_text"]
        complaint.ai_analysis.summary = res["summary"]
        complaint.ai_analysis.category_confidence = res["category_confidence"]
        complaint.ai_analysis.classification_explanation = res["classification_explanation"]
        complaint.ai_analysis.routing_decision = res["routing_decision"]
        complaint.ai_analysis.uncertainty_reason = res["uncertainty_reason"]

    pred_cat = res.get("predicted_category")
    dept_id = pred_cat["department_id"] if pred_cat else None
    dept_name = pred_cat["department_name"] if pred_cat else None
    cat_id = pred_cat["id"] if pred_cat else None

    if res["routing_decision"] == "auto_assigned" and dept_id:
        old_dept_id = complaint.department_id
        complaint.category_id = cat_id
        complaint.department_id = dept_id
        if complaint.ai_analysis:
            complaint.ai_analysis.predicted_category_id = cat_id
            complaint.ai_analysis.predicted_category_name = pred_cat["name"]
            complaint.ai_analysis.recommended_department_id = dept_id
            complaint.ai_analysis.recommended_department_name = dept_name
        if old_dept_id != dept_id:
            officer = _pick_regional_officer(db, dept_id, complaint.region_id)
            complaint.assigned_officer_id = officer.id if officer else None
        complaint.status = "Assigned"
    else:
        complaint.department_id = None
        complaint.assigned_officer_id = None
        complaint.status = "Awaiting Admin Review"

    # Record modification history preserving original Complaint ID
    _record_status(
        db,
        complaint,
        complaint.status,
        citizen,
        f"Complaint edited by citizen (ID {complaint.complaint_code} preserved). Updated department: {dept_name or 'Pending Verification'}.",
        True,
    )

    if old_desc.strip() != complaint.original_description.strip() and complaint.region:
        _attach_cross_language_cluster(
            db=db,
            complaint=complaint,
            region=complaint.region,
            cat_id=cat_id,
            dept_id=dept_id,
            dept_name=dept_name,
            topic=res.get("canonical_topic"),
        )

    log_audit(
        db,
        action="complaint.edit",
        entity_type="complaint",
        entity_id=complaint.complaint_code,
        actor=citizen,
        details={"department": dept_name, "status": complaint.status},
        ip_address=request.client.host if request.client else None,
    )
    db.commit()
    db.refresh(complaint)
    return serialize_complaint_detail(db, complaint, viewer_role="citizen")


@router.post("/{complaint_id}/evidence", status_code=status.HTTP_201_CREATED)
async def upload_evidence(
    complaint_id: int,
    request: Request,
    file: UploadFile = File(...),
    evidence_stage: str = Form(default="submission"),
    description: Optional[str] = Form(default=None),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    complaint = db.query(Complaint).filter(Complaint.id == complaint_id).first()
    if not complaint:
        raise HTTPException(status_code=404, detail="Complaint not found.")
    _check_complaint_access(complaint, current_user, db)

    valid_stages = {"submission", "investigation", "completion", "resolution", "reopen"}
    stage = evidence_stage if evidence_stage in valid_stages else "submission"
    meta = await save_evidence_file(file)

    ev = ComplaintEvidence(
        complaint_id=complaint.id,
        uploaded_by_id=current_user.id,
        evidence_stage=stage,
        original_filename=meta["original_filename"],
        stored_filename=meta["stored_filename"],
        content_type=meta["content_type"],
        file_size_bytes=meta["file_size_bytes"],
        description=description.strip() if description else None,
    )
    db.add(ev)
    log_audit(
        db,
        action="complaint.upload_evidence",
        entity_type="complaint",
        entity_id=complaint.complaint_code,
        actor=current_user,
        details={"filename": meta["original_filename"], "stage": stage, "size": meta["file_size_bytes"]},
        ip_address=request.client.host if request.client else None,
    )
    db.commit()
    db.refresh(ev)
    return {
        "id": ev.id,
        "original_filename": ev.original_filename,
        "evidence_stage": ev.evidence_stage,
        "file_size_bytes": ev.file_size_bytes,
        "download_url": f"/api/complaints/{complaint.id}/evidence/{ev.id}",
    }


@router.get("/{complaint_id}/evidence/{evidence_id}")
def download_evidence(
    complaint_id: int,
    evidence_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    complaint = db.query(Complaint).filter(Complaint.id == complaint_id).first()
    if not complaint:
        raise HTTPException(status_code=404, detail="Complaint not found.")
    _check_complaint_access(complaint, current_user, db)

    ev = (
        db.query(ComplaintEvidence)
        .filter(ComplaintEvidence.id == evidence_id, ComplaintEvidence.complaint_id == complaint.id)
        .first()
    )
    if not ev:
        raise HTTPException(status_code=404, detail="Evidence file not found.")

    path = settings.UPLOAD_DIR / ev.stored_filename
    if not path.exists():
        raise HTTPException(status_code=404, detail="Stored file is missing on server.")
    return FileResponse(path, media_type=ev.content_type or "application/octet-stream", filename=ev.original_filename)


@router.post("/{complaint_id}/status")
def change_status(
    complaint_id: int,
    payload: StatusUpdateRequest,
    request: Request,
    current_user: User = Depends(require_officer_or_admin),
    db: Session = Depends(get_db),
):
    complaint = db.query(Complaint).filter(Complaint.id == complaint_id).first()
    if not complaint:
        raise HTTPException(status_code=404, detail="Complaint not found.")
    _check_complaint_access(complaint, current_user, db)
    try:
        updated = update_complaint_status(
            db=db,
            complaint=complaint,
            actor=current_user,
            new_status=payload.status,
            note=payload.note,
            is_public=payload.is_public,
            priority=payload.priority,
            ip_address=request.client.host if request.client else None,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return serialize_complaint_detail(db, updated, viewer_role=current_user.role)


@router.post("/{complaint_id}/notes", status_code=status.HTTP_201_CREATED)
def add_note(
    complaint_id: int,
    payload: NoteCreateRequest,
    request: Request,
    current_user: User = Depends(require_officer_or_admin),
    db: Session = Depends(get_db),
):
    complaint = db.query(Complaint).filter(Complaint.id == complaint_id).first()
    if not complaint:
        raise HTTPException(status_code=404, detail="Complaint not found.")
    _check_complaint_access(complaint, current_user, db)

    note = ComplaintResponse(
        complaint_id=complaint.id,
        author_id=current_user.id,
        author_role=current_user.role,
        response_type=payload.response_type if payload.response_type in {"internal_note", "public_update", "info_request"} else "internal_note",
        message=payload.message.strip(),
        is_internal=payload.is_internal,
    )
    db.add(note)
    if not payload.is_internal:
        create_notification(
            db,
            user_id=complaint.citizen_id,
            notification_type="status_changed",
            title=f"New Officer Update: {complaint.complaint_code}",
            message=payload.message.strip()[:200],
            complaint_id=complaint.id,
            link_url=f"/citizen/complaints/{complaint.id}",
        )
    log_audit(
        db,
        action="complaint.add_note",
        entity_type="complaint",
        entity_id=complaint.complaint_code,
        actor=current_user,
        details={"is_internal": payload.is_internal, "response_type": note.response_type},
        ip_address=request.client.host if request.client else None,
    )
    db.commit()
    return {"message": "Note saved.", "id": note.id}


@router.post("/{complaint_id}/additional-info")
def submit_additional_info(
    complaint_id: int,
    payload: CitizenAdditionalInfoRequest,
    request: Request,
    citizen: User = Depends(require_citizen),
    db: Session = Depends(get_db),
):
    complaint = db.query(Complaint).filter(Complaint.id == complaint_id).first()
    if not complaint:
        raise HTTPException(status_code=404, detail="Complaint not found.")
    _check_complaint_access(complaint, citizen, db)

    db.add(
        ComplaintResponse(
            complaint_id=complaint.id,
            author_id=citizen.id,
            author_role="citizen",
            response_type="citizen_info",
            message=payload.message.strip(),
            is_internal=False,
        )
    )
    if complaint.status == "Awaiting Additional Information":
        complaint.needs_info_prompt = None
        _record_status(db, complaint, "In Progress", citizen, "Citizen provided the requested additional information.", True)

    if complaint.assigned_officer_id:
        create_notification(
            db,
            user_id=complaint.assigned_officer_id,
            notification_type="citizen_info",
            title=f"Additional Info Received: {complaint.complaint_code}",
            message=payload.message.strip()[:180],
            complaint_id=complaint.id,
            link_url=f"/officer/complaints/{complaint.id}",
        )
    db.commit()
    return serialize_complaint_detail(db, complaint, viewer_role="citizen")


@router.post("/{complaint_id}/resolution")
def submit_complaint_resolution(
    complaint_id: int,
    payload: ResolutionSubmitRequest,
    request: Request,
    current_user: User = Depends(require_officer_or_admin),
    db: Session = Depends(get_db),
):
    complaint = db.query(Complaint).filter(Complaint.id == complaint_id).first()
    if not complaint:
        raise HTTPException(status_code=404, detail="Complaint not found.")
    _check_complaint_access(complaint, current_user, db)

    if complaint.status in ("Citizen-Verified Resolved", "Rejected"):
        raise HTTPException(status_code=400, detail=f"Cannot submit resolution when complaint status is '{complaint.status}'.")
    if complaint.status == "Awaiting Citizen Verification":
        raise HTTPException(status_code=400, detail="This complaint is already marked resolved and awaiting citizen verification.")

    try:
        res = submit_resolution(
            db=db,
            complaint=complaint,
            officer=current_user,
            explanation=payload.explanation,
            action_taken=payload.action_taken,
            work_completed=payload.work_completed,
            resolution_date=payload.resolution_date,
            remarks=payload.remarks,
            preventive_steps=payload.preventive_steps,
            ip_address=request.client.host if request.client else None,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    data = serialize_complaint_detail(db, res["complaint"], viewer_role=current_user.role)
    data["latest_quality_check"] = res["quality_check"]
    return data


@router.post("/{complaint_id}/verify")
def verify_complaint_resolution(
    complaint_id: int,
    payload: CitizenVerificationRequest,
    request: Request,
    citizen: User = Depends(require_citizen),
    db: Session = Depends(get_db),
):
    complaint = db.query(Complaint).filter(Complaint.id == complaint_id).first()
    if not complaint:
        raise HTTPException(status_code=404, detail="Complaint not found.")
    _check_complaint_access(complaint, citizen, db)

    if not payload.is_resolved and not (payload.reopen_reason or payload.feedback_comment):
        raise HTTPException(status_code=400, detail="Please explain why the issue is still unresolved before reopening.")

    try:
        updated = citizen_verify_resolution(
            db=db,
            complaint=complaint,
            citizen=citizen,
            is_resolved=payload.is_resolved,
            satisfaction_rating=payload.satisfaction_rating,
            feedback_comment=payload.feedback_comment,
            reopen_reason=payload.reopen_reason,
            ip_address=request.client.host if request.client else None,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc))
    data = serialize_complaint_detail(db, updated, viewer_role="citizen")
    if payload.is_resolved:
        data["verification_message"] = "Thank you for verifying the resolution. Your complaint has been successfully closed."
    else:
        data["verification_message"] = "Your complaint has been reopened and sent back to the concerned department for further action."
    return data


@router.post("/{complaint_id}/recommend-escalation")
def recommend_escalation(
    complaint_id: int,
    payload: EscalationRecommendRequest,
    request: Request,
    current_user: User = Depends(require_officer_or_admin),
    db: Session = Depends(get_db),
):
    complaint = db.query(Complaint).filter(Complaint.id == complaint_id).first()
    if not complaint:
        raise HTTPException(status_code=404, detail="Complaint not found.")
    _check_complaint_access(complaint, current_user, db)

    req_type = "transfer" if payload.request_type == "transfer" else "escalation"
    dept_hint = ""
    if payload.recommended_department_id:
        d = db.query(Department).filter(Department.id == payload.recommended_department_id).first()
        if d:
            dept_hint = f" (Suggested Dept: {d.name})"

    msg = f"Officer requested {req_type}{dept_hint}: {payload.reason.strip()}"
    db.add(
        ComplaintResponse(
            complaint_id=complaint.id,
            author_id=current_user.id,
            author_role=current_user.role,
            response_type="escalation_request",
            message=msg,
            is_internal=True,
        )
    )
    if req_type == "escalation":
        _record_status(db, complaint, "Escalated", current_user, f"Escalated by {current_user.full_name}: {payload.reason.strip()}", True)
    notify_admins(
        db,
        "escalation",
        f"{req_type.title()} Request: {complaint.complaint_code}",
        msg[:240],
        complaint_id=complaint.id,
        link_url="/admin/escalations",
    )
    log_audit(
        db,
        action=f"complaint.recommend_{req_type}",
        entity_type="complaint",
        entity_id=complaint.complaint_code,
        actor=current_user,
        details={"reason": payload.reason, "recommended_department_id": payload.recommended_department_id},
        ip_address=request.client.host if request.client else None,
    )
    db.commit()
    return {"message": f"{req_type.title()} recommendation submitted to admin."}


@router.post("/{complaint_id}/transfer")
def admin_transfer(
    complaint_id: int,
    payload: AdminTransferRequest,
    request: Request,
    current_user: User = Depends(require_officer_or_admin),
    db: Session = Depends(get_db),
):
    if current_user.role != "admin":
        raise HTTPException(status_code=403, detail="Only administrators can transfer or reassign complaints.")
    complaint = db.query(Complaint).filter(Complaint.id == complaint_id).first()
    if not complaint:
        raise HTTPException(status_code=404, detail="Complaint not found.")

    updated = admin_transfer_or_assign(
        db=db,
        complaint=complaint,
        admin=current_user,
        reason=payload.reason,
        department_id=payload.department_id,
        region_id=payload.region_id,
        officer_id=payload.officer_id,
        category_id=payload.category_id,
        priority=payload.priority,
        assignment_type=payload.assignment_type,
        ip_address=request.client.host if request.client else None,
    )
    return serialize_complaint_detail(db, updated, viewer_role="admin")
