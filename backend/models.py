from datetime import datetime, timezone
from sqlalchemy import (
    Boolean,
    Column,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import relationship
from backend.database import Base


def utcnow():
    return datetime.now(timezone.utc).replace(tzinfo=None)


# Valid complaint statuses as specified in requirements
COMPLAINT_STATUSES = [
    "Submitted",
    "Under AI Analysis",
    "Awaiting Admin Review",
    "Assigned",
    "In Progress",
    "Pending",
    "Awaiting Additional Information",
    "Awaiting Officer Approval",
    "Resolution Submitted",
    "Awaiting Citizen Verification",
    "Citizen-Verified Resolved",
    "Reopened",
    "Escalated",
    "Transferred",
    "Delayed",
    "Rejected",
]

SUPPORTED_LANGUAGES = ["en", "te", "hi", "ta", "kn", "ml", "mr", "bn"]

PRIORITY_LEVELS = ["Low", "Medium", "High", "Urgent"]

USER_ROLES = ["citizen", "officer", "employee", "admin"]


class User(Base):
    __tablename__ = "users"

    id = Column(Integer, primary_key=True, index=True)
    email = Column(String(255), unique=True, index=True, nullable=False)
    mobile = Column(String(20), unique=True, index=True, nullable=True)
    full_name = Column(String(150), nullable=False)
    password_hash = Column(String(255), nullable=False)
    role = Column(String(30), nullable=False, index=True, default="citizen")  # citizen, officer, admin
    is_active = Column(Boolean, default=True, nullable=False)
    is_demo = Column(Boolean, default=False, nullable=False)
    must_change_password = Column(Boolean, default=False, nullable=False)
    is_email_verified = Column(Boolean, default=False, nullable=False)
    email_verified_at = Column(DateTime, nullable=True)
    preferred_language = Column(String(20), default="en", nullable=False)
    consent_accepted = Column(Boolean, default=False, nullable=False)
    consent_accepted_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, default=utcnow, nullable=False)
    updated_at = Column(DateTime, default=utcnow, onupdate=utcnow, nullable=False)
    last_login_at = Column(DateTime, nullable=True)

    citizen_profile = relationship("CitizenProfile", back_populates="user", uselist=False, cascade="all, delete-orphan")
    officer_profile = relationship("OfficerProfile", back_populates="user", uselist=False, cascade="all, delete-orphan")
    notifications = relationship("Notification", back_populates="user", cascade="all, delete-orphan")


class Department(Base):
    __tablename__ = "departments"

    id = Column(Integer, primary_key=True, index=True)
    code = Column(String(30), unique=True, index=True, nullable=False)
    name = Column(String(150), unique=True, nullable=False)
    description = Column(Text, nullable=True)
    contact_email = Column(String(255), nullable=True)
    contact_phone = Column(String(30), nullable=True)
    sla_days = Column(Integer, default=7, nullable=False)
    is_active = Column(Boolean, default=True, nullable=False)
    created_at = Column(DateTime, default=utcnow, nullable=False)

    categories = relationship("ComplaintCategory", back_populates="department")
    officers = relationship("OfficerProfile", back_populates="department")


class Region(Base):
    __tablename__ = "regions"

    id = Column(Integer, primary_key=True, index=True)
    code = Column(String(30), unique=True, index=True, nullable=False)
    name = Column(String(150), unique=True, nullable=False)
    district = Column(String(120), nullable=True)
    state = Column(String(120), nullable=True)
    zone = Column(String(100), nullable=True)
    center_lat = Column(Float, nullable=True)
    center_lng = Column(Float, nullable=True)
    is_active = Column(Boolean, default=True, nullable=False)
    created_at = Column(DateTime, default=utcnow, nullable=False)

    officers = relationship("OfficerProfile", back_populates="region")


class District(Base):
    __tablename__ = "districts"

    id = Column(Integer, primary_key=True, index=True)
    code = Column(String(30), unique=True, index=True, nullable=False)
    name = Column(String(120), nullable=False, index=True)
    state = Column(String(120), nullable=False, default="Andhra Pradesh")
    region_id = Column(Integer, ForeignKey("regions.id", ondelete="SET NULL"), nullable=True)
    is_active = Column(Boolean, default=True, nullable=False)
    created_at = Column(DateTime, default=utcnow, nullable=False)

    region = relationship("Region")
    mandals = relationship("Mandal", back_populates="district", cascade="all, delete-orphan")


class Mandal(Base):
    __tablename__ = "mandals"

    id = Column(Integer, primary_key=True, index=True)
    district_id = Column(Integer, ForeignKey("districts.id", ondelete="CASCADE"), nullable=False, index=True)
    code = Column(String(40), index=True, nullable=True)
    name = Column(String(120), nullable=False)
    is_active = Column(Boolean, default=True, nullable=False)
    created_at = Column(DateTime, default=utcnow, nullable=False)

    district = relationship("District", back_populates="mandals")
    villages = relationship("Village", back_populates="mandal", cascade="all, delete-orphan")


class Village(Base):
    __tablename__ = "villages"

    id = Column(Integer, primary_key=True, index=True)
    mandal_id = Column(Integer, ForeignKey("mandals.id", ondelete="CASCADE"), nullable=False, index=True)
    name = Column(String(150), nullable=False)
    pincode = Column(String(12), nullable=True)
    is_active = Column(Boolean, default=True, nullable=False)
    created_at = Column(DateTime, default=utcnow, nullable=False)

    mandal = relationship("Mandal", back_populates="villages")


class DepartmentEmployee(Base):
    __tablename__ = "department_employees"

    id = Column(Integer, primary_key=True, index=True)
    employee_code = Column(String(50), unique=True, index=True, nullable=False)
    full_name = Column(String(150), nullable=False)
    email = Column(String(255), nullable=True)
    mobile = Column(String(25), nullable=True)
    designation = Column(String(120), nullable=False, default="Field Engineer")
    department_id = Column(Integer, ForeignKey("departments.id", ondelete="SET NULL"), nullable=True, index=True)
    region_id = Column(Integer, ForeignKey("regions.id", ondelete="SET NULL"), nullable=True, index=True)
    district_id = Column(Integer, ForeignKey("districts.id", ondelete="SET NULL"), nullable=True)
    officer_user_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True)
    is_available = Column(Boolean, default=True, nullable=False)
    is_active = Column(Boolean, default=True, nullable=False)
    created_at = Column(DateTime, default=utcnow, nullable=False)

    department = relationship("Department")
    region = relationship("Region")
    district = relationship("District")
    officer_user = relationship("User", foreign_keys=[officer_user_id])
    user = relationship("User", foreign_keys=[user_id])


class CitizenProfile(Base):
    __tablename__ = "citizen_profiles"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), unique=True, nullable=False)
    region_id = Column(Integer, ForeignKey("regions.id", ondelete="SET NULL"), nullable=True)
    state_name = Column(String(120), nullable=True)
    district_id = Column(Integer, ForeignKey("districts.id", ondelete="SET NULL"), nullable=True)
    mandal_id = Column(Integer, ForeignKey("mandals.id", ondelete="SET NULL"), nullable=True)
    village_id = Column(Integer, ForeignKey("villages.id", ondelete="SET NULL"), nullable=True)
    address = Column(Text, nullable=True)
    ward_number = Column(String(50), nullable=True)
    pincode = Column(String(12), nullable=True)
    created_at = Column(DateTime, default=utcnow, nullable=False)

    user = relationship("User", back_populates="citizen_profile")
    region = relationship("Region")
    district = relationship("District")
    mandal = relationship("Mandal")
    village = relationship("Village")


class OfficerProfile(Base):
    __tablename__ = "officer_profiles"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), unique=True, nullable=False)
    employee_code = Column(String(50), unique=True, index=True, nullable=False)
    designation = Column(String(120), nullable=False, default="Regional Grievance Officer")
    department_id = Column(Integer, ForeignKey("departments.id", ondelete="SET NULL"), nullable=True, index=True)
    region_id = Column(Integer, ForeignKey("regions.id", ondelete="SET NULL"), nullable=True, index=True)
    is_available = Column(Boolean, default=True, nullable=False)
    max_active_complaints = Column(Integer, default=50, nullable=False)
    created_at = Column(DateTime, default=utcnow, nullable=False)

    user = relationship("User", back_populates="officer_profile")
    department = relationship("Department", back_populates="officers")
    region = relationship("Region", back_populates="officers")


class ComplaintCategory(Base):
    __tablename__ = "complaint_categories"

    id = Column(Integer, primary_key=True, index=True)
    code = Column(String(40), unique=True, index=True, nullable=False)
    name = Column(String(120), unique=True, nullable=False)
    description = Column(Text, nullable=True)
    semantic_examples = Column(Text, nullable=True)  # JSON array of multilingual seed phrases for embeddings
    default_priority = Column(String(20), default="Medium", nullable=False)
    department_id = Column(Integer, ForeignKey("departments.id", ondelete="SET NULL"), nullable=True, index=True)
    sla_days = Column(Integer, default=7, nullable=False)
    is_active = Column(Boolean, default=True, nullable=False)
    created_at = Column(DateTime, default=utcnow, nullable=False)

    department = relationship("Department", back_populates="categories")


class ComplaintCluster(Base):
    __tablename__ = "complaint_clusters"

    id = Column(Integer, primary_key=True, index=True)
    cluster_code = Column(String(40), unique=True, index=True, nullable=False)
    title = Column(String(200), nullable=False)
    category_id = Column(Integer, ForeignKey("complaint_categories.id", ondelete="SET NULL"), nullable=True)
    department_id = Column(Integer, ForeignKey("departments.id", ondelete="SET NULL"), nullable=True)
    region_id = Column(Integer, ForeignKey("regions.id", ondelete="SET NULL"), nullable=True)
    locality_name = Column(String(200), nullable=True)
    priority = Column(String(20), default="Medium", nullable=False)
    status = Column(String(40), default="Active", nullable=False)  # Active, Reviewed, In Progress, Resolved, Dismissed
    complaint_count = Column(Integer, default=0, nullable=False)
    avg_similarity = Column(Float, nullable=True)
    summary = Column(Text, nullable=True)
    officer_notified_at = Column(DateTime, nullable=True)
    reviewed_by_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    reviewed_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, default=utcnow, nullable=False)
    updated_at = Column(DateTime, default=utcnow, onupdate=utcnow, nullable=False)

    category = relationship("ComplaintCategory")
    department = relationship("Department")
    region = relationship("Region")
    complaints = relationship("Complaint", back_populates="cluster")


class Complaint(Base):
    __tablename__ = "complaints"

    id = Column(Integer, primary_key=True, index=True)
    complaint_code = Column(String(40), unique=True, index=True, nullable=False)  # Human-readable e.g. SMX-2026-000101
    citizen_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)

    # Original citizen submission (NEVER overwritten by AI translation)
    title = Column(String(200), nullable=True)
    original_description = Column(Text, nullable=False)
    declared_language = Column(String(20), nullable=True)
    submitted_language = Column(String(20), nullable=True)
    translated_description = Column(Text, nullable=True)  # Internal English processing text
    translation_provider = Column(String(60), nullable=True)
    translation_status = Column(String(40), nullable=True)  # not_needed, translated, glossary_fallback, unavailable
    contact_phone = Column(String(25), nullable=True)
    contact_email = Column(String(255), nullable=True)
    affected_people_estimate = Column(Integer, nullable=True)
    issue_duration_days = Column(Integer, nullable=True)

    # Location & region (never fabricate coordinates)
    region_id = Column(Integer, ForeignKey("regions.id", ondelete="SET NULL"), nullable=False, index=True)
    state_name = Column(String(120), nullable=True)
    district_id = Column(Integer, ForeignKey("districts.id", ondelete="SET NULL"), nullable=True)
    district_name = Column(String(120), nullable=True, index=True)
    mandal_id = Column(Integer, ForeignKey("mandals.id", ondelete="SET NULL"), nullable=True)
    mandal_name = Column(String(120), nullable=True)
    village_id = Column(Integer, ForeignKey("villages.id", ondelete="SET NULL"), nullable=True)
    village_name = Column(String(150), nullable=True)
    location_text = Column(String(300), nullable=True)
    landmark = Column(String(200), nullable=True)
    latitude = Column(Float, nullable=True)
    longitude = Column(Float, nullable=True)
    has_verified_coordinates = Column(Boolean, default=False, nullable=False)

    # Routing & classification
    category_id = Column(Integer, ForeignKey("complaint_categories.id", ondelete="SET NULL"), nullable=True, index=True)
    department_id = Column(Integer, ForeignKey("departments.id", ondelete="SET NULL"), nullable=True, index=True)
    department_hint_id = Column(Integer, ForeignKey("departments.id", ondelete="SET NULL"), nullable=True)
    assigned_officer_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True)
    assigned_employee_id = Column(Integer, ForeignKey("department_employees.id", ondelete="SET NULL"), nullable=True, index=True)
    cluster_id = Column(Integer, ForeignKey("complaint_clusters.id", ondelete="SET NULL"), nullable=True, index=True)

    # Status & priority
    status = Column(String(50), default="Submitted", nullable=False, index=True)
    priority = Column(String(20), default="Medium", nullable=False, index=True)
    reopen_count = Column(Integer, default=0, nullable=False)
    is_overdue = Column(Boolean, default=False, nullable=False)
    is_demo = Column(Boolean, default=False, nullable=False)
    delay_reason = Column(Text, nullable=True)
    delayed_notified_at = Column(DateTime, nullable=True)
    deadline_alerted_at = Column(DateTime, nullable=True)
    due_date = Column(DateTime, nullable=True)
    estimated_resolution_date = Column(DateTime, nullable=True)
    resolved_at = Column(DateTime, nullable=True)
    last_public_note = Column(String(255), nullable=True)
    needs_info_prompt = Column(Text, nullable=True)

    # Stored embedding vector JSON for duplicate similarity checks
    embedding_json = Column(Text, nullable=True)

    created_at = Column(DateTime, default=utcnow, nullable=False, index=True)
    updated_at = Column(DateTime, default=utcnow, onupdate=utcnow, nullable=False)

    citizen = relationship("User", foreign_keys=[citizen_id])
    assigned_officer = relationship("User", foreign_keys=[assigned_officer_id])
    assigned_employee = relationship("DepartmentEmployee", foreign_keys=[assigned_employee_id])
    region = relationship("Region")
    district = relationship("District")
    mandal = relationship("Mandal")
    village = relationship("Village")
    category = relationship("ComplaintCategory")
    department = relationship("Department", foreign_keys=[department_id])
    department_hint = relationship("Department", foreign_keys=[department_hint_id])
    cluster = relationship("ComplaintCluster", back_populates="complaints")
    ai_analysis = relationship("ComplaintAIAnalysis", back_populates="complaint", uselist=False, cascade="all, delete-orphan")
    assignments = relationship("ComplaintAssignment", back_populates="complaint", cascade="all, delete-orphan", order_by="ComplaintAssignment.created_at.desc()")
    status_history = relationship("ComplaintStatusHistory", back_populates="complaint", cascade="all, delete-orphan", order_by="ComplaintStatusHistory.created_at.asc()")
    responses = relationship("ComplaintResponse", back_populates="complaint", cascade="all, delete-orphan", order_by="ComplaintResponse.created_at.asc()")
    evidence_files = relationship("ComplaintEvidence", back_populates="complaint", cascade="all, delete-orphan", order_by="ComplaintEvidence.created_at.asc()")
    verifications = relationship("CitizenVerification", back_populates="complaint", cascade="all, delete-orphan", order_by="CitizenVerification.created_at.desc()")
    resolution_records = relationship("ResolutionRecord", back_populates="complaint", cascade="all, delete-orphan", order_by="ResolutionRecord.created_at.desc()")
    review_items = relationship("AIReviewQueue", back_populates="complaint", cascade="all, delete-orphan")

    __table_args__ = (
        Index("ix_complaints_region_status", "region_id", "status"),
        Index("ix_complaints_dept_status", "department_id", "status"),
    )


class ComplaintAIAnalysis(Base):
    __tablename__ = "complaint_ai_analysis"

    id = Column(Integer, primary_key=True, index=True)
    complaint_id = Column(Integer, ForeignKey("complaints.id", ondelete="CASCADE"), unique=True, nullable=False)
    detected_language = Column(String(30), nullable=True)
    language_name = Column(String(50), nullable=True)
    language_confidence = Column(Float, nullable=True)
    normalized_text = Column(Text, nullable=True)  # Processed/translated internal text; never overwrites original
    summary = Column(Text, nullable=True)
    extracted_service = Column(String(120), nullable=True)
    extracted_location_hint = Column(String(200), nullable=True)

    predicted_category_id = Column(Integer, ForeignKey("complaint_categories.id", ondelete="SET NULL"), nullable=True)
    predicted_category_name = Column(String(120), nullable=True)
    category_confidence = Column(Float, nullable=True)
    classification_explanation = Column(Text, nullable=True)
    alternative_categories_json = Column(Text, nullable=True)  # JSON list of {category, score}

    recommended_department_id = Column(Integer, ForeignKey("departments.id", ondelete="SET NULL"), nullable=True)
    recommended_department_name = Column(String(150), nullable=True)

    suggested_priority = Column(String(20), nullable=True)
    priority_reason = Column(Text, nullable=True)

    routing_decision = Column(String(40), nullable=False, default="pending")  # auto_assigned, admin_review
    uncertainty_reason = Column(Text, nullable=True)

    # AI engine transparency
    processing_mode = Column(String(60), nullable=False, default="unknown")  # semantic_transformer, tfidf_fallback, rule_fallback
    model_name = Column(String(150), nullable=True)
    is_fallback = Column(Boolean, default=False, nullable=False)
    fallback_reason = Column(Text, nullable=True)

    # Last resolution quality check
    resolution_quality_status = Column(String(40), nullable=True)  # looks_relevant, flagged_for_review, not_checked
    resolution_relevance_score = Column(Float, nullable=True)
    resolution_quality_notes = Column(Text, nullable=True)

    analyzed_at = Column(DateTime, default=utcnow, nullable=False)

    complaint = relationship("Complaint", back_populates="ai_analysis")
    predicted_category = relationship("ComplaintCategory", foreign_keys=[predicted_category_id])
    recommended_department = relationship("Department", foreign_keys=[recommended_department_id])


class ComplaintAssignment(Base):
    __tablename__ = "complaint_assignments"

    id = Column(Integer, primary_key=True, index=True)
    complaint_id = Column(Integer, ForeignKey("complaints.id", ondelete="CASCADE"), nullable=False, index=True)
    department_id = Column(Integer, ForeignKey("departments.id", ondelete="SET NULL"), nullable=True)
    region_id = Column(Integer, ForeignKey("regions.id", ondelete="SET NULL"), nullable=True)
    officer_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    employee_id = Column(Integer, ForeignKey("department_employees.id", ondelete="SET NULL"), nullable=True)
    assigned_by_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    assignment_type = Column(String(40), nullable=False, default="auto_ai")  # auto_ai, admin_assign, officer_to_employee, transfer, escalation, queue
    employee_status = Column(String(40), nullable=True)  # Assigned, Working, Completed, Pending Verification
    work_notes = Column(Text, nullable=True)
    reason = Column(Text, nullable=True)
    is_current = Column(Boolean, default=True, nullable=False)
    created_at = Column(DateTime, default=utcnow, nullable=False)

    complaint = relationship("Complaint", back_populates="assignments")
    department = relationship("Department")
    region = relationship("Region")
    officer = relationship("User", foreign_keys=[officer_id])
    employee = relationship("DepartmentEmployee", foreign_keys=[employee_id])
    assigned_by = relationship("User", foreign_keys=[assigned_by_id])


class ResolutionRecord(Base):
    __tablename__ = "resolution_records"

    id = Column(Integer, primary_key=True, index=True)
    complaint_id = Column(Integer, ForeignKey("complaints.id", ondelete="CASCADE"), nullable=False, index=True)
    submitted_by_officer_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    employee_id = Column(Integer, ForeignKey("department_employees.id", ondelete="SET NULL"), nullable=True)
    explanation = Column(Text, nullable=False)
    action_taken = Column(Text, nullable=True)
    work_completed = Column(Text, nullable=True)
    resolution_date = Column(DateTime, nullable=True)
    remarks = Column(Text, nullable=True)
    preventive_steps = Column(Text, nullable=True)
    submission_type = Column(String(40), default="employee_submission", nullable=True)  # employee_submission, officer_resolution
    approval_status = Column(String(40), default="pending", nullable=True)  # pending, approved, further_work_requested
    approved_by_officer_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    approved_at = Column(DateTime, nullable=True)
    review_reason = Column(Text, nullable=True)
    submitted_by_employee_name = Column(String(150), nullable=True)
    verified_by_officer_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    verified_at = Column(DateTime, nullable=True)
    citizen_verified = Column(Boolean, default=False, nullable=False)
    created_at = Column(DateTime, default=utcnow, nullable=False)

    complaint = relationship("Complaint", back_populates="resolution_records")
    submitted_by_officer = relationship("User", foreign_keys=[submitted_by_officer_id])
    approved_by_officer = relationship("User", foreign_keys=[approved_by_officer_id])
    verified_by_officer = relationship("User", foreign_keys=[verified_by_officer_id])
    employee = relationship("DepartmentEmployee", foreign_keys=[employee_id])


class ComplaintStatusHistory(Base):
    __tablename__ = "complaint_status_history"

    id = Column(Integer, primary_key=True, index=True)
    complaint_id = Column(Integer, ForeignKey("complaints.id", ondelete="CASCADE"), nullable=False, index=True)
    from_status = Column(String(50), nullable=True)
    to_status = Column(String(50), nullable=False)
    changed_by_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    changed_by_role = Column(String(30), nullable=True)
    note = Column(Text, nullable=True)
    is_public = Column(Boolean, default=True, nullable=False)
    created_at = Column(DateTime, default=utcnow, nullable=False)

    complaint = relationship("Complaint", back_populates="status_history")
    changed_by = relationship("User")


class ComplaintResponse(Base):
    __tablename__ = "complaint_responses"

    id = Column(Integer, primary_key=True, index=True)
    complaint_id = Column(Integer, ForeignKey("complaints.id", ondelete="CASCADE"), nullable=False, index=True)
    author_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    author_role = Column(String(30), nullable=False)
    response_type = Column(String(40), nullable=False)  # public_update, internal_note, info_request, citizen_info, resolution, reopen_reason, escalation_request
    message = Column(Text, nullable=False)
    is_internal = Column(Boolean, default=False, nullable=False)
    ai_quality_flag = Column(Boolean, default=False, nullable=False)
    ai_quality_score = Column(Float, nullable=True)
    ai_quality_explanation = Column(Text, nullable=True)
    created_at = Column(DateTime, default=utcnow, nullable=False)

    complaint = relationship("Complaint", back_populates="responses")
    author = relationship("User")


class ComplaintEvidence(Base):
    __tablename__ = "complaint_evidence"

    id = Column(Integer, primary_key=True, index=True)
    complaint_id = Column(Integer, ForeignKey("complaints.id", ondelete="CASCADE"), nullable=False, index=True)
    uploaded_by_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    evidence_stage = Column(String(30), nullable=False, default="submission")  # submission, investigation, resolution, reopen
    original_filename = Column(String(255), nullable=False)
    stored_filename = Column(String(255), nullable=False)
    content_type = Column(String(120), nullable=True)
    file_size_bytes = Column(Integer, nullable=False)
    description = Column(String(300), nullable=True)
    created_at = Column(DateTime, default=utcnow, nullable=False)

    complaint = relationship("Complaint", back_populates="evidence_files")
    uploaded_by = relationship("User")


class DuplicateMatch(Base):
    __tablename__ = "duplicate_matches"

    id = Column(Integer, primary_key=True, index=True)
    source_complaint_id = Column(Integer, ForeignKey("complaints.id", ondelete="CASCADE"), nullable=False, index=True)
    matched_complaint_id = Column(Integer, ForeignKey("complaints.id", ondelete="CASCADE"), nullable=False, index=True)
    similarity_score = Column(Float, nullable=False)
    same_region = Column(Boolean, default=False, nullable=False)
    same_category = Column(Boolean, default=False, nullable=False)
    match_method = Column(String(60), nullable=False, default="semantic_cosine")
    review_status = Column(String(30), default="pending", nullable=False)  # pending, confirmed_cluster, dismissed
    reviewed_by_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    reviewed_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, default=utcnow, nullable=False)

    source_complaint = relationship("Complaint", foreign_keys=[source_complaint_id])
    matched_complaint = relationship("Complaint", foreign_keys=[matched_complaint_id])

    __table_args__ = (
        UniqueConstraint("source_complaint_id", "matched_complaint_id", name="uq_duplicate_pair"),
    )


class DuplicateAttempt(Base):
    __tablename__ = "duplicate_attempts"

    id = Column(Integer, primary_key=True, index=True)
    citizen_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    original_complaint_id = Column(Integer, ForeignKey("complaints.id", ondelete="CASCADE"), nullable=False, index=True)
    attempted_title = Column(String(200), nullable=True)
    attempted_description = Column(Text, nullable=False)
    similarity_score = Column(Float, nullable=True)
    location_text = Column(String(300), nullable=True)
    latitude = Column(Float, nullable=True)
    longitude = Column(Float, nullable=True)
    created_at = Column(DateTime, default=utcnow, nullable=False)

    citizen = relationship("User")
    original_complaint = relationship("Complaint")


class CitizenVerification(Base):
    __tablename__ = "citizen_verifications"

    id = Column(Integer, primary_key=True, index=True)
    complaint_id = Column(Integer, ForeignKey("complaints.id", ondelete="CASCADE"), nullable=False, index=True)
    citizen_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    is_resolved = Column(Boolean, nullable=False)
    satisfaction_rating = Column(Integer, nullable=True)  # 1-5
    feedback_comment = Column(Text, nullable=True)
    reopen_reason = Column(Text, nullable=True)
    created_at = Column(DateTime, default=utcnow, nullable=False)

    complaint = relationship("Complaint", back_populates="verifications")
    citizen = relationship("User")


class Notification(Base):
    __tablename__ = "notifications"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    complaint_id = Column(Integer, ForeignKey("complaints.id", ondelete="SET NULL"), nullable=True)
    notification_type = Column(String(50), nullable=False)
    title = Column(String(200), nullable=False)
    message = Column(Text, nullable=False)
    is_read = Column(Boolean, default=False, nullable=False, index=True)
    link_url = Column(String(300), nullable=True)
    created_at = Column(DateTime, default=utcnow, nullable=False, index=True)

    user = relationship("User", back_populates="notifications")


class AuditLog(Base):
    __tablename__ = "audit_logs"

    id = Column(Integer, primary_key=True, index=True)
    actor_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True)
    actor_role = Column(String(30), nullable=True)
    actor_email = Column(String(255), nullable=True)
    action = Column(String(100), nullable=False, index=True)
    entity_type = Column(String(60), nullable=False)
    entity_id = Column(String(60), nullable=True)
    details_json = Column(Text, nullable=True)
    ip_address = Column(String(60), nullable=True)
    created_at = Column(DateTime, default=utcnow, nullable=False, index=True)

    actor = relationship("User")


class AIReviewQueue(Base):
    __tablename__ = "ai_review_queue"

    id = Column(Integer, primary_key=True, index=True)
    complaint_id = Column(Integer, ForeignKey("complaints.id", ondelete="CASCADE"), nullable=False, index=True)
    review_reason = Column(String(80), nullable=False)  # low_confidence, uncertain_routing, resolution_quality_flag, duplicate_cluster, fallback_mode
    details = Column(Text, nullable=True)
    status = Column(String(30), default="open", nullable=False, index=True)  # open, resolved, dismissed
    resolved_by_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    resolution_notes = Column(Text, nullable=True)
    resolved_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, default=utcnow, nullable=False)

    complaint = relationship("Complaint", back_populates="review_items")
    resolved_by = relationship("User")


class DepartmentTransfer(Base):
    __tablename__ = "department_transfers"

    id = Column(Integer, primary_key=True, index=True)
    complaint_id = Column(Integer, ForeignKey("complaints.id", ondelete="CASCADE"), nullable=False, index=True)
    original_department_id = Column(Integer, ForeignKey("departments.id", ondelete="SET NULL"), nullable=True)
    recommended_department_id = Column(Integer, ForeignKey("departments.id", ondelete="SET NULL"), nullable=True)
    final_department_id = Column(Integer, ForeignKey("departments.id", ondelete="SET NULL"), nullable=True)
    reason = Column(Text, nullable=False)
    transfer_status = Column(String(30), default="pending", nullable=False, index=True)  # pending, approved, rejected, direct_reassigned
    requested_by_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    approved_by_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    decision_notes = Column(Text, nullable=True)
    decided_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, default=utcnow, nullable=False)

    complaint = relationship("Complaint")
    original_department = relationship("Department", foreign_keys=[original_department_id])
    recommended_department = relationship("Department", foreign_keys=[recommended_department_id])
    final_department = relationship("Department", foreign_keys=[final_department_id])
    requested_by = relationship("User", foreign_keys=[requested_by_id])
    approved_by = relationship("User", foreign_keys=[approved_by_id])


class SystemSetting(Base):
    __tablename__ = "system_settings"

    id = Column(Integer, primary_key=True, index=True)
    key = Column(String(100), unique=True, index=True, nullable=False)
    value = Column(Text, nullable=False)
    description = Column(String(255), nullable=True)
    updated_by_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    updated_at = Column(DateTime, default=utcnow, onupdate=utcnow, nullable=False)


class EmailVerificationOTP(Base):
    __tablename__ = "email_verification_otps"

    id = Column(Integer, primary_key=True, index=True)
    email = Column(String(255), index=True, nullable=False)
    purpose = Column(String(40), index=True, nullable=False, default="registration")  # registration, password_reset
    otp_hash = Column(String(128), nullable=False)
    link_token_hash = Column(String(128), index=True, nullable=True)
    expires_at = Column(DateTime, nullable=False)
    attempts = Column(Integer, default=0, nullable=False)
    max_attempts = Column(Integer, default=5, nullable=False)
    resend_count = Column(Integer, default=0, nullable=False)
    last_sent_at = Column(DateTime, default=utcnow, nullable=False)
    verified_at = Column(DateTime, nullable=True)
    consumed_at = Column(DateTime, nullable=True)
    ip_address = Column(String(60), nullable=True)
    created_at = Column(DateTime, default=utcnow, nullable=False)
