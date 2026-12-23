from collections import Counter, defaultdict
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional
from sqlalchemy.orm import Session

from backend.models import (
    AIReviewQueue,
    Complaint,
    ComplaintCategory,
    ComplaintCluster,
    Department,
    Region,
    User,
    utcnow,
)


def _avg_resolution_hours(complaints: List[Complaint]) -> Optional[float]:
    durations = []
    for c in complaints:
        if c.status == "Citizen-Verified Resolved" and c.resolved_at and c.created_at:
            diff = (c.resolved_at - c.created_at).total_seconds() / 3600.0
            if diff >= 0:
                durations.append(diff)
    if not durations:
        return None
    return round(sum(durations) / len(durations), 1)


def build_summary_metrics(db: Session, complaints: List[Complaint]) -> Dict[str, Any]:
    total = len(complaints)
    pending_statuses = {"Submitted", "Under AI Analysis", "Awaiting Admin Review", "Assigned"}
    in_progress_statuses = {"In Progress", "Awaiting Additional Information", "Escalated", "Transferred"}
    awaiting_verify = {"Resolution Submitted", "Awaiting Citizen Verification"}

    pending = sum(1 for c in complaints if c.status in pending_statuses)
    in_progress = sum(1 for c in complaints if c.status in in_progress_statuses)
    verification_pending = sum(1 for c in complaints if c.status in awaiting_verify)
    resolved = sum(1 for c in complaints if c.status == "Citizen-Verified Resolved")
    reopened = sum(1 for c in complaints if c.status == "Reopened")
    overdue = sum(1 for c in complaints if c.is_overdue and c.status != "Citizen-Verified Resolved")

    return {
        "total_complaints": total,
        "pending_complaints": pending,
        "in_progress_complaints": in_progress,
        "awaiting_verification": verification_pending,
        "verified_resolved": resolved,
        "reopened_complaints": reopened,
        "overdue_complaints": overdue,
        "avg_resolution_hours": _avg_resolution_hours(complaints),
        "resolution_rate_percent": round((resolved / total) * 100, 1) if total > 0 else 0.0,
    }


def build_detailed_analytics(db: Session, scope_region_id: Optional[int] = None, scope_department_id: Optional[int] = None) -> Dict[str, Any]:
    query = db.query(Complaint)
    if scope_region_id is not None:
        query = query.filter(Complaint.region_id == scope_region_id)
    if scope_department_id is not None:
        query = query.filter(Complaint.department_id == scope_department_id)
    complaints = query.all()

    summary = build_summary_metrics(db, complaints)

    # Counts by status, priority, department, region, category, language
    by_status = Counter(c.status for c in complaints)
    by_priority = Counter(c.priority for c in complaints)
    by_dept = Counter(c.department.name if c.department else "Unassigned" for c in complaints)
    by_region = Counter(c.region.name if c.region else "Unknown" for c in complaints)
    by_category = Counter(c.category.name if c.category else "Unclassified" for c in complaints)
    by_language = Counter((c.ai_analysis.language_name if c.ai_analysis and c.ai_analysis.language_name else "Unknown") for c in complaints)

    # Trends over the last 30 days (grouped by date)
    now = utcnow()
    trend_map: Dict[str, int] = {}
    for i in range(13, -1, -1):
        day = (now - timedelta(days=i)).strftime("%Y-%m-%d")
        trend_map[day] = 0
    for c in complaints:
        if c.created_at:
            dkey = c.created_at.strftime("%Y-%m-%d")
            if dkey in trend_map:
                trend_map[dkey] += 1
    trends = [{"date": k, "count": v} for k, v in trend_map.items()]

    # Department performance
    dept_buckets: Dict[str, List[Complaint]] = defaultdict(list)
    for c in complaints:
        dept_buckets[c.department.name if c.department else "Unassigned"].append(c)
    department_performance = []
    for dept_name, items in sorted(dept_buckets.items()):
        resolved_cnt = sum(1 for x in items if x.status == "Citizen-Verified Resolved")
        overdue_cnt = sum(1 for x in items if x.is_overdue and x.status != "Citizen-Verified Resolved")
        reopened_cnt = sum(1 for x in items if (x.reopen_count or 0) > 0)
        department_performance.append(
            {
                "department": dept_name,
                "total": len(items),
                "resolved": resolved_cnt,
                "pending": len(items) - resolved_cnt,
                "overdue": overdue_cnt,
                "reopened": reopened_cnt,
                "avg_resolution_hours": _avg_resolution_hours(items),
                "resolution_rate": round((resolved_cnt / len(items)) * 100, 1) if items else 0.0,
            }
        )

    # Region performance
    reg_buckets: Dict[str, List[Complaint]] = defaultdict(list)
    for c in complaints:
        reg_buckets[c.region.name if c.region else "Unknown"].append(c)
    region_performance = []
    for reg_name, items in sorted(reg_buckets.items()):
        resolved_cnt = sum(1 for x in items if x.status == "Citizen-Verified Resolved")
        overdue_cnt = sum(1 for x in items if x.is_overdue and x.status != "Citizen-Verified Resolved")
        region_performance.append(
            {
                "region": reg_name,
                "total": len(items),
                "resolved": resolved_cnt,
                "overdue": overdue_cnt,
                "resolution_rate": round((resolved_cnt / len(items)) * 100, 1) if items else 0.0,
            }
        )

    # Early-warning insights (explicitly separating observed facts vs estimated alerts)
    insights = []
    hotspot_counter = Counter(
        (c.region.name if c.region else "Unknown", c.category.name if c.category else "Unclassified")
        for c in complaints
    )
    for (rname, cname), cnt in hotspot_counter.most_common(5):
        if cnt >= 2:
            insights.append(
                {
                    "type": "observed_hotspot",
                    "label": "Observed Recurring Issue",
                    "severity": "high" if cnt >= 3 else "medium",
                    "message": f"{cnt} complaints observed for '{cname}' in {rname}.",
                }
            )

    for dp in department_performance:
        if dp["overdue"] > 0:
            insights.append(
                {
                    "type": "observed_delay",
                    "label": "Observed SLA Delay",
                    "severity": "high",
                    "message": f"{dp['department']} currently has {dp['overdue']} overdue complaint(s) awaiting resolution.",
                }
            )

    # Simple linear trend estimate (explicitly marked as ESTIMATE)
    first_week = sum(v["count"] for v in trends[:7])
    second_week = sum(v["count"] for v in trends[7:])
    if second_week > first_week and second_week >= 3:
        pct = round(((second_week - first_week) / max(1, first_week)) * 100, 0)
        insights.append(
            {
                "type": "estimated_trend",
                "label": "Estimated Trend (Not Confirmed Fact)",
                "severity": "medium",
                "message": f"Recent 7-day volume ({second_week}) is higher than the prior 7 days ({first_week}); estimated short-term uptick (~{int(pct)}%) if inflow continues.",
            }
        )

    open_review_count = db.query(AIReviewQueue).filter(AIReviewQueue.status == "open").count()
    active_clusters = db.query(ComplaintCluster).filter(ComplaintCluster.status == "Active").count()
    total_citizens = db.query(User).filter(User.role == "citizen").count()
    total_officers = db.query(User).filter(User.role == "officer", User.is_active == True).count()

    return {
        "summary": summary,
        "counts": {
            "total_citizens": total_citizens,
            "total_officers": total_officers,
            "open_ai_reviews": open_review_count,
            "active_clusters": active_clusters,
        },
        "by_status": dict(by_status),
        "by_priority": dict(by_priority),
        "by_department": dict(by_dept),
        "by_region": dict(by_region),
        "by_category": dict(by_category),
        "by_language": dict(by_language),
        "trends": trends,
        "department_performance": department_performance,
        "region_performance": region_performance,
        "early_warning_insights": insights,
    }


def get_map_points(db: Session, scope_region_id: Optional[int] = None, scope_department_id: Optional[int] = None) -> Dict[str, Any]:
    """Only returns verified coordinates; never invents latitude/longitude."""
    query = db.query(Complaint)
    if scope_region_id is not None:
        query = query.filter(Complaint.region_id == scope_region_id)
    if scope_department_id is not None:
        query = query.filter(Complaint.department_id == scope_department_id)
    complaints = query.all()

    points = []
    unmapped_count = 0
    for c in complaints:
        if c.has_verified_coordinates and c.latitude is not None and c.longitude is not None:
            points.append(
                {
                    "id": c.id,
                    "complaint_code": c.complaint_code,
                    "category": c.category.name if c.category else "Unclassified",
                    "department": c.department.name if c.department else "Unassigned",
                    "region": c.region.name if c.region else "Unknown",
                    "status": c.status,
                    "priority": c.priority,
                    "latitude": c.latitude,
                    "longitude": c.longitude,
                    "cluster_id": c.cluster_id,
                }
            )
        else:
            unmapped_count += 1

    return {
        "verified_points": points,
        "unmapped_count": unmapped_count,
        "note": "Only complaints with citizen-provided verified coordinates are plotted on the map.",
    }
