import json
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional
from sqlalchemy import func
from sqlalchemy.orm import Session

from backend.config import settings
from backend.models import (
    AIReviewQueue,
    CitizenVerification,
    Complaint,
    ComplaintAIAnalysis,
    ComplaintAssignment,
    ComplaintCategory,
    ComplaintCluster,
    ComplaintResponse,
    ComplaintStatusHistory,
    Department,
    DepartmentEmployee,
    DuplicateAttempt,
    DuplicateMatch,
    OfficerProfile,
    Region,
    ResolutionRecord,
    SystemSetting,
    User,
    utcnow,
)
from backend.services.ai_service import ai_engine
from backend.services.audit_service import log_audit
from backend.services.notification_service import (
    create_localized_notification,
    create_notification,
    notify_admins,
)
from backend.services.translation_service import extract_canonical_topic, normalize_mixed_text
import math

# Officer cannot mark Citizen-Verified Resolved directly. Only citizen verification sets that status.
ALLOWED_OFFICER_STATUSES = {
    "In Progress",
    "Pending",
    "Awaiting Additional Information",
    "Escalated",
    "Rejected",
}

ALLOWED_ADMIN_STATUSES = {
    "Awaiting Admin Review",
    "Assigned",
    "In Progress",
    "Pending",
    "Awaiting Additional Information",
    "Escalated",
    "Transferred",
    "Reopened",
    "Delayed",
    "Rejected",
}


def get_setting_float(db: Session, key: str, default: float) -> float:
    row = db.query(SystemSetting).filter(SystemSetting.key == key).first()
    if row:
        try:
            return float(row.value)
        except ValueError:
            return default
    return default


def get_setting_int(db: Session, key: str, default: int) -> int:
    row = db.query(SystemSetting).filter(SystemSetting.key == key).first()
    if row:
        try:
            return int(row.value)
        except ValueError:
            return default
    return default


def generate_complaint_code(db: Session) -> str:
    year = utcnow().year
    max_id = db.query(func.max(Complaint.id)).scalar() or 0
    candidate_num = max_id + 101
    code = f"SMX-{year}-{candidate_num:06d}"
    while db.query(Complaint).filter(Complaint.complaint_code == code).first():
        candidate_num += 1
        code = f"SMX-{year}-{candidate_num:06d}"
    return code


def generate_cluster_code(db: Session) -> str:
    year = utcnow().year
    max_id = db.query(func.max(ComplaintCluster.id)).scalar() or 0
    return f"CLU-{year}-{max_id + 1:04d}"


def refresh_overdue_flags(db: Session) -> int:
    now = utcnow()
    closed = {"Citizen-Verified Resolved", "Awaiting Citizen Verification", "Rejected"}
    candidates = db.query(Complaint).filter(~Complaint.status.in_(closed)).all()
    updated = 0
    newly_delayed = []
    priority_rank = {"Low": 1, "Medium": 2, "High": 3, "Urgent": 4}
    rank_to_priority = {1: "Low", 2: "Medium", 3: "High", 4: "Urgent"}

    for c in candidates:
        target_due = c.estimated_resolution_date or c.due_date
        if not target_due:
            continue

        # Deadline approaching alert (within 24 hours) for officer
        hours_left = (target_due - now).total_seconds() / 3600.0
        if 0 < hours_left <= 24 and c.deadline_alerted_at is None and c.assigned_officer_id:
            c.deadline_alerted_at = now
            create_notification(
                db,
                user_id=c.assigned_officer_id,
                notification_type="deadline_approaching",
                title=f"Deadline Approaching: {c.complaint_code}",
                message=f"Resolution deadline is within {max(1, int(hours_left))} hour(s). Please expedite or update status.",
                complaint_id=c.id,
                link_url=f"/officer/complaints/{c.id}",
            )
            updated += 1

        if target_due < now:
            overdue_days = max(1, (now - target_due).days)
            changed = False
            if not c.is_overdue:
                c.is_overdue = True
                changed = True

            # Automatic priority escalation for delayed complaints
            cur_rank = priority_rank.get(c.priority, 2)
            new_rank = cur_rank
            if overdue_days >= 7:
                new_rank = max(new_rank, 4)
            elif overdue_days >= 3:
                new_rank = max(new_rank, 3)
            if new_rank > cur_rank:
                c.priority = rank_to_priority[new_rank]
                changed = True

            # One-time delay notification to citizen & officer
            if c.delayed_notified_at is None:
                c.delayed_notified_at = now
                newly_delayed.append(c)
                if c.citizen:
                    create_localized_notification(
                        db,
                        user=c.citizen,
                        notification_type="complaint_delayed",
                        fallback_title=f"Delayed Complaint Alert: {c.complaint_code}",
                        fallback_message=(
                            f"Your complaint has exceeded its expected resolution date by {overdue_days} day(s) "
                            "and has been prioritized for immediate attention."
                        ),
                        complaint_id=c.id,
                        link_url=f"/citizen/complaints/{c.id}",
                        code=c.complaint_code,
                        days=overdue_days,
                    )
                if c.assigned_officer_id:
                    create_notification(
                        db,
                        user_id=c.assigned_officer_id,
                        notification_type="complaint_delayed",
                        title=f"Overdue Complaint: {c.complaint_code}",
                        message=f"Exceeded SLA by {overdue_days} day(s). Priority is now {c.priority}.",
                        complaint_id=c.id,
                        link_url=f"/officer/delayed",
                    )
                changed = True

            if changed:
                updated += 1

    if newly_delayed:
        delayed_total = db.query(func.count(Complaint.id)).filter(
            Complaint.is_overdue == True, ~Complaint.status.in_(closed)
        ).scalar() or 0
        if delayed_total >= settings.DELAYED_ALERT_THRESHOLD or len(newly_delayed) >= 2:
            notify_admins(
                db,
                "delayed_alert",
                f"Delayed Complaints Alert ({delayed_total} overdue)",
                f"{len(newly_delayed)} new complaint(s) crossed their resolution deadline. Statewide overdue count: {delayed_total}.",
                complaint_id=newly_delayed[0].id,
                link_url="/admin/escalations",
            )

    if updated:
        db.commit()
    return updated


def _pick_regional_officer(db: Session, department_id: Optional[int], region_id: int) -> Optional[User]:
    if not department_id:
        return None
    # First try exact region+department match; if none mapped for this region, leave officer unassigned so timeline shows Officer Assigned as Pending
    profiles = (
        db.query(OfficerProfile)
        .join(User, OfficerProfile.user_id == User.id)
        .filter(
            User.is_active == True,
            OfficerProfile.is_available == True,
            OfficerProfile.department_id == department_id,
            OfficerProfile.region_id == region_id,
        )
        .all()
    )
    if not profiles:
        return None

    best_user = None
    best_load = 10**9
    for p in profiles:
        load = (
            db.query(func.count(Complaint.id))
            .filter(
                Complaint.assigned_officer_id == p.user_id,
                Complaint.status.notin_(["Citizen-Verified Resolved"]),
            )
            .scalar()
            or 0
        )
        if load < p.max_active_complaints and load < best_load:
            best_load = load
            best_user = p.user
    return best_user


def _record_status(
    db: Session,
    complaint: Complaint,
    to_status: str,
    actor: Optional[User],
    note: str,
    is_public: bool = True,
):
    from_status = complaint.status
    complaint.status = to_status
    if is_public:
        complaint.last_public_note = (note or to_status)[:250]
    complaint.updated_at = utcnow()
    history = ComplaintStatusHistory(
        complaint_id=complaint.id,
        from_status=from_status,
        to_status=to_status,
        changed_by_id=actor.id if actor else None,
        changed_by_role=actor.role if actor else "system",
        note=note,
        is_public=is_public,
    )
    db.add(history)


def _haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def _same_locality_or_nearby(
    v1: Optional[str], loc1: Optional[str], lat1: Optional[float], lon1: Optional[float],
    v2: Optional[str], loc2: Optional[str], lat2: Optional[float], lon2: Optional[float],
    max_km: float = 2.0,
) -> bool:
    if lat1 is not None and lon1 is not None and lat2 is not None and lon2 is not None:
        return _haversine_km(lat1, lon1, lat2, lon2) <= max_km
    a = (v1 or loc1 or "").strip().lower()
    b = (v2 or loc2 or "").strip().lower()
    if a and b:
        return a == b or (len(a) >= 4 and a in b) or (len(b) >= 4 and b in a)
    return False


def find_citizen_duplicate(
    db: Session,
    citizen_id: int,
    description: str,
    title: Optional[str],
    village_name: Optional[str],
    location_text: Optional[str],
    latitude: Optional[float],
    longitude: Optional[float],
) -> Optional[tuple[Complaint, float]]:
    """
    Detect if the SAME citizen already submitted an active complaint for the same issue
    and same locality (never flags resolved/rejected or different-location incidents).
    """
    active = (
        db.query(Complaint)
        .filter(
            Complaint.citizen_id == citizen_id,
            Complaint.status.notin_(["Citizen-Verified Resolved", "Rejected"]),
        )
        .order_by(Complaint.created_at.desc())
        .limit(30)
        .all()
    )
    if not active:
        return None

    combined = f"{title or ''} {description}".strip()
    new_topic = extract_canonical_topic(combined)
    new_norm = normalize_mixed_text(combined).lower()
    new_raw = combined.lower()

    for c in active:
        loc_match = _same_locality_or_nearby(
            village_name, location_text, latitude, longitude,
            c.village_name, c.location_text, c.latitude, c.longitude,
            max_km=1.5,
        )
        if not loc_match:
            continue
        other_combined = f"{c.title or ''} {c.original_description}".strip()
        other_topic = extract_canonical_topic(other_combined)
        other_norm = normalize_mixed_text(other_combined).lower()
        # Exact text / high overlap
        if new_raw == other_combined.lower():
            return c, 1.0
        # Same canonical topic & same locality within active window
        if new_topic and other_topic and new_topic == other_topic:
            return c, 0.90
        # High TF-IDF char n-gram overlap on normalized text
        try:
            sims = ai_engine._tfidf_similarity(new_norm, [other_norm])
            sc = float(sims[0]) if len(sims) else 0.0
            if sc >= 0.72:
                return c, round(sc, 3)
        except Exception:
            pass
    return None


def _attach_cross_language_cluster(
    db: Session,
    complaint: Complaint,
    region: Region,
    cat_id: Optional[int],
    dept_id: Optional[int],
    dept_name: Optional[str],
    topic: Optional[str],
) -> Optional[ComplaintCluster]:
    """
    Cross-language community complaint clustering:
    Groups reports from multiple citizens describing the same issue (English, Telugu,
    Tanglish, Hindi, etc.) in the same locality / nearby coordinates under one cluster.
    Never deletes or merges individual citizen complaint records.
    """
    if not (topic or dept_id):
        return None
    recent = (
        db.query(Complaint)
        .filter(
            Complaint.id != complaint.id,
            Complaint.status.notin_(["Citizen-Verified Resolved", "Rejected"]),
        )
        .order_by(Complaint.created_at.desc())
        .limit(150)
        .all()
    )
    loc_label = complaint.village_name or complaint.mandal_name or complaint.location_text or complaint.district_name or region.name
    matched_other = None
    for other in recent:
        # Check locality / geo proximity OR same region if explicit village matches
        near = _same_locality_or_nearby(
            complaint.village_name, complaint.location_text, complaint.latitude, complaint.longitude,
            other.village_name, other.location_text, other.latitude, other.longitude,
            max_km=2.0,
        )
        if not near:
            continue
        other_topic = extract_canonical_topic(f"{other.title or ''} {other.original_description}")
        same_topic = bool(topic and other_topic and topic == other_topic)
        same_dept = bool(dept_id and other.department_id and dept_id == other.department_id)
        if same_topic or (same_dept and cat_id and other.category_id == cat_id):
            matched_other = other
            break

    if not matched_other:
        return None

    cluster = None
    if matched_other.cluster_id:
        cluster = db.query(ComplaintCluster).filter(ComplaintCluster.id == matched_other.cluster_id).first()
    if not cluster:
        pretty_topic = (topic or (dept_name or "Civic Issue")).replace("_", " ").title()
        cluster = ComplaintCluster(
            cluster_code=generate_cluster_code(db),
            title=f"{pretty_topic} — {loc_label}",
            category_id=cat_id or matched_other.category_id,
            department_id=dept_id or matched_other.department_id,
            region_id=region.id,
            locality_name=loc_label,
            priority="High" if complaint.priority in ("High", "Urgent") else "Medium",
            status="Active",
            complaint_count=1,
            avg_similarity=0.88,
            summary=f"Grouped community issue in {loc_label}. Individual citizen records are preserved.",
        )
        db.add(cluster)
        db.flush()
        matched_other.cluster_id = cluster.id

    complaint.cluster_id = cluster.id
    # Recompute exact distinct citizen/complaint count dynamically
    linked = db.query(Complaint).filter(Complaint.cluster_id == cluster.id).all()
    count = len(linked) + (0 if any(x.id == complaint.id for x in linked) else 1)
    cluster.complaint_count = count
    if count >= 5:
        cluster.priority = "Urgent"
        complaint.priority = "Urgent"
    elif count >= 2 and cluster.priority in ("Low", "Medium"):
        cluster.priority = "High"
        if complaint.priority in ("Low", "Medium"):
            complaint.priority = "High"
    cluster.updated_at = utcnow()
    # Notify concerned officer about repeated community issue
    off_id = matched_other.assigned_officer_id or complaint.assigned_officer_id
    if off_id:
        create_notification(
            db,
            user_id=off_id,
            notification_type="similar_complaints",
            title=f"Community Issue Group ({count} reports): {cluster.title}",
            message=f"Complaint {complaint.complaint_code} linked to {cluster.cluster_code} in {loc_label}.",
            complaint_id=complaint.id,
            link_url="/officer/groups",
        )
        cluster.officer_notified_at = utcnow()
    return cluster


def _load_categories_for_ai(db: Session) -> List[Dict[str, Any]]:
    rows = db.query(ComplaintCategory).filter(ComplaintCategory.is_active == True).all()
    out = []
    for r in rows:
        out.append(
            {
                "id": r.id,
                "code": r.code,
                "name": r.name,
                "description": r.description,
                "semantic_examples": r.semantic_examples,
                "default_priority": r.default_priority,
                "department_id": r.department_id,
                "department_name": r.department.name if r.department else None,
                "sla_days": r.sla_days,
            }
        )
    return out


def _load_existing_for_duplicates(db: Session, exclude_id: int) -> List[Dict[str, Any]]:
    rows = (
        db.query(Complaint)
        .filter(Complaint.id != exclude_id)
        .order_by(Complaint.created_at.desc())
        .limit(200)
        .all()
    )
    out = []
    for r in rows:
        emb = None
        if r.embedding_json:
            try:
                emb = json.loads(r.embedding_json)
            except Exception:
                emb = None
        combined = f"{r.title}. {r.original_description}" if r.title else r.original_description
        out.append(
            {
                "id": r.id,
                "complaint_code": r.complaint_code,
                "region_id": r.region_id,
                "category_id": r.category_id,
                "text": combined,
                "embedding": emb,
            }
        )
    return out


def submit_and_analyze_complaint(
    db: Session,
    citizen: User,
    region: Region,
    description: str,
    title: Optional[str] = None,
    declared_language: Optional[str] = "auto",
    location_text: Optional[str] = None,
    landmark: Optional[str] = None,
    latitude: Optional[float] = None,
    longitude: Optional[float] = None,
    affected_people_estimate: Optional[int] = None,
    issue_duration_days: Optional[int] = None,
    ip_address: Optional[str] = None,
    state_name: Optional[str] = None,
    district_id: Optional[int] = None,
    district_name: Optional[str] = None,
    mandal_id: Optional[int] = None,
    mandal_name: Optional[str] = None,
    village_id: Optional[int] = None,
    village_name: Optional[str] = None,
    department_hint_id: Optional[int] = None,
    contact_phone: Optional[str] = None,
    contact_email: Optional[str] = None,
) -> Complaint:
    has_coords = (latitude is not None and longitude is not None)
    code = generate_complaint_code(db)
    default_sla = get_setting_int(db, "default_sla_days", settings.DEFAULT_SLA_DAYS)

    # Compose readable locality text if village/mandal provided
    locality_parts = [p for p in [village_name, mandal_name, district_name] if p and str(p).strip()]
    effective_location_text = (location_text or "").strip() or (", ".join(locality_parts) if locality_parts else None)
    default_due = utcnow() + timedelta(days=default_sla)

    complaint = Complaint(
        complaint_code=code,
        citizen_id=citizen.id,
        title=title.strip() if title else None,
        original_description=description.strip(),  # Preserved verbatim!
        declared_language=declared_language or "auto",
        submitted_language=declared_language if declared_language and declared_language != "auto" else None,
        region_id=region.id,
        state_name=(state_name or region.state or "").strip() or None,
        district_id=district_id,
        district_name=(district_name or region.district or "").strip() or None,
        mandal_id=mandal_id,
        mandal_name=mandal_name.strip() if mandal_name else None,
        village_id=village_id,
        village_name=village_name.strip() if village_name else None,
        department_hint_id=department_hint_id,
        contact_phone=(contact_phone or citizen.mobile or "").strip() or None,
        contact_email=(contact_email or citizen.email or "").strip() or None,
        location_text=effective_location_text,
        landmark=landmark.strip() if landmark else None,
        latitude=latitude if has_coords else None,
        longitude=longitude if has_coords else None,
        has_verified_coordinates=has_coords,
        affected_people_estimate=affected_people_estimate,
        issue_duration_days=issue_duration_days,
        status="Submitted",
        priority="Medium",
        due_date=default_due,
        estimated_resolution_date=default_due,
        last_public_note="Your complaint has been registered and is being forwarded to the concerned department.",
    )
    db.add(complaint)
    db.flush()

    db.add(
        ComplaintStatusHistory(
            complaint_id=complaint.id,
            from_status=None,
            to_status="Submitted",
            changed_by_id=citizen.id,
            changed_by_role="citizen",
            note="Complaint submitted by citizen.",
            is_public=True,
        )
    )

    _record_status(db, complaint, "Under AI Analysis", None, "SAMADHANX AI is analyzing language, category, priority, and potential duplicates.", True)

    conf_thresh = get_setting_float(db, "ai_confidence_threshold", settings.AI_CONFIDENCE_THRESHOLD)
    dup_thresh = get_setting_float(db, "ai_duplicate_threshold", settings.AI_DUPLICATE_THRESHOLD)

    categories = _load_categories_for_ai(db)
    existing = _load_existing_for_duplicates(db, complaint.id)

    result = ai_engine.analyze_complaint(
        title=complaint.title,
        description=complaint.original_description,
        location_text=complaint.location_text,
        categories=categories,
        existing_complaints=existing,
        region_id=region.id,
        affected_people_estimate=affected_people_estimate,
        issue_duration_days=issue_duration_days,
        confidence_threshold=conf_thresh,
        duplicate_threshold=dup_thresh,
    )

    if result.get("complaint_embedding"):
        complaint.embedding_json = json.dumps(result["complaint_embedding"])

    # Store internal translation metadata (original_description is NEVER touched)
    complaint.submitted_language = result["detected_language"] if result["detected_language"] != "unknown" else (declared_language or "en")
    complaint.translated_description = result.get("translated_description")
    complaint.translation_provider = result.get("translation_provider")
    complaint.translation_status = result.get("translation_status")

    pred_cat = result.get("predicted_category")
    dept_id = pred_cat["department_id"] if pred_cat else None
    dept_name = pred_cat["department_name"] if pred_cat else None
    cat_id = pred_cat["id"] if pred_cat else None

    # If AI is uncertain and citizen explicitly picked a valid department hint, use it for routing
    if result["routing_decision"] == "admin_review" and department_hint_id:
        hint_dept = db.query(Department).filter(Department.id == department_hint_id, Department.is_active == True).first()
        if hint_dept:
            dept_id = hint_dept.id
            dept_name = hint_dept.name
            result["routing_decision"] = "auto_assigned"
            result["uncertainty_reason"] = None

    if pred_cat and pred_cat.get("sla_days"):
        due = utcnow() + timedelta(days=int(pred_cat["sla_days"]))
        complaint.due_date = due
        complaint.estimated_resolution_date = due

    complaint.priority = result["suggested_priority"]

    ai_record = ComplaintAIAnalysis(
        complaint_id=complaint.id,
        detected_language=result["detected_language"],
        language_name=result["language_name"],
        language_confidence=result["language_confidence"],
        normalized_text=result["normalized_text"],
        summary=result["summary"],
        extracted_service=result["extracted_service"],
        extracted_location_hint=result["extracted_location_hint"],
        predicted_category_id=cat_id,
        predicted_category_name=pred_cat["name"] if pred_cat else None,
        category_confidence=result["category_confidence"],
        classification_explanation=result["classification_explanation"],
        alternative_categories_json=json.dumps(result["alternative_categories"], ensure_ascii=False),
        recommended_department_id=dept_id,
        recommended_department_name=dept_name,
        suggested_priority=result["suggested_priority"],
        priority_reason=result["priority_reason"],
        routing_decision=result["routing_decision"],
        uncertainty_reason=result["uncertainty_reason"],
        processing_mode=result["processing_mode"],
        model_name=result["model_name"],
        is_fallback=result["is_fallback"],
        fallback_reason=result["fallback_reason"],
        resolution_quality_status="not_checked",
    )
    db.add(ai_record)

    # Duplicate handling — NEVER auto-rejects; flags for review & groups clusters
    dups = result.get("duplicates", [])
    for d in dups:
        matched = db.query(Complaint).filter(Complaint.id == d["matched_complaint_id"]).first()
        if not matched:
            continue
        dm = DuplicateMatch(
            source_complaint_id=complaint.id,
            matched_complaint_id=matched.id,
            similarity_score=d["similarity_score"],
            same_region=d["same_region"],
            same_category=d["same_category"],
            match_method=d["match_method"],
            review_status="pending",
        )
        db.add(dm)
        # Attach to cluster if high similarity in same region/locality
        same_locality = bool(
            (complaint.village_name and matched.village_name and complaint.village_name.strip().lower() == matched.village_name.strip().lower())
            or (complaint.mandal_name and matched.mandal_name and complaint.mandal_name.strip().lower() == matched.mandal_name.strip().lower())
        )
        loc_label = complaint.village_name or complaint.mandal_name or complaint.district_name or region.name
        if (d["same_region"] or same_locality) and d["similarity_score"] >= max(0.50, dup_thresh - 0.16):
            if matched.cluster_id:
                cluster = db.query(ComplaintCluster).filter(ComplaintCluster.id == matched.cluster_id).first()
            else:
                cluster = ComplaintCluster(
                    cluster_code=generate_cluster_code(db),
                    title=f"{pred_cat['name'] if pred_cat else 'Civic Issue'} — {loc_label}",
                    category_id=cat_id,
                    department_id=dept_id or matched.department_id,
                    region_id=region.id,
                    locality_name=loc_label,
                    priority=complaint.priority,
                    status="Active",
                    complaint_count=1,
                    avg_similarity=d["similarity_score"],
                    summary=f"Multiple citizens reported similar issues in {loc_label}. Individual complaint IDs are preserved.",
                )
                db.add(cluster)
                db.flush()
                matched.cluster_id = cluster.id
            if cluster:
                complaint.cluster_id = cluster.id
                cluster.complaint_count = (cluster.complaint_count or 1) + 1
                cluster.avg_similarity = d["similarity_score"]
                if not cluster.department_id and dept_id:
                    cluster.department_id = dept_id
                if cluster.complaint_count >= 5:
                    cluster.priority = "Urgent"
                    complaint.priority = "Urgent"
                elif cluster.complaint_count >= 3 and cluster.priority in ("Low", "Medium"):
                    cluster.priority = "High"
                    if complaint.priority in ("Low", "Medium"):
                        complaint.priority = "High"
                cluster.updated_at = utcnow()
                # Notify concerned officer about repeated complaints
                notify_officer_id = matched.assigned_officer_id or complaint.assigned_officer_id
                if notify_officer_id:
                    create_notification(
                        db,
                        user_id=notify_officer_id,
                        notification_type="similar_complaints",
                        title=f"Repeated Issue Group ({cluster.complaint_count} reports): {cluster.title}",
                        message=f"New related complaint {complaint.complaint_code} linked to {cluster.cluster_code} in {loc_label}.",
                        complaint_id=complaint.id,
                        link_url="/officer/groups",
                    )
                    cluster.officer_notified_at = utcnow()
                break

    if dups:
        db.add(
            AIReviewQueue(
                complaint_id=complaint.id,
                review_reason="duplicate_cluster",
                details=f"Detected {len(dups)} potentially similar complaint(s) (top similarity {dups[0]['similarity_score']:.2f}). Citizen complaint was accepted normally.",
                status="open",
            )
        )
        notify_admins(
            db,
            "duplicate_cluster",
            f"Potential Duplicate Cluster: {complaint.complaint_code}",
            f"{len(dups)} similar complaint(s) matched {complaint.complaint_code} in {region.name}. Review recommended.",
            complaint_id=complaint.id,
            link_url=f"/admin/clusters",
        )

    # Cross-language community complaint clustering (works across English/Telugu/Tanglish/Hindi)
    if not complaint.cluster_id:
        _attach_cross_language_cluster(
            db=db,
            complaint=complaint,
            region=region,
            cat_id=cat_id,
            dept_id=dept_id,
            dept_name=dept_name,
            topic=result.get("canonical_topic"),
        )

    # Routing decision
    if result["routing_decision"] == "auto_assigned" and dept_id:
        complaint.category_id = cat_id
        complaint.department_id = dept_id
        officer = _pick_regional_officer(db, dept_id, region.id)
        if officer:
            complaint.assigned_officer_id = officer.id
            db.add(
                ComplaintAssignment(
                    complaint_id=complaint.id,
                    department_id=dept_id,
                    region_id=region.id,
                    officer_id=officer.id,
                    assignment_type="auto_ai",
                    reason=f"Auto-routed via AI classification '{pred_cat['name']}' (score {result['category_confidence']:.2f}) to {dept_name} — {region.name}.",
                    is_current=True,
                )
            )
            _record_status(
                db,
                complaint,
                "Assigned",
                None,
                f"Automatically routed to {dept_name} ({region.name}) and assigned to regional officer queue.",
                True,
            )
            create_notification(
                db,
                user_id=officer.id,
                notification_type="new_assignment",
                title=f"New Complaint Assigned: {complaint.complaint_code}",
                message=f"Category: {pred_cat['name']} | Priority: {complaint.priority} | Region: {region.name}",
                complaint_id=complaint.id,
                link_url=f"/officer/complaints/{complaint.id}",
            )
        else:
            db.add(
                ComplaintAssignment(
                    complaint_id=complaint.id,
                    department_id=dept_id,
                    region_id=region.id,
                    officer_id=None,
                    assignment_type="queue",
                    reason=f"Auto-routed to {dept_name} ({region.name}) queue; no active officer currently mapped for this dept/region.",
                    is_current=True,
                )
            )
            _record_status(
                db,
                complaint,
                "Assigned",
                None,
                f"Routed to {dept_name} ({region.name}) assignment queue awaiting officer pickup.",
                True,
            )
            notify_admins(
                db,
                "uncertain_routing",
                f"Unstaffed Region Queue: {complaint.complaint_code}",
                f"Routed to {dept_name} in {region.name}, but no available officer is mapped.",
                complaint_id=complaint.id,
                link_url=f"/admin/complaints/{complaint.id}",
            )
    else:
        complaint.category_id = cat_id
        _record_status(
            db,
            complaint,
            "Awaiting Admin Review",
            None,
            "AI flagged this complaint for admin review to confirm the best department before assignment.",
            True,
        )
        db.add(
            AIReviewQueue(
                complaint_id=complaint.id,
                review_reason="low_confidence" if (result["category_confidence"] or 0) < conf_thresh else "uncertain_routing",
                details=result["uncertainty_reason"] or "Uncertain AI classification or department mapping.",
                status="open",
            )
        )
        notify_admins(
            db,
            "ai_review",
            f"Admin Review Required: {complaint.complaint_code}",
            result["uncertainty_reason"] or "AI classification requires confirmation.",
            complaint_id=complaint.id,
            link_url="/admin/ai-review",
        )

    # Notify citizen in their preferred language (no technical AI jargon)
    create_localized_notification(
        db,
        user=citizen,
        notification_type="complaint_submitted",
        fallback_title=f"Complaint Registered: {complaint.complaint_code}",
        fallback_message=(
            f"Your complaint has been registered with ID {complaint.complaint_code} "
            f"and forwarded to {dept_name or 'the review desk'}. Status: {complaint.status}."
        ),
        complaint_id=complaint.id,
        link_url=f"/citizen/complaints/{complaint.id}",
        code=complaint.complaint_code,
        dept=dept_name or "our verification team",
        status=complaint.status,
    )

    # Check high complaint volume alert in district for admins
    if complaint.district_name:
        dist_cnt = db.query(func.count(Complaint.id)).filter(
            Complaint.district_name == complaint.district_name,
            Complaint.status != "Citizen-Verified Resolved",
        ).scalar() or 0
        if dist_cnt == settings.DISTRICT_VOLUME_ALERT_THRESHOLD:
            notify_admins(
                db,
                "high_volume_alert",
                f"High Complaint Volume: {complaint.district_name}",
                f"{complaint.district_name} has reached {dist_cnt} active complaints.",
                complaint_id=complaint.id,
                link_url="/admin/districts",
            )

    log_audit(
        db,
        action="complaint.submit",
        entity_type="complaint",
        entity_id=complaint.complaint_code,
        actor=citizen,
        details={
            "region": region.name,
            "detected_language": result["detected_language"],
            "predicted_category": pred_cat["name"] if pred_cat else None,
            "confidence": result["category_confidence"],
            "processing_mode": result["processing_mode"],
            "routing_decision": result["routing_decision"],
            "duplicate_count": len(dups),
        },
        ip_address=ip_address,
    )

    db.commit()
    db.refresh(complaint)
    return complaint


def update_complaint_status(
    db: Session,
    complaint: Complaint,
    actor: User,
    new_status: str,
    note: str,
    is_public: bool = True,
    priority: Optional[str] = None,
    ip_address: Optional[str] = None,
) -> Complaint:
    if actor.role == "officer" and new_status not in ALLOWED_OFFICER_STATUSES:
        raise ValueError(
            "Officers may only set status to In Progress, Awaiting Additional Information, or Escalated. "
            "Use Submit Resolution to send for citizen verification."
        )
    if actor.role == "admin" and new_status not in ALLOWED_ADMIN_STATUSES:
        raise ValueError(f"Status '{new_status}' cannot be set directly.")

    if priority and priority in {"Low", "Medium", "High", "Urgent"}:
        complaint.priority = priority

    if new_status == "Awaiting Additional Information":
        complaint.needs_info_prompt = note

    _record_status(db, complaint, new_status, actor, note, is_public)

    if is_public:
        db.add(
            ComplaintResponse(
                complaint_id=complaint.id,
                author_id=actor.id,
                author_role=actor.role,
                response_type="info_request" if new_status == "Awaiting Additional Information" else "public_update",
                message=note,
                is_internal=False,
            )
        )
        create_notification(
            db,
            user_id=complaint.citizen_id,
            notification_type="info_requested" if new_status == "Awaiting Additional Information" else "status_changed",
            title=f"{'Information Requested' if new_status == 'Awaiting Additional Information' else 'Status Updated'}: {complaint.complaint_code}",
            message=f"Status is now '{new_status}'. Update: {note[:180]}",
            complaint_id=complaint.id,
            link_url=f"/citizen/complaints/{complaint.id}",
        )

    if new_status == "Escalated":
        notify_admins(
            db,
            "escalation",
            f"Complaint Escalated: {complaint.complaint_code}",
            f"{actor.full_name} escalated {complaint.complaint_code}: {note[:160]}",
            complaint_id=complaint.id,
            link_url=f"/admin/escalations",
        )

    log_audit(
        db,
        action="complaint.status_update",
        entity_type="complaint",
        entity_id=complaint.complaint_code,
        actor=actor,
        details={"new_status": new_status, "note": note[:200], "priority": priority},
        ip_address=ip_address,
    )
    db.commit()
    db.refresh(complaint)
    return complaint


def submit_resolution(
    db: Session,
    complaint: Complaint,
    officer: User,
    explanation: str,
    action_taken: Optional[str] = None,
    work_completed: Optional[str] = None,
    resolution_date: Optional[str] = None,
    remarks: Optional[str] = None,
    preventive_steps: Optional[str] = None,
    ip_address: Optional[str] = None,
) -> dict:
    if complaint.status == "Citizen-Verified Resolved":
        raise ValueError("This complaint has already been verified and closed by the citizen.")

    full_message_parts = [explanation.strip()]
    if work_completed and work_completed.strip():
        full_message_parts.append(f"Work Completed: {work_completed.strip()}")
    if action_taken and action_taken.strip():
        full_message_parts.append(f"Action Taken: {action_taken.strip()}")
    if remarks and remarks.strip():
        full_message_parts.append(f"Officer Remarks: {remarks.strip()}")
    if preventive_steps and preventive_steps.strip():
        full_message_parts.append(f"Preventive Steps: {preventive_steps.strip()}")
    full_message = "\n\n".join(full_message_parts)

    parsed_res_date = utcnow()
    if resolution_date and resolution_date.strip():
        try:
            parsed_res_date = datetime.fromisoformat(resolution_date.strip().replace("Z", ""))
        except Exception:
            parsed_res_date = utcnow()

    emb = None
    if complaint.embedding_json:
        try:
            emb = json.loads(complaint.embedding_json)
        except Exception:
            emb = None

    rel_thresh = get_setting_float(db, "ai_resolution_relevance_threshold", settings.AI_RESOLUTION_RELEVANCE_THRESHOLD)
    qc = ai_engine.check_resolution_quality(
        original_complaint_text=complaint.original_description,
        resolution_text=full_message,
        complaint_embedding=emb,
        relevance_threshold=rel_thresh,
    )

    resp = ComplaintResponse(
        complaint_id=complaint.id,
        author_id=officer.id,
        author_role=officer.role,
        response_type="resolution",
        message=full_message,
        is_internal=False,
        ai_quality_flag=qc["is_flagged"],
        ai_quality_score=qc["relevance_score"],
        ai_quality_explanation=qc["explanation"],
    )
    db.add(resp)

    db.add(
        ResolutionRecord(
            complaint_id=complaint.id,
            submitted_by_officer_id=officer.id,
            employee_id=complaint.assigned_employee_id,
            explanation=explanation.strip(),
            action_taken=action_taken.strip() if action_taken else None,
            work_completed=work_completed.strip() if work_completed else None,
            resolution_date=parsed_res_date,
            remarks=remarks.strip() if remarks else None,
            preventive_steps=preventive_steps.strip() if preventive_steps else None,
            submission_type="officer_resolution",
            approval_status="approved",
            approved_by_officer_id=officer.id,
            approved_at=utcnow(),
            verified_by_officer_id=officer.id,
            verified_at=utcnow(),
            citizen_verified=False,
        )
    )

    if complaint.ai_analysis:
        complaint.ai_analysis.resolution_quality_status = qc["status"]
        complaint.ai_analysis.resolution_relevance_score = qc["relevance_score"]
        complaint.ai_analysis.resolution_quality_notes = qc["explanation"]

    # Record Marked as Resolved / Resolution Submitted, then Awaiting Citizen Verification (NEVER close directly)
    _record_status(db, complaint, "Resolution Submitted", officer, f"Marked as resolved by {officer.full_name}.", True)
    _record_status(
        db,
        complaint,
        "Awaiting Citizen Verification",
        officer,
        "Marked as resolved by the concerned department. Awaiting citizen verification.",
        True,
    )
    complaint.is_overdue = False

    if qc["is_flagged"]:
        db.add(
            AIReviewQueue(
                complaint_id=complaint.id,
                review_reason="resolution_quality_flag",
                details=qc["explanation"],
                status="open",
            )
        )
        notify_admins(
            db,
            "ai_quality_flag",
            f"Resolution Quality Flag: {complaint.complaint_code}",
            qc["explanation"][:220],
            complaint_id=complaint.id,
            link_url="/admin/ai-review",
        )

    create_notification(
        db,
        user_id=complaint.citizen_id,
        notification_type="resolution_submitted",
        title=f"Please Verify Resolution: {complaint.complaint_code}",
        message=(
            f"Your complaint {complaint.complaint_code} has been marked as resolved by the concerned department. "
            "Please verify whether your problem has actually been solved."
        ),
        complaint_id=complaint.id,
        link_url=f"/citizen/complaints/{complaint.id}",
    )

    log_audit(
        db,
        action="complaint.submit_resolution",
        entity_type="complaint",
        entity_id=complaint.complaint_code,
        actor=officer,
        details={"quality_status": qc["status"], "relevance_score": qc["relevance_score"], "is_flagged": qc["is_flagged"]},
        ip_address=ip_address,
    )
    db.commit()
    db.refresh(complaint)
    return {"complaint": complaint, "quality_check": qc, "response_id": resp.id}


def citizen_verify_resolution(
    db: Session,
    complaint: Complaint,
    citizen: User,
    is_resolved: bool,
    satisfaction_rating: Optional[int] = None,
    feedback_comment: Optional[str] = None,
    reopen_reason: Optional[str] = None,
    ip_address: Optional[str] = None,
) -> Complaint:
    if complaint.citizen_id != citizen.id:
        raise PermissionError("You can only verify your own complaints.")

    # Prevent duplicate verification submissions for the same resolution
    if is_resolved and complaint.status not in ("Awaiting Citizen Verification", "Resolution Submitted"):
        raise ValueError("This complaint is not currently awaiting citizen verification.")

    latest_res = (
        db.query(ResolutionRecord)
        .filter(ResolutionRecord.complaint_id == complaint.id)
        .order_by(ResolutionRecord.created_at.desc())
        .first()
    )
    if not is_resolved and complaint.status in ("Citizen-Verified Resolved", "Awaiting Citizen Verification", "Resolution Submitted"):
        pass
    elif not is_resolved and complaint.reopen_count and complaint.status == "In Progress":
        raise ValueError("This complaint has already been reopened and is in progress.")

    verification = CitizenVerification(
        complaint_id=complaint.id,
        citizen_id=citizen.id,
        is_resolved=is_resolved,
        satisfaction_rating=satisfaction_rating if is_resolved else None,
        feedback_comment=feedback_comment,
        reopen_reason=None if is_resolved else (reopen_reason or feedback_comment),
    )
    db.add(verification)

    if is_resolved:
        _record_status(
            db,
            complaint,
            "Citizen-Verified Resolved",
            citizen,
            feedback_comment or "Citizen verified that the problem is solved. Complaint closed.",
            True,
        )
        complaint.resolved_at = utcnow()
        complaint.is_overdue = False
        if latest_res:
            latest_res.citizen_verified = True
        create_localized_notification(
            db,
            user=citizen,
            notification_type="verified_resolved",
            fallback_title=f"Complaint Closed: {complaint.complaint_code}",
            fallback_message="Thank you for verifying the resolution. Your complaint has been successfully closed.",
            complaint_id=complaint.id,
            link_url=f"/citizen/complaints/{complaint.id}",
            code=complaint.complaint_code,
        )
        if complaint.assigned_officer_id:
            create_notification(
                db,
                user_id=complaint.assigned_officer_id,
                notification_type="verified_resolved",
                title=f"Citizen Confirmed Resolution: {complaint.complaint_code}",
                message=f"Citizen verified {complaint.complaint_code} as resolved."
                + (f" Rating: {satisfaction_rating}/5." if satisfaction_rating else ""),
                complaint_id=complaint.id,
                link_url=f"/officer/complaints/{complaint.id}",
            )
    else:
        reason_text = (reopen_reason or feedback_comment or "Citizen reported the issue remains unresolved.").strip()
        complaint.reopen_count = (complaint.reopen_count or 0) + 1
        complaint.resolved_at = None
        complaint.due_date = utcnow() + timedelta(days=get_setting_int(db, "default_sla_days", settings.DEFAULT_SLA_DAYS))
        db.add(
            ComplaintResponse(
                complaint_id=complaint.id,
                author_id=citizen.id,
                author_role="citizen",
                response_type="reopen_reason",
                message=reason_text,
                is_internal=False,
            )
        )
        _record_status(
            db,
            complaint,
            "Reopened",
            citizen,
            f"Citizen reported issue not solved (#{complaint.reopen_count}): {reason_text}",
            True,
        )
        _record_status(
            db,
            complaint,
            "In Progress",
            citizen,
            "Reopened complaint returned to Work in Progress.",
            True,
        )
        if complaint.assigned_officer_id:
            create_notification(
                db,
                user_id=complaint.assigned_officer_id,
                notification_type="complaint_reopened",
                title=f"Work Needs More Attention: {complaint.complaint_code}",
                message=f"Citizen reported the issue is still not solved: {reason_text[:180]}",
                complaint_id=complaint.id,
                link_url=f"/officer/complaints/{complaint.id}",
            )
        if complaint.assigned_employee and getattr(complaint.assigned_employee, "user_id", None):
            create_notification(
                db,
                user_id=complaint.assigned_employee.user_id,
                notification_type="complaint_reopened",
                title=f"Work Needs More Attention: {complaint.complaint_code}",
                message=f"Citizen reported the issue is still not solved: {reason_text[:180]}",
                complaint_id=complaint.id,
                link_url=f"/officer/complaints/{complaint.id}",
            )
        notify_admins(
            db,
            "complaint_reopened",
            f"Reopened Complaint: {complaint.complaint_code}",
            f"Reopened ({complaint.reopen_count}x) by citizen. Reason: {reason_text[:180]}",
            complaint_id=complaint.id,
            link_url=f"/admin/complaints/{complaint.id}",
        )

    log_audit(
        db,
        action="complaint.citizen_verify" if is_resolved else "complaint.reopen",
        entity_type="complaint",
        entity_id=complaint.complaint_code,
        actor=citizen,
        details={"is_resolved": is_resolved, "rating": satisfaction_rating, "reopen_count": complaint.reopen_count},
        ip_address=ip_address,
    )
    db.commit()
    db.refresh(complaint)
    return complaint


def admin_transfer_or_assign(
    db: Session,
    complaint: Complaint,
    admin: User,
    reason: str,
    department_id: Optional[int] = None,
    region_id: Optional[int] = None,
    officer_id: Optional[int] = None,
    category_id: Optional[int] = None,
    priority: Optional[str] = None,
    assignment_type: str = "transfer",
    ip_address: Optional[str] = None,
) -> Complaint:
    # Deactivate old current assignments
    for a in complaint.assignments:
        if a.is_current:
            a.is_current = False

    if category_id:
        complaint.category_id = category_id
    if department_id:
        complaint.department_id = department_id
    if region_id:
        complaint.region_id = region_id
    if priority and priority in {"Low", "Medium", "High", "Urgent"}:
        complaint.priority = priority

    target_officer_id = officer_id
    if not target_officer_id and complaint.department_id and complaint.region_id:
        picked = _pick_regional_officer(db, complaint.department_id, complaint.region_id)
        target_officer_id = picked.id if picked else None
    complaint.assigned_officer_id = target_officer_id

    db.add(
        ComplaintAssignment(
            complaint_id=complaint.id,
            department_id=complaint.department_id,
            region_id=complaint.region_id,
            officer_id=target_officer_id,
            assigned_by_id=admin.id,
            assignment_type=assignment_type,
            reason=reason,
            is_current=True,
        )
    )

    new_status = {"escalation": "Escalated", "admin_assign": "Assigned"}.get(assignment_type, "Transferred")
    dept_name = db.query(Department.name).filter(Department.id == complaint.department_id).scalar() if complaint.department_id else "Unassigned"
    _record_status(db, complaint, new_status, admin, f"{assignment_type.replace('_', ' ').title()} to {dept_name}: {reason}", True)
    if assignment_type == "transfer":
        _record_status(db, complaint, "Assigned", admin, f"Assigned to {dept_name} queue following transfer.", True)

    if target_officer_id:
        create_notification(
            db,
            user_id=target_officer_id,
            notification_type="transfer_assignment",
            title=f"Complaint Assigned ({assignment_type.title()}): {complaint.complaint_code}",
            message=f"Admin note: {reason[:200]}",
            complaint_id=complaint.id,
            link_url=f"/officer/complaints/{complaint.id}",
        )

    create_notification(
        db,
        user_id=complaint.citizen_id,
        notification_type="complaint_assigned",
        title=f"Department Updated: {complaint.complaint_code}",
        message=f"Your complaint is now assigned to {dept_name}.",
        complaint_id=complaint.id,
        link_url=f"/citizen/complaints/{complaint.id}",
    )

    log_audit(
        db,
        action=f"complaint.{assignment_type}",
        entity_type="complaint",
        entity_id=complaint.complaint_code,
        actor=admin,
        details={
            "department_id": complaint.department_id,
            "region_id": complaint.region_id,
            "officer_id": target_officer_id,
            "category_id": complaint.category_id,
            "reason": reason,
        },
        ip_address=ip_address,
    )
    db.commit()
    db.refresh(complaint)
    return complaint


def submit_employee_completed_work(
    db: Session,
    complaint: Complaint,
    actor: User,
    completion_description: str,
    remarks: Optional[str] = None,
    employee_id: Optional[int] = None,
    ip_address: Optional[str] = None,
) -> ResolutionRecord:
    """
    Step 1 of the separate approval workflow:
    Employee submits completed work -> status becomes 'Awaiting Officer Approval'
    (displayed as 'Waiting for Officer Approval'). NEVER auto-approves!
    """
    if complaint.status in ("Citizen-Verified Resolved", "Rejected"):
        raise ValueError(f"Cannot submit work when complaint status is '{complaint.status}'.")

    # Resolve assigned employee record
    emp = None
    if employee_id:
        emp = db.query(DepartmentEmployee).filter(DepartmentEmployee.id == employee_id).first()
    if not emp and actor.role == "employee":
        emp = db.query(DepartmentEmployee).filter(DepartmentEmployee.user_id == actor.id).first()
    if not emp and complaint.assigned_employee_id:
        emp = db.query(DepartmentEmployee).filter(DepartmentEmployee.id == complaint.assigned_employee_id).first()

    emp_name = emp.full_name if emp else actor.full_name
    if emp and not complaint.assigned_employee_id:
        complaint.assigned_employee_id = emp.id

    rec = ResolutionRecord(
        complaint_id=complaint.id,
        submitted_by_officer_id=actor.id,
        employee_id=emp.id if emp else None,
        submitted_by_employee_name=emp_name,
        explanation=completion_description.strip(),
        work_completed=completion_description.strip(),
        remarks=remarks.strip() if remarks else None,
        resolution_date=utcnow(),
        submission_type="employee_submission",
        approval_status="pending",
        citizen_verified=False,
    )
    db.add(rec)
    db.flush()

    msg = f"Completed work submitted by {emp_name}: {completion_description.strip()}"
    if remarks and remarks.strip():
        msg += f"\nRemarks: {remarks.strip()}"
    db.add(
        ComplaintResponse(
            complaint_id=complaint.id,
            author_id=actor.id,
            author_role=actor.role,
            response_type="work_submitted",
            message=msg,
            is_internal=True,
        )
    )

    _record_status(
        db,
        complaint,
        "Awaiting Officer Approval",
        actor,
        f"Completed work submitted by {emp_name}. Waiting for Officer Approval.",
        False,
    )

    # Notify responsible department officer(s)
    notified_users = set()
    if complaint.assigned_officer_id:
        notified_users.add(complaint.assigned_officer_id)
    elif complaint.department_id:
        ops = (
            db.query(OfficerProfile)
            .join(User, OfficerProfile.user_id == User.id)
            .filter(User.is_active == True, OfficerProfile.department_id == complaint.department_id)
            .all()
        )
        for op in ops:
            notified_users.add(op.user_id)

    for uid in notified_users:
        create_notification(
            db,
            user_id=uid,
            notification_type="awaiting_officer_approval",
            title=f"Work Awaiting Approval: {complaint.complaint_code}",
            message=f"{emp_name} submitted completed work for {complaint.complaint_code}. Please review and approve or request further work.",
            complaint_id=complaint.id,
            link_url=f"/officer/complaints/{complaint.id}",
        )

    log_audit(
        db,
        action="employee.submit_completed_work",
        entity_type="complaint",
        entity_id=complaint.complaint_code,
        actor=actor,
        details={"resolution_record_id": rec.id, "employee_name": emp_name},
        ip_address=ip_address,
    )
    db.commit()
    db.refresh(rec)
    return rec


def officer_approve_completed_work(
    db: Session,
    complaint: Complaint,
    officer: User,
    resolution_record_id: Optional[int] = None,
    notes: Optional[str] = None,
    ip_address: Optional[str] = None,
) -> Complaint:
    """
    Step 2a: Officer approves pending completed work.
    - Strictly forbidden for citizens or employees (enforced here AND in router).
    - Prevents an employee who submitted the record from approving it.
    - Sets status to 'Awaiting Citizen Verification' ('Waiting for Your Confirmation').
    - Notifies the citizen.
    """
    if officer.role not in ("officer", "admin"):
        raise PermissionError("Only department officers or administrators can approve completed work.")
    if complaint.status == "Citizen-Verified Resolved":
        raise ValueError("This complaint has already been verified and closed by the citizen.")

    q = db.query(ResolutionRecord).filter(
        ResolutionRecord.complaint_id == complaint.id,
        ResolutionRecord.approval_status == "pending",
    )
    if resolution_record_id:
        q = q.filter(ResolutionRecord.id == resolution_record_id)
    rec = q.order_by(ResolutionRecord.created_at.desc()).first()
    if not rec:
        raise ValueError("No pending completed work submission found waiting for approval.")

    # Extra safeguard against self-approval if an employee somehow reached this path
    if officer.role == "employee" or (
        rec.submission_type == "employee_submission"
        and rec.employee
        and getattr(rec.employee, "user_id", None) == officer.id
    ):
        raise PermissionError("Employees cannot approve their own completed work.")

    now = utcnow()
    rec.approval_status = "approved"
    rec.approved_by_officer_id = officer.id
    rec.approved_at = now
    rec.verified_by_officer_id = officer.id
    rec.verified_at = now
    if notes and notes.strip():
        rec.review_reason = notes.strip()

    public_msg = rec.explanation
    if rec.remarks:
        public_msg += f"\n\nRemarks: {rec.remarks}"
    if notes and notes.strip():
        public_msg += f"\n\nOfficer Note: {notes.strip()}"
    db.add(
        ComplaintResponse(
            complaint_id=complaint.id,
            author_id=officer.id,
            author_role=officer.role,
            response_type="resolution",
            message=public_msg,
            is_internal=False,
        )
    )

    _record_status(
        db,
        complaint,
        "Awaiting Citizen Verification",
        officer,
        "Completed work approved by officer. Waiting for Citizen Approval.",
        True,
    )
    complaint.is_overdue = False

    create_notification(
        db,
        user_id=complaint.citizen_id,
        notification_type="resolution_submitted",
        title=f"Waiting for Citizen Approval: {complaint.complaint_code}",
        message=(
            f"Your complaint {complaint.complaint_code} has been marked as resolved by the concerned department. "
            "Please confirm whether your problem is solved."
        ),
        complaint_id=complaint.id,
        link_url=f"/citizen/complaints/{complaint.id}",
    )

    log_audit(
        db,
        action="officer.approve_completed_work",
        entity_type="complaint",
        entity_id=complaint.complaint_code,
        actor=officer,
        details={"resolution_record_id": rec.id, "approved_at": now.isoformat()},
        ip_address=ip_address,
    )
    db.commit()
    db.refresh(complaint)
    return complaint


def officer_request_further_work(
    db: Session,
    complaint: Complaint,
    officer: User,
    reason: str,
    resolution_record_id: Optional[int] = None,
    ip_address: Optional[str] = None,
) -> Complaint:
    """
    Step 2b: Officer rejects submitted work and requests further work.
    - Preserves previous submission & review history.
    - Changes status back to 'In Progress'.
    - Notifies the assigned employee.
    """
    if officer.role not in ("officer", "admin"):
        raise PermissionError("Only department officers or administrators can request further work.")
    if not reason or len(reason.strip()) < 3:
        raise ValueError("Please enter a reason explaining what further work is needed.")

    q = db.query(ResolutionRecord).filter(
        ResolutionRecord.complaint_id == complaint.id,
        ResolutionRecord.approval_status == "pending",
    )
    if resolution_record_id:
        q = q.filter(ResolutionRecord.id == resolution_record_id)
    rec = q.order_by(ResolutionRecord.created_at.desc()).first()
    if not rec:
        raise ValueError("No pending work submission found to send back.")

    rec.approval_status = "further_work_requested"
    rec.approved_by_officer_id = officer.id
    rec.approved_at = utcnow()
    rec.review_reason = reason.strip()

    db.add(
        ComplaintResponse(
            complaint_id=complaint.id,
            author_id=officer.id,
            author_role=officer.role,
            response_type="further_work_requested",
            message=f"Officer requested further work: {reason.strip()}",
            is_internal=True,
        )
    )

    _record_status(
        db,
        complaint,
        "In Progress",
        officer,
        f"Further work requested: {reason.strip()}",
        False,
    )

    emp = rec.employee or complaint.assigned_employee
    if emp and getattr(emp, "user_id", None):
        create_notification(
            db,
            user_id=emp.user_id,
            notification_type="further_work_requested",
            title=f"Further Work Requested: {complaint.complaint_code}",
            message=f"Officer sent {complaint.complaint_code} back for further work: {reason.strip()[:180]}",
            complaint_id=complaint.id,
            link_url=f"/officer/complaints/{complaint.id}",
        )

    log_audit(
        db,
        action="officer.request_further_work",
        entity_type="complaint",
        entity_id=complaint.complaint_code,
        actor=officer,
        details={"resolution_record_id": rec.id, "reason": reason.strip()},
        ip_address=ip_address,
    )
    db.commit()
    db.refresh(complaint)
    return complaint
