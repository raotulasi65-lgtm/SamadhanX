"""
Regional Officer Operational Workspace Router
----------------------------------------------
Strictly scoped to the officer's authorized geographical jurisdiction and department.
Supports: overview KPIs, multi-filtered local complaints, complaint groups,
department team management, employee assignment workflow, delayed monitoring,
escalation, and CSV export.
"""
import csv
import io
from datetime import datetime
from typing import Optional
from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from fastapi.responses import StreamingResponse
from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from backend.auth import require_officer_or_admin, require_staff
from backend.database import get_db
from backend.models import (
    AIReviewQueue,
    Complaint,
    ComplaintAssignment,
    ComplaintCluster,
    ComplaintResponse,
    Department,
    DepartmentEmployee,
    DepartmentTransfer,
    OfficerProfile,
    User,
    utcnow,
)
from backend.routers.complaints_router import get_allowed_department_ids
from backend.routers.serializers import (
    compute_overdue_days,
    compute_pending_days,
    serialize_complaint_detail,
    serialize_complaint_summary,
)
from backend.schemas import (
    AssignEmployeeRequest,
    EmployeeCreateRequest,
    EmployeeProgressUpdateRequest,
    EmployeeUpdateRequest,
    EmployeeWorkSubmitRequest,
    OfficerApprovalDecisionRequest,
    OfficerComplaintDetailsUpdateRequest,
    ReassignDepartmentRequest,
    TransferRecommendRequest,
)
from backend.services.audit_service import log_audit
from backend.services.complaint_service import (
    _pick_regional_officer,
    _record_status,
    officer_approve_completed_work,
    officer_request_further_work,
    refresh_overdue_flags,
    submit_employee_completed_work,
)
from backend.services.notification_service import create_localized_notification, create_notification, notify_admins

router = APIRouter(prefix="/api/officer", tags=["Regional Officer"])


def _scope_complaint_query(db: Session, user: User):
    q = db.query(Complaint)
    if user.role == "admin":
        return q
    if user.role == "employee":
        emp = db.query(DepartmentEmployee).filter(DepartmentEmployee.user_id == user.id).first()
        if not emp or not emp.department_id:
            return q.filter(Complaint.id == -1)
        allowed_depts = get_allowed_department_ids(db, emp.department_id)
        return q.filter(Complaint.department_id.in_(allowed_depts))
    op = user.officer_profile
    if not op or not op.department_id:
        return q.filter(Complaint.id == -1)
    allowed_depts = get_allowed_department_ids(db, op.department_id)
    if not allowed_depts:
        return q.filter(Complaint.id == -1)
    return q.filter(Complaint.department_id.in_(allowed_depts))


def _check_access(complaint: Complaint, user: User, db: Optional[Session] = None):
    if user.role == "admin":
        return
    if user.role == "employee":
        emp = db.query(DepartmentEmployee).filter(DepartmentEmployee.user_id == user.id).first() if db else None
        if not emp or not emp.department_id:
            raise HTTPException(status_code=403, detail="Employee profile not configured.")
        allowed_depts = get_allowed_department_ids(db, emp.department_id) if db else [emp.department_id]
        if not complaint.department_id or complaint.department_id not in allowed_depts:
            raise HTTPException(status_code=403, detail="Access denied. Complaint belongs to another department.")
        return
    op = user.officer_profile
    if not op or not op.department_id:
        raise HTTPException(status_code=403, detail="Officer profile not configured.")
    allowed_depts = get_allowed_department_ids(db, op.department_id) if db else [op.department_id]
    if not complaint.department_id or complaint.department_id not in allowed_depts:
        raise HTTPException(status_code=403, detail="Access denied. Complaint belongs to another department.")


def _parse_date(date_str: Optional[str]) -> Optional[datetime]:
    if not date_str or not date_str.strip():
        return None
    try:
        return datetime.fromisoformat(date_str.strip().replace("Z", ""))
    except Exception:
        return None


@router.get("/departments")
def officer_list_departments(
    current_user: User = Depends(require_officer_or_admin),
    db: Session = Depends(get_db),
):
    """Return all active departments from the DB (ensuring all 5 core departments appear first)."""
    core_order = {"WATER": 1, "ELECTRICITY": 2, "SANITATION": 3, "ROADS": 4, "HEALTH": 5}
    rows = db.query(Department).filter(Department.is_active == True).all()
    rows.sort(key=lambda d: (core_order.get(d.code, 99), d.name.lower()))
    return [
        {
            "id": d.id,
            "code": d.code,
            "name": d.name,
            "is_core": d.code in core_order,
        }
        for d in rows
    ]


@router.get("/overview")
def officer_overview(current_user: User = Depends(require_staff), db: Session = Depends(get_db)):
    refresh_overdue_flags(db)
    complaints = _scope_complaint_query(db, current_user).all()
    total = len(complaints)
    new_cnt = sum(1 for c in complaints if c.status in ("Submitted", "Under AI Analysis", "Assigned"))
    assigned_cnt = sum(1 for c in complaints if c.status == "Assigned")
    in_prog_cnt = sum(1 for c in complaints if c.status in ("In Progress", "Transferred"))
    awaiting_approval_cnt = sum(1 for c in complaints if c.status == "Awaiting Officer Approval")
    pending_cnt = sum(1 for c in complaints if c.status in ("Pending", "Awaiting Admin Review", "Awaiting Additional Information"))
    delayed_cnt = sum(1 for c in complaints if c.is_overdue and c.status not in ("Citizen-Verified Resolved", "Rejected"))
    resolved_cnt = sum(1 for c in complaints if c.status == "Citizen-Verified Resolved")
    awaiting_citizen_cnt = sum(1 for c in complaints if c.status in ("Awaiting Citizen Verification", "Resolution Submitted"))
    reopened_cnt = sum(1 for c in complaints if c.status == "Reopened")

    durations = [
        (c.resolved_at - c.created_at).total_seconds() / 3600.0
        for c in complaints
        if c.status == "Citizen-Verified Resolved" and c.resolved_at and c.created_at
    ]
    avg_hours = round(sum(durations) / len(durations), 1) if durations else None

    return {
        "total_received": total,
        "new_complaints": new_cnt,
        "assigned_complaints": assigned_cnt,
        "in_progress": in_prog_cnt,
        "awaiting_officer_approval": awaiting_approval_cnt,
        "pending_complaints": pending_cnt,
        "delayed_complaints": delayed_cnt,
        "resolved_complaints": resolved_cnt,
        "high_priority_issues": sum(1 for c in complaints if c.priority in ("High", "Urgent") and c.status not in ("Citizen-Verified Resolved", "Rejected")),
        "awaiting_verification": awaiting_citizen_cnt,
        "citizen_verified": resolved_cnt,
        "reopened_complaints": reopened_cnt,
        "avg_resolution_hours": avg_hours,
        "avg_resolution_days": round(avg_hours / 24.0, 1) if avg_hours is not None else None,
        "scope": {
            "region_name": current_user.officer_profile.region.name if current_user.officer_profile and current_user.officer_profile.region else "All Regions",
            "department_name": current_user.officer_profile.department.name if current_user.officer_profile and current_user.officer_profile.department else "All Departments",
        },
    }


@router.get("/work-awaiting-approval")
def officer_work_awaiting_approval(current_user: User = Depends(require_staff), db: Session = Depends(get_db)):
    """Return complaints whose employees submitted completed work and are waiting for officer approval."""
    rows = (
        _scope_complaint_query(db, current_user)
        .filter(Complaint.status == "Awaiting Officer Approval")
        .order_by(Complaint.updated_at.desc())
        .all()
    )
    items = []
    for c in rows:
        pending_rec = next(
            (r for r in (c.resolution_records or []) if getattr(r, "approval_status", None) == "pending"),
            (c.resolution_records[0] if c.resolution_records else None),
        )
        files = [
            {
                "id": e.id,
                "original_filename": e.original_filename,
                "content_type": e.content_type,
                "evidence_stage": e.evidence_stage,
                "download_url": f"/api/complaints/{c.id}/evidence/{e.id}",
            }
            for e in (c.evidence_files or [])
            if e.evidence_stage in ("completion", "resolution")
        ]
        items.append({
            "id": c.id,
            "complaint_code": c.complaint_code,
            "title": c.title or (c.original_description[:80] if c.original_description else c.complaint_code),
            "original_description": c.original_description,
            "locality": c.village_name or c.mandal_name or c.location_text or "—",
            "priority": c.priority,
            "status": c.status,
            "assigned_employee_name": c.assigned_employee.full_name if c.assigned_employee else (getattr(pending_rec, "submitted_by_employee_name", None) or "Field Staff"),
            "resolution_record_id": pending_rec.id if pending_rec else None,
            "completion_description": pending_rec.explanation if pending_rec else "",
            "remarks": getattr(pending_rec, "remarks", None) if pending_rec else None,
            "submitted_at": pending_rec.created_at.isoformat() if (pending_rec and pending_rec.created_at) else None,
            "attachments": files,
        })
    return items


@router.post("/complaints/{complaint_id}/submit-work")
def employee_submit_work_endpoint(
    complaint_id: int,
    payload: EmployeeWorkSubmitRequest,
    request: Request,
    current_user: User = Depends(require_staff),
    db: Session = Depends(get_db),
):
    """Employee submits completed work -> Waiting for Officer Approval."""
    complaint = db.query(Complaint).filter(Complaint.id == complaint_id).first()
    if not complaint:
        raise HTTPException(status_code=404, detail="Complaint not found.")
    _check_access(complaint, current_user, db)
    try:
        rec = submit_employee_completed_work(
            db=db,
            complaint=complaint,
            actor=current_user,
            completion_description=payload.completion_description,
            remarks=payload.remarks,
            employee_id=payload.employee_id,
            ip_address=request.client.host if request.client else None,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    db.refresh(complaint)
    data = serialize_complaint_detail(db, complaint, viewer_role=current_user.role)
    data["submitted_record_id"] = rec.id
    data["message"] = "Completed work submitted and is now Waiting for Officer Approval."
    return data


@router.post("/complaints/{complaint_id}/approve-work")
def officer_approve_work_endpoint(
    complaint_id: int,
    payload: OfficerApprovalDecisionRequest,
    request: Request,
    current_user: User = Depends(require_officer_or_admin),
    db: Session = Depends(get_db),
):
    """Officer approves submitted completed work -> Waiting for Your Confirmation (citizen)."""
    complaint = db.query(Complaint).filter(Complaint.id == complaint_id).first()
    if not complaint:
        raise HTTPException(status_code=404, detail="Complaint not found.")
    _check_access(complaint, current_user, db)
    try:
        updated = officer_approve_completed_work(
            db=db,
            complaint=complaint,
            officer=current_user,
            resolution_record_id=payload.resolution_record_id,
            notes=payload.reason,
            ip_address=request.client.host if request.client else None,
        )
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    data = serialize_complaint_detail(db, updated, viewer_role=current_user.role)
    data["message"] = "Completed work approved. Complaint is now Waiting for Your Confirmation from the citizen."
    return data


@router.post("/complaints/{complaint_id}/request-further-work")
def officer_request_further_work_endpoint(
    complaint_id: int,
    payload: OfficerApprovalDecisionRequest,
    request: Request,
    current_user: User = Depends(require_officer_or_admin),
    db: Session = Depends(get_db),
):
    """Officer sends submitted work back to assigned employee -> Work in Progress."""
    complaint = db.query(Complaint).filter(Complaint.id == complaint_id).first()
    if not complaint:
        raise HTTPException(status_code=404, detail="Complaint not found.")
    _check_access(complaint, current_user, db)
    try:
        updated = officer_request_further_work(
            db=db,
            complaint=complaint,
            officer=current_user,
            reason=payload.reason or "",
            resolution_record_id=payload.resolution_record_id,
            ip_address=request.client.host if request.client else None,
        )
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    data = serialize_complaint_detail(db, updated, viewer_role=current_user.role)
    data["message"] = "Complaint sent back to employee for further work."
    return data


@router.get("/high-priority")
def officer_high_priority_issues(current_user: User = Depends(require_officer_or_admin), db: Session = Depends(get_db)):
    refresh_overdue_flags(db)
    # 1. Clustered issues strictly scoped to officer's department family
    cq = db.query(ComplaintCluster).filter(ComplaintCluster.status.notin_(["Resolved", "Dismissed"]))
    if current_user.role == "officer" and current_user.officer_profile:
        allowed_depts = get_allowed_department_ids(db, current_user.officer_profile.department_id)
        if not allowed_depts:
            return {"groups": [], "complaints": []}
        cq = cq.filter(ComplaintCluster.department_id.in_(allowed_depts))
    clusters = cq.order_by(ComplaintCluster.complaint_count.desc(), ComplaintCluster.updated_at.desc()).all()
    group_items = []
    for cl in clusters:
        comps = cl.complaints or []
        emp_ids = {c.assigned_employee_id for c in comps if c.assigned_employee_id}
        group_items.append({
            "id": cl.id,
            "cluster_code": cl.cluster_code,
            "title": cl.title,
            "locality": cl.locality_name or (cl.region.name if cl.region else "—"),
            "department_name": cl.department.name if cl.department else "—",
            "affected_citizens": max(cl.complaint_count or 0, len(comps)),
            "assigned_employees_count": len(emp_ids),
            "priority": cl.priority or "High",
            "status": cl.status,
            "complaints": [serialize_complaint_summary(c, include_citizen=True) for c in comps],
        })

    # 2. Individual High / Urgent / Delayed complaints
    high_comps = _scope_complaint_query(db, current_user).filter(
        or_(Complaint.priority.in_(["High", "Urgent"]), Complaint.is_overdue == True),
        Complaint.status.notin_(["Citizen-Verified Resolved", "Rejected"]),
    ).order_by(Complaint.is_overdue.desc(), Complaint.created_at.asc()).limit(50).all()

    return {
        "groups": group_items,
        "complaints": [serialize_complaint_summary(c, include_citizen=True) for c in high_comps],
    }


@router.get("/citizen-verification")
def officer_citizen_verification(current_user: User = Depends(require_staff), db: Session = Depends(get_db)):
    comps = _scope_complaint_query(db, current_user).all()
    awaiting_approval = [c for c in comps if c.status == "Awaiting Officer Approval"]
    awaiting = [c for c in comps if c.status in ("Awaiting Citizen Verification", "Resolution Submitted")]
    verified = [c for c in comps if c.status == "Citizen-Verified Resolved"]
    reopened = [c for c in comps if c.status == "Reopened" or ((c.reopen_count or 0) > 0 and c.status != "Citizen-Verified Resolved")]
    inc_ai = current_user.role == "admin"
    return {
        "counts": {
            "awaiting_approval": len(awaiting_approval),
            "awaiting": len(awaiting),
            "verified": len(verified),
            "reopened": len(reopened),
        },
        "awaiting_approval": [serialize_complaint_summary(c, include_citizen=True, include_ai=inc_ai) for c in awaiting_approval],
        "awaiting": [serialize_complaint_summary(c, include_citizen=True, include_ai=inc_ai) for c in awaiting],
        "verified": [serialize_complaint_summary(c, include_citizen=True, include_ai=inc_ai) for c in verified],
        "reopened": [serialize_complaint_summary(c, include_citizen=True, include_ai=inc_ai) for c in reopened],
    }


@router.get("/complaints")
def officer_list_complaints(
    district: Optional[str] = Query(default=None),
    mandal: Optional[str] = Query(default=None),
    village: Optional[str] = Query(default=None),
    department_id: Optional[int] = Query(default=None),
    category_id: Optional[int] = Query(default=None),
    priority: Optional[str] = Query(default=None),
    status_filter: Optional[str] = Query(default=None, alias="status"),
    date_from: Optional[str] = Query(default=None),
    date_to: Optional[str] = Query(default=None),
    overdue_only: bool = Query(default=False),
    unassigned_employee: bool = Query(default=False),
    search: Optional[str] = Query(default=None),
    limit: int = Query(default=200, ge=1, le=500),
    current_user: User = Depends(require_officer_or_admin),
    db: Session = Depends(get_db),
):
    refresh_overdue_flags(db)
    q = _scope_complaint_query(db, current_user)

    if district and district.strip():
        q = q.filter(Complaint.district_name.ilike(f"%{district.strip()}%"))
    if mandal and mandal.strip():
        q = q.filter(Complaint.mandal_name.ilike(f"%{mandal.strip()}%"))
    if village and village.strip():
        q = q.filter(or_(Complaint.village_name.ilike(f"%{village.strip()}%"), Complaint.location_text.ilike(f"%{village.strip()}%")))
    if department_id:
        # Enforce strict department scoping for officers even if filter query param passed
        if current_user.role == "officer" and current_user.officer_profile:
            allowed_depts = get_allowed_department_ids(db, current_user.officer_profile.department_id)
            if department_id not in allowed_depts:
                return {"total": 0, "items": []}
        q = q.filter(Complaint.department_id == department_id)
    if category_id:
        q = q.filter(Complaint.category_id == category_id)
    if priority:
        q = q.filter(Complaint.priority == priority)
    if status_filter:
        if status_filter == "Delayed":
            q = q.filter(Complaint.is_overdue == True, Complaint.status.notin_(["Citizen-Verified Resolved", "Rejected"]))
        else:
            q = q.filter(Complaint.status == status_filter)
    if overdue_only:
        q = q.filter(Complaint.is_overdue == True, Complaint.status.notin_(["Citizen-Verified Resolved", "Rejected"]))
    if unassigned_employee:
        q = q.filter(Complaint.assigned_employee_id == None, Complaint.status.notin_(["Citizen-Verified Resolved", "Rejected"]))

    df = _parse_date(date_from)
    if df:
        q = q.filter(Complaint.created_at >= df)
    dt = _parse_date(date_to)
    if dt:
        q = q.filter(Complaint.created_at <= dt.replace(hour=23, minute=59, second=59))

    if search and search.strip():
        term = f"%{search.strip()}%"
        q = q.filter(
            or_(
                Complaint.complaint_code.ilike(term),
                Complaint.title.ilike(term),
                Complaint.original_description.ilike(term),
                Complaint.location_text.ilike(term),
                Complaint.village_name.ilike(term),
            )
        )

    rows = q.order_by(Complaint.is_overdue.desc(), Complaint.created_at.desc()).limit(limit).all()
    inc_ai = current_user.role == "admin"
    return {
        "total": len(rows),
        "items": [serialize_complaint_summary(c, include_citizen=True, include_ai=inc_ai) for c in rows],
    }


@router.get("/clusters")
def officer_clusters(current_user: User = Depends(require_officer_or_admin), db: Session = Depends(get_db)):
    q = db.query(ComplaintCluster)
    if current_user.role == "officer" and current_user.officer_profile:
        allowed_depts = get_allowed_department_ids(db, current_user.officer_profile.department_id)
        if not allowed_depts:
            return []
        q = q.filter(ComplaintCluster.department_id.in_(allowed_depts))
    clusters = q.order_by(ComplaintCluster.complaint_count.desc(), ComplaintCluster.updated_at.desc()).all()
    out = []
    for cl in clusters:
        comps = cl.complaints or []
        out.append(
            {
                "id": cl.id,
                "cluster_code": cl.cluster_code,
                "title": cl.title,
                "locality": cl.locality_name or (cl.region.name if cl.region else "—"),
                "department_name": cl.department.name if cl.department else (cl.category.department.name if cl.category and cl.category.department else "General"),
                "category_name": cl.category.name if cl.category else "General",
                "priority": cl.priority or "Medium",
                "status": cl.status,
                "related_count": max(cl.complaint_count or 0, len(comps)),
                "avg_similarity": cl.avg_similarity,
                "summary": cl.summary,
                "complaints": [serialize_complaint_summary(c, include_citizen=True) for c in comps],
                "updated_at": cl.updated_at.isoformat() if cl.updated_at else None,
            }
        )
    return out


@router.get("/team")
def list_department_team(current_user: User = Depends(require_officer_or_admin), db: Session = Depends(get_db)):
    q = db.query(DepartmentEmployee)
    if current_user.role == "officer" and current_user.officer_profile:
        op = current_user.officer_profile
        q = q.filter(DepartmentEmployee.department_id == op.department_id)
    employees = q.order_by(DepartmentEmployee.full_name.asc()).all()
    out = []
    for e in employees:
        assigned = db.query(func.count(Complaint.id)).filter(Complaint.assigned_employee_id == e.id).scalar() or 0
        completed = db.query(func.count(Complaint.id)).filter(
            Complaint.assigned_employee_id == e.id,
            Complaint.status.in_(["Citizen-Verified Resolved", "Awaiting Citizen Verification"]),
        ).scalar() or 0
        active = max(0, assigned - completed)
        out.append(
            {
                "id": e.id,
                "employee_code": e.employee_code,
                "full_name": e.full_name,
                "email": e.email,
                "mobile": e.mobile,
                "designation": e.designation,
                "department_id": e.department_id,
                "department_name": e.department.name if e.department else "—",
                "region_name": e.region.name if e.region else "—",
                "is_active": e.is_active,
                "is_available": getattr(e, "is_available", True),
                "assigned_workload": assigned,
                "active_tasks": active,
                "completed_tasks": completed,
            }
        )
    return out


@router.post("/team", status_code=status.HTTP_201_CREATED)
def add_department_employee(
    payload: EmployeeCreateRequest,
    request: Request,
    current_user: User = Depends(require_officer_or_admin),
    db: Session = Depends(get_db),
):
    code = payload.employee_code.strip().upper()
    if db.query(DepartmentEmployee).filter(DepartmentEmployee.employee_code == code).first():
        raise HTTPException(status_code=400, detail="Employee ID/code already exists.")
    dept_id = payload.department_id
    reg_id = payload.region_id
    if current_user.role == "officer" and current_user.officer_profile:
        dept_id = current_user.officer_profile.department_id
        reg_id = current_user.officer_profile.region_id

    emp = DepartmentEmployee(
        employee_code=code,
        full_name=payload.full_name.strip(),
        designation=payload.designation.strip(),
        email=payload.email.strip() if payload.email else None,
        mobile=payload.mobile.strip() if payload.mobile else None,
        department_id=dept_id,
        region_id=reg_id,
        district_id=payload.district_id,
        officer_user_id=current_user.id if current_user.role == "officer" else None,
        is_active=True,
    )
    db.add(emp)
    db.flush()
    log_audit(
        db,
        action="officer.add_employee",
        entity_type="department_employee",
        entity_id=emp.employee_code,
        actor=current_user,
        details={"full_name": emp.full_name, "department_id": dept_id},
        ip_address=request.client.host if request.client else None,
    )
    db.commit()
    return {"id": emp.id, "employee_code": emp.employee_code, "full_name": emp.full_name, "designation": emp.designation}


@router.put("/team/{emp_id}")
def update_department_employee(
    emp_id: int,
    payload: EmployeeUpdateRequest,
    current_user: User = Depends(require_officer_or_admin),
    db: Session = Depends(get_db),
):
    emp = db.query(DepartmentEmployee).filter(DepartmentEmployee.id == emp_id).first()
    if not emp:
        raise HTTPException(status_code=404, detail="Employee not found.")
    if current_user.role == "officer" and current_user.officer_profile:
        if emp.department_id != current_user.officer_profile.department_id:
            raise HTTPException(status_code=403, detail="Cannot manage employees from another department.")
    for k, v in payload.model_dump(exclude_none=True).items():
        setattr(emp, k, v)
    db.commit()
    return {"id": emp.id, "employee_code": emp.employee_code, "is_active": emp.is_active}


@router.post("/complaints/{complaint_id}/assign-employee")
def assign_complaint_to_employee(
    complaint_id: int,
    payload: AssignEmployeeRequest,
    request: Request,
    current_user: User = Depends(require_officer_or_admin),
    db: Session = Depends(get_db),
):
    complaint = db.query(Complaint).filter(Complaint.id == complaint_id).first()
    if not complaint:
        raise HTTPException(status_code=404, detail="Complaint not found.")
    _check_access(complaint, current_user, db)

    emp = db.query(DepartmentEmployee).filter(DepartmentEmployee.id == payload.employee_id, DepartmentEmployee.is_active == True).first()
    if not emp:
        raise HTTPException(status_code=404, detail="Department employee not found or inactive.")

    complaint.assigned_employee_id = emp.id
    if payload.priority and payload.priority in {"Low", "Medium", "High", "Urgent"}:
        complaint.priority = payload.priority
    if payload.estimated_resolution_date:
        parsed = _parse_date(payload.estimated_resolution_date)
        if parsed:
            complaint.estimated_resolution_date = parsed
            complaint.due_date = parsed

    db.add(
        ComplaintAssignment(
            complaint_id=complaint.id,
            department_id=complaint.department_id,
            region_id=complaint.region_id,
            officer_id=complaint.assigned_officer_id or current_user.id,
            employee_id=emp.id,
            assigned_by_id=current_user.id,
            assignment_type="officer_to_employee",
            employee_status="Assigned",
            work_notes=payload.instructions.strip() if payload.instructions else None,
            reason=f"Assigned to {emp.full_name} ({emp.employee_code}) by {current_user.full_name}.",
            is_current=True,
        )
    )
    if complaint.status in ("Submitted", "Under AI Analysis", "Assigned", "Pending", "Reopened"):
        _record_status(
            db,
            complaint,
            "In Progress",
            current_user,
            f"Assigned to field team member {emp.full_name} ({emp.designation}).",
            True,
        )

    # Notify officer (audit/record) & citizen
    create_notification(
        db,
        user_id=current_user.id,
        notification_type="employee_assigned",
        title=f"Assigned to {emp.full_name}: {complaint.complaint_code}",
        message=f"Task assigned to {emp.employee_code}. {payload.instructions or ''}".strip(),
        complaint_id=complaint.id,
        link_url=f"/officer/complaints/{complaint.id}",
    )
    if complaint.citizen:
        create_localized_notification(
            db,
            user=complaint.citizen,
            notification_type="status_changed",
            fallback_title=f"Work Started: {complaint.complaint_code}",
            fallback_message=f"Your complaint has been assigned to a department team member ({emp.designation}).",
            complaint_id=complaint.id,
            link_url=f"/citizen/complaints/{complaint.id}",
            code=complaint.complaint_code,
            status="In Progress",
            note=f"Field officer {emp.full_name} assigned.",
        )

    log_audit(
        db,
        action="officer.assign_employee",
        entity_type="complaint",
        entity_id=complaint.complaint_code,
        actor=current_user,
        details={"employee_id": emp.id, "employee_code": emp.employee_code, "employee_name": emp.full_name},
        ip_address=request.client.host if request.client else None,
    )
    db.commit()
    db.refresh(complaint)
    return serialize_complaint_detail(db, complaint, viewer_role=current_user.role)


@router.post("/complaints/{complaint_id}/employee-update")
def record_employee_update(
    complaint_id: int,
    payload: EmployeeProgressUpdateRequest,
    request: Request,
    current_user: User = Depends(require_officer_or_admin),
    db: Session = Depends(get_db),
):
    complaint = db.query(Complaint).filter(Complaint.id == complaint_id).first()
    if not complaint:
        raise HTTPException(status_code=404, detail="Complaint not found.")
    _check_access(complaint, current_user, db)

    latest_assign = (
        db.query(ComplaintAssignment)
        .filter(ComplaintAssignment.complaint_id == complaint.id, ComplaintAssignment.employee_id != None)
        .order_by(ComplaintAssignment.created_at.desc())
        .first()
    )
    emp_name = complaint.assigned_employee.full_name if complaint.assigned_employee else "Field Employee"
    if latest_assign:
        latest_assign.employee_status = payload.employee_status
        latest_assign.work_notes = payload.work_notes.strip()

    db.add(
        ComplaintResponse(
            complaint_id=complaint.id,
            author_id=current_user.id,
            author_role=current_user.role,
            response_type="public_update",
            message=f"[{emp_name} — {payload.employee_status}] {payload.work_notes.strip()}",
            is_internal=False,
        )
    )
    if payload.mark_complaint_in_progress and complaint.status in ("Assigned", "Pending", "Reopened"):
        _record_status(db, complaint, "In Progress", current_user, f"Field update from {emp_name}: {payload.work_notes.strip()[:160]}", True)

    log_audit(
        db,
        action="officer.employee_update",
        entity_type="complaint",
        entity_id=complaint.complaint_code,
        actor=current_user,
        details={"employee_status": payload.employee_status, "work_notes": payload.work_notes[:200]},
        ip_address=request.client.host if request.client else None,
    )
    db.commit()
    db.refresh(complaint)
    return serialize_complaint_detail(db, complaint, viewer_role=current_user.role)


@router.put("/complaints/{complaint_id}/details")
def update_officer_complaint_details(
    complaint_id: int,
    payload: OfficerComplaintDetailsUpdateRequest,
    request: Request,
    current_user: User = Depends(require_officer_or_admin),
    db: Session = Depends(get_db),
):
    complaint = db.query(Complaint).filter(Complaint.id == complaint_id).first()
    if not complaint:
        raise HTTPException(status_code=404, detail="Complaint not found.")
    _check_access(complaint, current_user, db)

    if payload.estimated_resolution_date:
        parsed = _parse_date(payload.estimated_resolution_date)
        if parsed:
            complaint.estimated_resolution_date = parsed
            complaint.due_date = parsed
    if payload.delay_reason is not None:
        complaint.delay_reason = payload.delay_reason.strip() or None
    if payload.priority and payload.priority in {"Low", "Medium", "High", "Urgent"}:
        complaint.priority = payload.priority
    if payload.official_remark and payload.official_remark.strip():
        db.add(
            ComplaintResponse(
                complaint_id=complaint.id,
                author_id=current_user.id,
                author_role=current_user.role,
                response_type="public_update" if payload.is_public else "internal_note",
                message=payload.official_remark.strip(),
                is_internal=not payload.is_public,
            )
        )
        if payload.is_public:
            complaint.last_public_note = payload.official_remark.strip()[:250]

    log_audit(
        db,
        action="officer.update_details",
        entity_type="complaint",
        entity_id=complaint.complaint_code,
        actor=current_user,
        details=payload.model_dump(exclude_none=True),
        ip_address=request.client.host if request.client else None,
    )
    db.commit()
    db.refresh(complaint)
    return serialize_complaint_detail(db, complaint, viewer_role=current_user.role)


@router.get("/delayed")
def officer_delayed_complaints(current_user: User = Depends(require_officer_or_admin), db: Session = Depends(get_db)):
    refresh_overdue_flags(db)
    q = _scope_complaint_query(db, current_user).filter(
        Complaint.is_overdue == True,
        Complaint.status.notin_(["Citizen-Verified Resolved", "Rejected"]),
    )
    rows = q.order_by(Complaint.due_date.asc()).all()
    return [
        {
            "id": c.id,
            "complaint_code": c.complaint_code,
            "department_name": c.department.name if c.department else "Unassigned",
            "locality": c.village_name or c.mandal_name or c.location_text or (c.region.name if c.region else "—"),
            "pending_days": compute_pending_days(c),
            "overdue_days": compute_overdue_days(c),
            "assigned_employee": c.assigned_employee.full_name if c.assigned_employee else "Unassigned",
            "status": c.status,
            "priority": c.priority,
            "delay_reason": c.delay_reason or "Pending field action / resolution deadline exceeded",
            "due_date": (c.estimated_resolution_date or c.due_date).isoformat() if (c.estimated_resolution_date or c.due_date) else None,
        }
        for c in rows
    ]


@router.post("/complaints/{complaint_id}/escalate")
def officer_escalate_complaint(
    complaint_id: int,
    request: Request,
    reason: str = Query(default="Overdue complaint escalated for senior intervention."),
    current_user: User = Depends(require_officer_or_admin),
    db: Session = Depends(get_db),
):
    complaint = db.query(Complaint).filter(Complaint.id == complaint_id).first()
    if not complaint:
        raise HTTPException(status_code=404, detail="Complaint not found.")
    _check_access(complaint, current_user, db)
    complaint.priority = "Urgent"
    complaint.delay_reason = reason
    _record_status(db, complaint, "Escalated", current_user, f"Escalated: {reason}", True)
    notify_admins(
        db,
        "escalation",
        f"Delayed Complaint Escalated: {complaint.complaint_code}",
        f"{current_user.full_name} escalated overdue complaint {complaint.complaint_code}: {reason[:160]}",
        complaint_id=complaint.id,
        link_url="/admin/escalations",
    )
    log_audit(
        db,
        action="officer.escalate_delayed",
        entity_type="complaint",
        entity_id=complaint.complaint_code,
        actor=current_user,
        details={"reason": reason},
        ip_address=request.client.host if request.client else None,
    )
    db.commit()
    return {"message": f"Complaint {complaint.complaint_code} escalated to State Admin."}


@router.post("/complaints/{complaint_id}/recommend-transfer")
def officer_recommend_transfer(
    complaint_id: int,
    payload: TransferRecommendRequest,
    request: Request,
    current_user: User = Depends(require_officer_or_admin),
    db: Session = Depends(get_db),
):
    """Submit a PENDING department transfer recommendation (does NOT silently change complaint department)."""
    complaint = db.query(Complaint).filter(Complaint.id == complaint_id).first()
    if not complaint:
        raise HTTPException(status_code=404, detail="Complaint not found.")
    _check_access(complaint, current_user, db)

    target_dept = db.query(Department).filter(Department.id == payload.recommended_department_id, Department.is_active == True).first()
    if not target_dept:
        raise HTTPException(status_code=404, detail="Recommended department not found.")
    if complaint.department_id == target_dept.id:
        raise HTTPException(status_code=400, detail="Please select a different department from the current department.")

    existing_pending = (
        db.query(DepartmentTransfer)
        .filter(
            DepartmentTransfer.complaint_id == complaint.id,
            DepartmentTransfer.transfer_status == "pending",
        )
        .first()
    )
    if existing_pending:
        raise HTTPException(status_code=400, detail="A pending transfer recommendation already exists for this complaint.")

    old_dept_name = complaint.department.name if complaint.department else "Unassigned"
    tr = DepartmentTransfer(
        complaint_id=complaint.id,
        original_department_id=complaint.department_id,
        recommended_department_id=target_dept.id,
        final_department_id=None,
        reason=payload.reason.strip(),
        transfer_status="pending",
        requested_by_id=current_user.id,
    )
    db.add(tr)
    db.flush()

    db.add(
        ComplaintResponse(
            complaint_id=complaint.id,
            author_id=current_user.id,
            author_role=current_user.role,
            response_type="transfer_recommendation",
            message=f"Transfer recommended from {old_dept_name} to {target_dept.name}. Reason: {payload.reason.strip()}",
            is_internal=True,
        )
    )
    # Record a status history entry without changing complaint.status or complaint.department_id
    from backend.models import ComplaintStatusHistory
    db.add(
        ComplaintStatusHistory(
            complaint_id=complaint.id,
            from_status=complaint.status,
            to_status=complaint.status,
            changed_by_id=current_user.id,
            changed_by_role=current_user.role,
            note=f"Transfer recommended from {old_dept_name} to {target_dept.name} (pending admin approval). Reason: {payload.reason.strip()}",
            is_public=False,
        )
    )

    # Notify active officers in receiving department
    recv_profiles = (
        db.query(OfficerProfile)
        .join(User, OfficerProfile.user_id == User.id)
        .filter(User.is_active == True, OfficerProfile.department_id == target_dept.id)
        .all()
    )
    for rp in recv_profiles:
        create_notification(
            db,
            user_id=rp.user_id,
            notification_type="transfer_recommended",
            title=f"Incoming Transfer Recommendation: {complaint.complaint_code}",
            message=f"{old_dept_name} recommended transferring {complaint.complaint_code} to {target_dept.name}. Reason: {payload.reason.strip()[:160]}",
            complaint_id=complaint.id,
            link_url="/officer/complaints",
        )

    notify_admins(
        db,
        "transfer_recommended",
        f"Pending Transfer Request: {complaint.complaint_code}",
        f"{current_user.full_name} ({old_dept_name}) recommended transfer to {target_dept.name}. Reason: {payload.reason.strip()[:160]}",
        complaint_id=complaint.id,
        link_url="/admin/reassignments",
    )

    log_audit(
        db,
        action="officer.recommend_transfer",
        entity_type="department_transfer",
        entity_id=tr.id,
        actor=current_user,
        details={
            "complaint_code": complaint.complaint_code,
            "from_department": old_dept_name,
            "recommended_department": target_dept.name,
            "reason": payload.reason.strip(),
        },
        ip_address=request.client.host if request.client else None,
    )
    db.commit()
    return {
        "message": f"Transfer recommendation to {target_dept.name} submitted and pending approval.",
        "transfer_id": tr.id,
        "transfer_status": "pending",
        "original_department": old_dept_name,
        "recommended_department": target_dept.name,
    }


@router.post("/complaints/{complaint_id}/reassign-department")
def reassign_wrong_department(
    complaint_id: int,
    payload: ReassignDepartmentRequest,
    request: Request,
    current_user: User = Depends(require_officer_or_admin),
    db: Session = Depends(get_db),
):
    complaint = db.query(Complaint).filter(Complaint.id == complaint_id).first()
    if not complaint:
        raise HTTPException(status_code=404, detail="Complaint not found.")
    _check_access(complaint, current_user, db)

    old_dept_name = complaint.department.name if complaint.department else "Unassigned"
    old_dept_id = complaint.department_id

    if payload.send_for_admin_verification or not payload.target_department_id:
        # Send to admin verification queue
        for a in complaint.assignments:
            if a.is_current:
                a.is_current = False
        complaint.department_id = None
        complaint.assigned_officer_id = None
        complaint.assigned_employee_id = None
        db.add(
            ComplaintAssignment(
                complaint_id=complaint.id,
                department_id=old_dept_id,
                region_id=complaint.region_id,
                officer_id=current_user.id,
                assigned_by_id=current_user.id,
                assignment_type="wrong_dept_admin_review",
                reason=f"From '{old_dept_name}' to 'Admin Verification Queue'. Reason: {payload.reason.strip()}",
                is_current=True,
            )
        )
        db.add(
            AIReviewQueue(
                complaint_id=complaint.id,
                review_reason="incorrect_department",
                details=f"Flagged by {current_user.full_name} ({old_dept_name}): {payload.reason.strip()}",
                status="open",
            )
        )
        db.add(
            DepartmentTransfer(
                complaint_id=complaint.id,
                original_department_id=old_dept_id,
                recommended_department_id=None,
                final_department_id=None,
                reason=payload.reason.strip(),
                transfer_status="pending",
                requested_by_id=current_user.id,
            )
        )
        _record_status(
            db,
            complaint,
            "Awaiting Admin Review",
            current_user,
            f"Marked as Incorrect Department by {old_dept_name}. Sent for verification. Reason: {payload.reason.strip()}",
            True,
        )
        notify_admins(
            db,
            "incorrect_department",
            f"Wrong Department Flag: {complaint.complaint_code}",
            f"{current_user.full_name} flagged {complaint.complaint_code} ({old_dept_name}) for verification: {payload.reason.strip()[:160]}",
            complaint_id=complaint.id,
            link_url="/admin/reassignments",
        )
        log_audit(
            db,
            action="officer.wrong_dept_verify",
            entity_type="complaint",
            entity_id=complaint.complaint_code,
            actor=current_user,
            details={"from_department": old_dept_name, "to_department": "Admin Verification Queue", "reason": payload.reason.strip()},
            ip_address=request.client.host if request.client else None,
        )
        db.commit()
        return {"message": f"Complaint {complaint.complaint_code} sent for administrative verification.", "new_department": "Pending Verification"}

    target_dept = db.query(Department).filter(Department.id == payload.target_department_id, Department.is_active == True).first()
    if not target_dept:
        raise HTTPException(status_code=404, detail="Selected target department not found.")

    for a in complaint.assignments:
        if a.is_current:
            a.is_current = False

    complaint.department_id = target_dept.id
    complaint.assigned_employee_id = None
    new_officer = _pick_regional_officer(db, target_dept.id, complaint.region_id)
    if not new_officer:
        # Fallback to any active officer in target department
        op_fallback = (
            db.query(OfficerProfile)
            .join(User, OfficerProfile.user_id == User.id)
            .filter(User.is_active == True, OfficerProfile.department_id == target_dept.id)
            .first()
        )
        new_officer = op_fallback.user if op_fallback else None
    complaint.assigned_officer_id = new_officer.id if new_officer else None

    db.add(
        ComplaintAssignment(
            complaint_id=complaint.id,
            department_id=target_dept.id,
            region_id=complaint.region_id,
            officer_id=new_officer.id if new_officer else None,
            assigned_by_id=current_user.id,
            assignment_type="wrong_department_reassign",
            reason=f"Reassigned from '{old_dept_name}' to '{target_dept.name}' by {current_user.full_name}. Reason: {payload.reason.strip()}",
            is_current=True,
        )
    )
    db.add(
        DepartmentTransfer(
            complaint_id=complaint.id,
            original_department_id=old_dept_id,
            recommended_department_id=target_dept.id,
            final_department_id=target_dept.id,
            reason=payload.reason.strip(),
            transfer_status="direct_reassigned",
            requested_by_id=current_user.id,
            approved_by_id=current_user.id,
            decided_at=utcnow(),
        )
    )
    _record_status(
        db,
        complaint,
        "Transferred",
        current_user,
        f"Reassigned from {old_dept_name} to {target_dept.name}. Reason: {payload.reason.strip()}",
        True,
    )
    _record_status(db, complaint, "Assigned", current_user, f"Forwarded to {target_dept.name} queue.", True)

    if new_officer:
        create_notification(
            db,
            user_id=new_officer.id,
            notification_type="department_reassigned",
            title=f"Reassigned Complaint: {complaint.complaint_code}",
            message=f"Transferred from {old_dept_name}. Reason: {payload.reason.strip()[:160]}",
            complaint_id=complaint.id,
            link_url=f"/officer/complaints/{complaint.id}",
        )
    if complaint.citizen:
        create_localized_notification(
            db,
            user=complaint.citizen,
            notification_type="status_changed",
            fallback_title=f"Department Updated: {complaint.complaint_code}",
            fallback_message=f"Your complaint has been forwarded to {target_dept.name}.",
            complaint_id=complaint.id,
            link_url=f"/citizen/complaints/{complaint.id}",
            code=complaint.complaint_code,
            status="Assigned",
            note=f"Forwarded to {target_dept.name}.",
        )
    notify_admins(
        db,
        "department_reassigned",
        f"Department Reassignment: {complaint.complaint_code}",
        f"{current_user.full_name} moved {complaint.complaint_code} from {old_dept_name} to {target_dept.name}.",
        complaint_id=complaint.id,
        link_url="/admin/reassignments",
    )
    log_audit(
        db,
        action="officer.reassign_department",
        entity_type="complaint",
        entity_id=complaint.complaint_code,
        actor=current_user,
        details={"from_department": old_dept_name, "to_department": target_dept.name, "reason": payload.reason.strip()},
        ip_address=request.client.host if request.client else None,
    )
    db.commit()
    return {
        "message": f"Complaint {complaint.complaint_code} reassigned to {target_dept.name}.",
        "original_department": old_dept_name,
        "new_department": target_dept.name,
    }


@router.get("/export-csv")
def officer_export_csv(current_user: User = Depends(require_officer_or_admin), db: Session = Depends(get_db)):
    rows = _scope_complaint_query(db, current_user).order_by(Complaint.created_at.desc()).all()
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["Complaint ID", "Department", "Locality", "Priority", "Status", "Assigned Employee", "Pending Days", "Overdue", "Submitted At"])
    for c in rows:
        w.writerow([
            c.complaint_code,
            c.department.name if c.department else "",
            c.village_name or c.location_text or "",
            c.priority,
            c.status,
            c.assigned_employee.full_name if c.assigned_employee else "",
            compute_pending_days(c),
            "Yes" if c.is_overdue else "No",
            c.created_at.isoformat() if c.created_at else "",
        ])
    buf.seek(0)
    return StreamingResponse(
        iter([buf.getvalue()]),
        media_type="text/csv",
        headers={"Content-Disposition": 'attachment; filename="officer_complaints_report.csv"'},
    )
