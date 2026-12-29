import json
from typing import Any, Dict, List, Optional
from sqlalchemy.orm import Session
from backend.models import Complaint, DepartmentTransfer, DuplicateMatch, User, utcnow

# Mutually exclusive status buckets used by Admin Department Performance Overview
# and the /api/complaints?status_group=... filter so counts always match lists 1-to-1.
DEPT_STATUS_GROUPS: Dict[str, List[str]] = {
    "newly_submitted": ["Submitted", "Under AI Analysis", "Awaiting Admin Review", "New"],
    "assigned": ["Assigned", "Transferred"],
    "in_progress": ["In Progress", "Pending", "Awaiting Additional Information", "Escalated", "Delayed"],
    "awaiting_officer_approval": ["Awaiting Officer Approval"],
    "awaiting_citizen_confirmation": ["Awaiting Citizen Verification", "Resolution Submitted"],
    "citizen_verified": ["Citizen-Verified Resolved"],
    "reopened": ["Reopened"],
    "rejected": ["Rejected"],
}


def get_status_group(status: str) -> str:
    for group_key, statuses in DEPT_STATUS_GROUPS.items():
        if status in statuses:
            return group_key
    return "in_progress"


def citizen_status_label(status: str, is_overdue: bool = False) -> str:
    if is_overdue and status not in ("Citizen-Verified Resolved", "Awaiting Citizen Verification", "Rejected"):
        return "Delayed"
    mapping = {
        "Submitted": "New",
        "Under AI Analysis": "New",
        "Awaiting Admin Review": "Pending",
        "Assigned": "Assigned",
        "In Progress": "In Progress",
        "Pending": "Pending",
        "Awaiting Additional Information": "Pending",
        "Awaiting Officer Approval": "Waiting for Officer Approval",
        "Resolution Submitted": "Successfully Resolved",
        "Awaiting Citizen Verification": "Waiting for Citizen Approval",
        "Citizen-Verified Resolved": "Citizen Verification Completed",
        "Reopened": "Work Needs More Attention",
        "Escalated": "Sent for Further Attention",
        "Transferred": "Assigned to Department",
        "Delayed": "Delayed",
        "Rejected": "Rejected",
    }
    return mapping.get(status, status or "New")


def compute_pending_days(c: Complaint) -> int:
    if c.status == "Citizen-Verified Resolved" or c.status == "Rejected" or not c.created_at:
        return 0
    return max(0, (utcnow() - c.created_at).days)


def compute_overdue_days(c: Complaint) -> int:
    if c.status in ("Citizen-Verified Resolved", "Rejected", "Awaiting Citizen Verification"):
        return 0
    target = c.estimated_resolution_date or c.due_date
    if not target:
        return 0
    diff = (utcnow() - target).days
    return max(0, diff)


def serialize_user(user: User) -> Dict[str, Any]:
    data: Dict[str, Any] = {
        "id": user.id,
        "email": user.email,
        "mobile": user.mobile,
        "full_name": user.full_name,
        "role": user.role,
        "is_active": user.is_active,
        "preferred_language": user.preferred_language,
        "consent_accepted": user.consent_accepted,
        "is_demo": bool(getattr(user, "is_demo", False)),
        "must_change_password": bool(getattr(user, "must_change_password", False)),
        "is_email_verified": bool(getattr(user, "is_email_verified", False)),
        "created_at": user.created_at.isoformat() if user.created_at else None,
        "last_login_at": user.last_login_at.isoformat() if user.last_login_at else None,
    }
    if user.role == "citizen" and user.citizen_profile:
        cp = user.citizen_profile
        data["profile"] = {
            "region_id": cp.region_id,
            "region_name": cp.region.name if cp.region else None,
            "state_name": cp.state_name,
            "district_id": cp.district_id,
            "district_name": cp.district.name if cp.district else None,
            "mandal_id": cp.mandal_id,
            "mandal_name": cp.mandal.name if cp.mandal else None,
            "village_id": cp.village_id,
            "village_name": cp.village.name if cp.village else None,
            "address": cp.address,
            "ward_number": cp.ward_number,
            "pincode": cp.pincode,
        }
    elif user.role == "officer" and user.officer_profile:
        op = user.officer_profile
        data["profile"] = {
            "employee_code": op.employee_code,
            "designation": op.designation,
            "department_id": op.department_id,
            "department_name": op.department.name if op.department else None,
            "region_id": op.region_id,
            "region_name": op.region.name if op.region else None,
            "is_available": op.is_available,
            "max_active_complaints": op.max_active_complaints,
        }
    return data


def _is_ai_history_entry(h) -> bool:
    """True for internal AI analysis entries that must never be shown to citizens or officers."""
    ts = (h.to_status or "").strip().lower()
    note = (h.note or "").strip().lower()
    if ts == "under ai analysis":
        return True
    if any(k in note for k in ("samadhanx ai is analyzing", "ai flagged", "ai review", "ai classification")):
        return True
    return False


def build_status_timeline(c: Complaint) -> List[Dict[str, Any]]:
    """
    Build the EXACT 5-stage citizen & officer status timeline from REAL DB state
    and timestamps. Never exposes AI Analysis and never marks future stages completed.
    Stages:
      1. Complaint Submitted
      2. Assigned to Department
      3. Work in Progress
      4. Successfully Resolved
      5. Citizen Verification Completed
    """
    hist = [h for h in (c.status_history or []) if not _is_ai_history_entry(h)]

    def first_ts(statuses: set[str]) -> Optional[str]:
        for h in hist:
            if h.to_status in statuses and h.created_at:
                return h.created_at.isoformat()
        return None

    def latest_ts(statuses: set[str]) -> Optional[str]:
        found = None
        for h in hist:
            if h.to_status in statuses and h.created_at:
                found = h.created_at.isoformat()
        return found

    st = c.status or "Submitted"
    dept_done = bool(c.department_id)
    emp_assignments = [a for a in (c.assignments or []) if a.employee_id is not None]
    employee_assigned = bool(c.assigned_employee_id) or bool(emp_assignments)
    work_submitted = st == "Awaiting Officer Approval"
    resolved_done = st in ("Awaiting Citizen Verification", "Resolution Submitted", "Citizen-Verified Resolved")
    verified_done = st == "Citizen-Verified Resolved"
    is_reopened = st == "Reopened"
    work_started = st in ("In Progress", "Awaiting Additional Information", "Awaiting Officer Approval", "Escalated") or work_submitted or resolved_done or verified_done

    # Determine exact state ('completed' | 'current' | 'reopened' | 'pending') for each of the 5 stages.
    # Stage 2 ("Assigned to Department" / Officer assignment to field staff) is marked completed ONLY
    # after an officer actually assigns an employee (or work has progressed), using the real assignment timestamp.
    s1_state = "completed"
    assigned_done = employee_assigned or work_started or resolved_done or verified_done
    s2_state = "completed" if assigned_done else ("current" if dept_done else "pending")

    if not assigned_done:
        s3_state, s4_state, s5_state = "pending", "pending", "pending"
    elif is_reopened:
        s3_state, s4_state, s5_state = "reopened", "pending", "pending"
    elif verified_done:
        s3_state, s4_state, s5_state = "completed", "completed", "completed"
    elif resolved_done:
        s3_state, s4_state, s5_state = "completed", "completed", "current"
    elif work_submitted:
        s3_state, s4_state, s5_state = "completed", "current", "pending"
    elif work_started or employee_assigned:
        s3_state, s4_state, s5_state = "current", "pending", "pending"
    else:
        s3_state, s4_state, s5_state = "pending", "pending", "pending"

    emp_assign_ts = (
        min((a.created_at for a in emp_assignments if a.created_at), default=None).isoformat()
        if emp_assignments
        else None
    )
    assigned_ts = (
        emp_assign_ts
        or (first_ts({"In Progress", "Awaiting Officer Approval", "Awaiting Citizen Verification", "Resolution Submitted", "Citizen-Verified Resolved"}) if assigned_done else None)
    )
    in_prog_ts = (first_ts({"In Progress", "Reopened", "Awaiting Officer Approval"}) if (work_started or is_reopened) else None)
    # Use approved_at timestamp from latest approved resolution record if present
    approved_rec = next((r for r in (c.resolution_records or []) if getattr(r, "approval_status", None) == "approved" and getattr(r, "approved_at", None)), None)
    resolved_ts = (
        (approved_rec.approved_at.isoformat() if approved_rec and approved_rec.approved_at else None)
        or latest_ts({"Awaiting Citizen Verification", "Resolution Submitted"})
    ) if resolved_done else (latest_ts({"Awaiting Officer Approval"}) if work_submitted else None)
    verified_ts = (c.resolved_at.isoformat() if c.resolved_at else latest_ts({"Citizen-Verified Resolved"})) if verified_done else None

    return [
        {"key": "submitted", "label": "Complaint Submitted", "state": s1_state, "completed": True, "timestamp": c.created_at.isoformat() if c.created_at else None},
        {"key": "assigned", "label": "Assigned to Department", "state": s2_state, "completed": s2_state == "completed", "timestamp": assigned_ts},
        {"key": "in_progress", "label": "Work in Progress", "state": s3_state, "completed": s3_state == "completed", "timestamp": in_prog_ts},
        {"key": "resolved", "label": "Successfully Resolved", "state": s4_state, "completed": s4_state == "completed", "timestamp": resolved_ts},
        {"key": "citizen_verified", "label": "Citizen Verification Completed", "state": s5_state, "completed": s5_state == "completed", "timestamp": verified_ts},
    ]


def _serialize_resolution_record(r) -> Dict[str, Any]:
    return {
        "id": r.id,
        "explanation": r.explanation,
        "action_taken": r.action_taken,
        "work_completed": getattr(r, "work_completed", None),
        "remarks": getattr(r, "remarks", None),
        "preventive_steps": r.preventive_steps,
        "submission_type": getattr(r, "submission_type", None) or "officer_resolution",
        "approval_status": getattr(r, "approval_status", None) or "approved",
        "review_reason": getattr(r, "review_reason", None),
        "employee_id": r.employee_id,
        "submitted_by_employee_name": getattr(r, "submitted_by_employee_name", None) or (r.employee.full_name if r.employee else None),
        "approved_by_officer_id": getattr(r, "approved_by_officer_id", None),
        "approved_by_officer_name": r.approved_by_officer.full_name if getattr(r, "approved_by_officer", None) else None,
        "approved_at": r.approved_at.isoformat() if getattr(r, "approved_at", None) else None,
        "resolution_date": r.resolution_date.isoformat() if getattr(r, "resolution_date", None) else (r.created_at.isoformat() if r.created_at else None),
        "officer_name": r.submitted_by_officer.full_name if r.submitted_by_officer else "Department Officer",
        "citizen_verified": r.citizen_verified,
        "created_at": r.created_at.isoformat() if r.created_at else None,
    }


def serialize_complaint_summary(c: Complaint, include_citizen: bool = False, include_ai: bool = True) -> Dict[str, Any]:
    ai = c.ai_analysis
    data: Dict[str, Any] = {
        "id": c.id,
        "complaint_code": c.complaint_code,
        "title": c.title,
        "summary": ai.summary if (ai and ai.summary) else (c.original_description[:140] + ("..." if len(c.original_description) > 140 else "")),
        "original_description_preview": (c.original_description[:160] + ("..." if len(c.original_description) > 160 else "")),
        "submitted_language": (c.submitted_language or (ai.detected_language if ai else "en")) if include_ai else None,
        "submitted_language_name": (ai.language_name if ai else "English") if include_ai else None,
        "detected_language": (ai.language_name if ai else None) if include_ai else None,
        "status": c.status,
        "display_status": citizen_status_label(c.status, c.is_overdue),
        "can_edit": c.status in ("Submitted", "Under AI Analysis", "Awaiting Admin Review", "Assigned", "Pending", "New", "Delayed"),
        "priority": c.priority,
        "priority_reason": (ai.priority_reason if (ai and include_citizen) else None),
        "region_id": c.region_id,
        "region_name": c.region.name if c.region else None,
        "state_name": c.state_name or (c.region.state if c.region else None),
        "district_name": c.district_name or (c.region.district if c.region else None),
        "mandal_name": c.mandal_name,
        "village_name": c.village_name,
        "location_text": c.location_text,
        "category_id": c.category_id,
        "category_name": c.category.name if c.category else "Under Review",
        "department_id": c.department_id,
        "department_name": c.department.name if c.department else "Awaiting Assignment",
        "assigned_officer_id": c.assigned_officer_id,
        "assigned_officer_name": c.assigned_officer.full_name if c.assigned_officer else None,
        "assigned_employee_id": c.assigned_employee_id,
        "assigned_employee_name": c.assigned_employee.full_name if c.assigned_employee else None,
        "assigned_employee_code": c.assigned_employee.employee_code if c.assigned_employee else None,
        "cluster_id": c.cluster_id,
        "cluster_count": c.cluster.complaint_count if c.cluster else 0,
        "reopen_count": c.reopen_count,
        "is_overdue": c.is_overdue,
        "is_delayed": c.is_overdue,
        "is_demo": bool(getattr(c, "is_demo", False)),
        "pending_days": compute_pending_days(c),
        "overdue_days": compute_overdue_days(c),
        "delay_reason": c.delay_reason,
        "due_date": c.due_date.isoformat() if c.due_date else None,
        "estimated_resolution_date": (c.estimated_resolution_date or c.due_date).isoformat() if (c.estimated_resolution_date or c.due_date) else None,
        "has_verified_coordinates": c.has_verified_coordinates,
        "ai_confidence": ai.category_confidence if (ai and include_ai) else None,
        "ai_processing_mode": ai.processing_mode if (ai and include_ai) else None,
        "ai_is_fallback": (ai.is_fallback if ai else False) if include_ai else None,
        "routing_decision": ai.routing_decision if (ai and include_ai) else None,
        "resolution_quality_status": ai.resolution_quality_status if (ai and include_ai) else None,
        "created_at": c.created_at.isoformat() if c.created_at else None,
        "updated_at": c.updated_at.isoformat() if c.updated_at else None,
    }
    data["has_pending_approval"] = any(
        getattr(r, "approval_status", None) == "pending" for r in (c.resolution_records or [])
    ) or c.status == "Awaiting Officer Approval"
    if include_citizen and c.citizen:
        data["citizen_id"] = c.citizen_id
        data["citizen_name"] = c.citizen.full_name
        data["citizen_email"] = c.citizen.email
    return data


def serialize_complaint_detail(db: Session, c: Complaint, viewer_role: str) -> Dict[str, Any]:
    ai = c.ai_analysis
    include_internal = viewer_role in ("officer", "employee", "admin")
    include_citizen = viewer_role in ("officer", "employee", "admin")
    include_ai_details = viewer_role == "admin"

    data = serialize_complaint_summary(c, include_citizen=include_citizen, include_ai=include_ai_details)
    data.update(
        {
            "original_description": c.original_description,
            "translated_description": c.translated_description if include_internal else None,
            "translation_provider": c.translation_provider if include_internal else None,
            "translation_status": c.translation_status if include_internal else None,
            "contact_phone": c.contact_phone if (include_citizen or viewer_role == "citizen") else None,
            "contact_email": c.contact_email if (include_citizen or viewer_role == "citizen") else None,
            "declared_language": c.declared_language,
            "location_text": c.location_text,
            "landmark": c.landmark,
            "latitude": c.latitude if c.has_verified_coordinates else None,
            "longitude": c.longitude if c.has_verified_coordinates else None,
            "affected_people_estimate": c.affected_people_estimate,
            "issue_duration_days": c.issue_duration_days,
            "needs_info_prompt": c.needs_info_prompt,
            "last_public_note": c.last_public_note,
            "resolved_at": c.resolved_at.isoformat() if c.resolved_at else None,
        }
    )

    if include_citizen and c.citizen:
        data["citizen_mobile"] = c.citizen.mobile

    if ai and include_ai_details:
        alts = []
        if ai.alternative_categories_json:
            try:
                alts = json.loads(ai.alternative_categories_json)
            except Exception:
                alts = []
        data["ai_analysis"] = {
            "detected_language": ai.detected_language,
            "language_name": ai.language_name,
            "language_confidence": ai.language_confidence,
            "normalized_text": ai.normalized_text if include_internal else None,
            "summary": ai.summary,
            "extracted_service": ai.extracted_service,
            "extracted_location_hint": ai.extracted_location_hint,
            "predicted_category_id": ai.predicted_category_id,
            "predicted_category_name": ai.predicted_category_name,
            "category_confidence": ai.category_confidence,
            "classification_explanation": ai.classification_explanation,
            "alternative_categories": alts,
            "recommended_department_id": ai.recommended_department_id,
            "recommended_department_name": ai.recommended_department_name,
            "suggested_priority": ai.suggested_priority,
            "priority_reason": ai.priority_reason,
            "routing_decision": ai.routing_decision,
            "uncertainty_reason": ai.uncertainty_reason,
            "processing_mode": ai.processing_mode,
            "model_name": ai.model_name,
            "is_fallback": ai.is_fallback,
            "fallback_reason": ai.fallback_reason,
            "resolution_quality_status": ai.resolution_quality_status,
            "resolution_relevance_score": ai.resolution_relevance_score,
            "resolution_quality_notes": ai.resolution_quality_notes if include_internal else None,
            "analyzed_at": ai.analyzed_at.isoformat() if ai.analyzed_at else None,
        }
    else:
        data["ai_analysis"] = None

    data["status_history"] = [
        {
            "id": h.id,
            "from_status": h.from_status,
            "to_status": h.to_status,
            "changed_by_role": h.changed_by_role,
            "changed_by_name": h.changed_by.full_name if h.changed_by else "SAMADHANX System",
            "note": h.note,
            "is_public": h.is_public,
            "created_at": h.created_at.isoformat() if h.created_at else None,
        }
        for h in c.status_history
        if (h.is_public or include_internal) and (include_ai_details or not _is_ai_history_entry(h))
    ]

    data["responses"] = [
        {
            "id": r.id,
            "author_role": r.author_role,
            "author_name": r.author.full_name if r.author else "System",
            "response_type": r.response_type,
            "message": r.message,
            "is_internal": r.is_internal,
            "ai_quality_flag": r.ai_quality_flag if include_ai_details else False,
            "ai_quality_score": r.ai_quality_score if include_ai_details else None,
            "ai_quality_explanation": r.ai_quality_explanation if include_ai_details else None,
            "created_at": r.created_at.isoformat() if r.created_at else None,
        }
        for r in c.responses
        if (not r.is_internal) or include_internal
    ]

    data["evidence_files"] = [
        {
            "id": e.id,
            "evidence_stage": e.evidence_stage,
            "original_filename": e.original_filename,
            "content_type": e.content_type,
            "file_size_bytes": e.file_size_bytes,
            "description": e.description,
            "uploaded_by_role": e.uploaded_by.role if e.uploaded_by else None,
            "download_url": f"/api/complaints/{c.id}/evidence/{e.id}",
            "created_at": e.created_at.isoformat() if e.created_at else None,
        }
        for e in c.evidence_files
    ]

    data["assignments"] = [
        {
            "id": a.id,
            "department_name": a.department.name if a.department else None,
            "region_name": a.region.name if a.region else None,
            "officer_name": a.officer.full_name if a.officer else None,
            "employee_id": a.employee_id,
            "employee_name": a.employee.full_name if a.employee else None,
            "employee_status": a.employee_status,
            "work_notes": a.work_notes,
            "assignment_type": a.assignment_type,
            "reason": a.reason,
            "is_current": a.is_current,
            "created_at": a.created_at.isoformat() if a.created_at else None,
        }
        for a in c.assignments
    ]

    data["verifications"] = [
        {
            "id": v.id,
            "is_resolved": v.is_resolved,
            "satisfaction_rating": v.satisfaction_rating,
            "feedback_comment": v.feedback_comment,
            "reopen_reason": v.reopen_reason,
            "created_at": v.created_at.isoformat() if v.created_at else None,
        }
        for v in c.verifications
    ]

    data["resolution_records"] = [_serialize_resolution_record(r) for r in (c.resolution_records or [])]
    data["pending_approval_record"] = next(
        (_serialize_resolution_record(r) for r in (c.resolution_records or []) if getattr(r, "approval_status", None) == "pending"),
        None,
    )
    data["latest_resolution"] = (
        _serialize_resolution_record(
            next((r for r in (c.resolution_records or []) if getattr(r, "approval_status", None) == "approved"), c.resolution_records[0])
        )
        if c.resolution_records else None
    )
    data["status_timeline"] = build_status_timeline(c)

    transfers = (
        db.query(DepartmentTransfer)
        .filter(DepartmentTransfer.complaint_id == c.id)
        .order_by(DepartmentTransfer.created_at.desc())
        .all()
    )
    data["department_transfers"] = [
        {
            "id": t.id,
            "complaint_id": t.complaint_id,
            "original_department_id": t.original_department_id,
            "original_department_name": t.original_department.name if t.original_department else "Unassigned",
            "recommended_department_id": t.recommended_department_id,
            "recommended_department_name": t.recommended_department.name if t.recommended_department else None,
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
        for t in transfers
    ]

    if include_internal:
        dups = (
            db.query(DuplicateMatch)
            .filter(
                (DuplicateMatch.source_complaint_id == c.id) | (DuplicateMatch.matched_complaint_id == c.id)
            )
            .order_by(DuplicateMatch.similarity_score.desc())
            .all()
        )
        dup_list = []
        for dm in dups:
            other = dm.matched_complaint if dm.source_complaint_id == c.id else dm.source_complaint
            if not other:
                continue
            dup_list.append(
                {
                    "id": dm.id,
                    "complaint_id": other.id,
                    "complaint_code": other.complaint_code,
                    "status": other.status,
                    "region_name": other.region.name if other.region else None,
                    "category_name": other.category.name if other.category else None,
                    "similarity_score": dm.similarity_score,
                    "same_region": dm.same_region,
                    "same_category": dm.same_category,
                    "match_method": dm.match_method,
                    "review_status": dm.review_status,
                }
            )
        data["duplicate_matches"] = dup_list
    else:
        data["duplicate_matches"] = []

    if c.cluster:
        data["cluster"] = {
            "id": c.cluster.id,
            "cluster_code": c.cluster.cluster_code,
            "title": c.cluster.title,
            "complaint_count": c.cluster.complaint_count,
            "status": c.cluster.status,
        }
    else:
        data["cluster"] = None

    return data
