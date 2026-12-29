from datetime import datetime
from typing import Any, List, Optional
from pydantic import BaseModel, Field, field_validator
from backend.validators import validate_email_address, validate_gmail_address, validate_indian_mobile, validate_person_name


# --- Auth & User Schemas ---

class LoginOtpSendRequest(BaseModel):
    email: str = Field(..., min_length=5, max_length=255)

    @field_validator("email")
    @classmethod
    def check_login_email(cls, v: str) -> str:
        return validate_email_address(v, allow_none=False)


class LoginOtpVerifyRequest(BaseModel):
    email: str = Field(..., min_length=5, max_length=255)
    otp: str = Field(..., min_length=6, max_length=6)

    @field_validator("email")
    @classmethod
    def check_login_email(cls, v: str) -> str:
        return validate_email_address(v, allow_none=False)

    @field_validator("otp")
    @classmethod
    def check_login_otp(cls, v: str) -> str:
        cleaned = v.strip()
        if not cleaned.isdigit() or len(cleaned) != 6:
            raise ValueError("Incorrect verification code.")
        return cleaned


class ForgotPasswordRequest(BaseModel):
    email: str = Field(..., min_length=5, max_length=255)

    @field_validator("email")
    @classmethod
    def check_email(cls, v: str) -> str:
        return validate_email_address(v, allow_none=False)


class ResetPasswordRequest(BaseModel):
    email: str = Field(..., min_length=5, max_length=255)
    otp: str = Field(..., min_length=6, max_length=6)
    new_password: str = Field(..., min_length=8, max_length=128)
    confirm_password: str = Field(..., min_length=8, max_length=128)

    @field_validator("email")
    @classmethod
    def check_email(cls, v: str) -> str:
        return validate_email_address(v, allow_none=False)

    @field_validator("confirm_password")
    @classmethod
    def check_match(cls, v: str, info) -> str:
        if "new_password" in info.data and v != info.data["new_password"]:
            raise ValueError("Passwords do not match.")
        return v


class RegisterRequest(BaseModel):
    full_name: str = Field(..., min_length=1, max_length=150)
    email: str = Field(..., min_length=5, max_length=255)
    email_verification_token: Optional[str] = Field(default=None, max_length=512)
    mobile: Optional[str] = Field(default=None, max_length=20)
    password: str = Field(..., min_length=8, max_length=128)
    confirm_password: str = Field(..., min_length=8, max_length=128)
    country: Optional[str] = Field(default="India", max_length=80)
    region_id: Optional[int] = None
    state_name: Optional[str] = Field(default=None, max_length=120)
    district_id: Optional[int] = None
    district_code: Optional[str] = Field(default=None, max_length=60)
    district_name: Optional[str] = Field(default=None, max_length=120)
    mandal_id: Optional[int] = None
    mandal_code: Optional[str] = Field(default=None, max_length=60)
    mandal_name: Optional[str] = Field(default=None, max_length=120)
    village_id: Optional[int] = None
    village_code: Optional[str] = Field(default=None, max_length=60)
    village_name: Optional[str] = Field(default=None, max_length=150)
    address: Optional[str] = Field(default=None, max_length=500)
    ward_number: Optional[str] = Field(default=None, max_length=50)
    pincode: Optional[str] = Field(default=None, max_length=12)
    preferred_language: str = Field(default="en", max_length=20)
    consent_accepted: bool = Field(...)

    @field_validator("full_name")
    @classmethod
    def check_full_name(cls, v: str) -> str:
        return validate_person_name(v)

    @field_validator("mobile")
    @classmethod
    def validate_mobile(cls, v: Optional[str]) -> Optional[str]:
        return validate_indian_mobile(v, allow_none=False)

    @field_validator("email")
    @classmethod
    def validate_email(cls, v: str) -> str:
        return validate_email_address(v, allow_none=False)

    @field_validator("confirm_password")
    @classmethod
    def passwords_match(cls, v: str, info) -> str:
        if "password" in info.data and v != info.data["password"]:
            raise ValueError("Passwords do not match.")
        return v

    @field_validator("consent_accepted")
    @classmethod
    def must_accept_consent(cls, v: bool) -> bool:
        if not v:
            raise ValueError("You must accept the privacy and demo-platform consent notice.")
        return v


class LoginRequest(BaseModel):
    identifier: str = Field(..., min_length=3, max_length=255)  # email or mobile
    password: str = Field(..., min_length=1, max_length=128)


class ProfileUpdateRequest(BaseModel):
    full_name: Optional[str] = Field(default=None, max_length=150)
    mobile: Optional[str] = Field(default=None, max_length=20)
    preferred_language: Optional[str] = Field(default=None, max_length=20)
    region_id: Optional[int] = None
    state_name: Optional[str] = Field(default=None, max_length=120)
    district_id: Optional[int] = None
    district_code: Optional[str] = Field(default=None, max_length=60)
    district_name: Optional[str] = Field(default=None, max_length=120)
    mandal_id: Optional[int] = None
    mandal_code: Optional[str] = Field(default=None, max_length=60)
    mandal_name: Optional[str] = Field(default=None, max_length=120)
    village_id: Optional[int] = None
    village_code: Optional[str] = Field(default=None, max_length=60)
    village_name: Optional[str] = Field(default=None, max_length=150)
    address: Optional[str] = Field(default=None, max_length=500)
    ward_number: Optional[str] = Field(default=None, max_length=50)
    pincode: Optional[str] = Field(default=None, max_length=12)
    designation: Optional[str] = Field(default=None, max_length=120)
    is_available: Optional[bool] = None

    @field_validator("full_name")
    @classmethod
    def check_profile_full_name(cls, v: Optional[str]) -> Optional[str]:
        return validate_person_name(v, allow_none=True)

    @field_validator("mobile")
    @classmethod
    def check_profile_mobile(cls, v: Optional[str]) -> Optional[str]:
        return validate_indian_mobile(v, allow_none=True)


class PasswordChangeRequest(BaseModel):
    current_password: str
    new_password: str = Field(..., min_length=8, max_length=128)
    confirm_password: str = Field(..., min_length=8, max_length=128)

    @field_validator("confirm_password")
    @classmethod
    def check_match(cls, v: str, info) -> str:
        if "new_password" in info.data and v != info.data["new_password"]:
            raise ValueError("New passwords do not match.")
        return v


# --- Complaint Schemas ---

class ComplaintCreateRequest(BaseModel):
    title: Optional[str] = Field(default=None, max_length=200)
    description: str = Field(..., min_length=10, max_length=5000)
    declared_language: Optional[str] = Field(default="auto", max_length=20)
    region_id: Optional[int] = None
    state_name: Optional[str] = Field(default=None, max_length=120)
    district_id: Optional[int] = None
    district_code: Optional[str] = Field(default=None, max_length=60)
    district_name: Optional[str] = Field(default=None, max_length=120)
    mandal_id: Optional[int] = None
    mandal_code: Optional[str] = Field(default=None, max_length=60)
    mandal_name: Optional[str] = Field(default=None, max_length=120)
    village_id: Optional[int] = None
    village_code: Optional[str] = Field(default=None, max_length=60)
    village_name: Optional[str] = Field(default=None, max_length=150)
    department_id: Optional[int] = None  # optional citizen hint; backend still classifies automatically
    contact_phone: Optional[str] = Field(default=None, max_length=25)
    contact_email: Optional[str] = Field(default=None, max_length=255)
    location_text: Optional[str] = Field(default=None, max_length=300)
    landmark: Optional[str] = Field(default=None, max_length=200)
    latitude: Optional[float] = Field(default=None, ge=-90, le=90)
    longitude: Optional[float] = Field(default=None, ge=-180, le=180)
    affected_people_estimate: Optional[int] = Field(default=None, ge=1, le=1000000)
    issue_duration_days: Optional[int] = Field(default=None, ge=0, le=3650)
    allow_duplicate: bool = False


class ComplaintUpdateRequest(BaseModel):
    title: Optional[str] = Field(default=None, max_length=200)
    description: str = Field(..., min_length=10, max_length=5000)
    declared_language: Optional[str] = Field(default="auto", max_length=20)
    village_name: Optional[str] = Field(default=None, max_length=150)
    location_text: Optional[str] = Field(default=None, max_length=300)
    state_name: Optional[str] = Field(default=None, max_length=120)
    district_name: Optional[str] = Field(default=None, max_length=120)
    mandal_name: Optional[str] = Field(default=None, max_length=120)
    latitude: Optional[float] = Field(default=None, ge=-90, le=90)
    longitude: Optional[float] = Field(default=None, ge=-180, le=180)
    contact_phone: Optional[str] = Field(default=None, max_length=25)


class ReassignDepartmentRequest(BaseModel):
    target_department_id: Optional[int] = None  # None => send to admin verification queue
    reason: str = Field(..., min_length=3, max_length=1000)
    send_for_admin_verification: bool = False


class StatusUpdateRequest(BaseModel):
    status: str = Field(..., max_length=50)
    note: str = Field(..., min_length=3, max_length=2000)
    is_public: bool = True
    priority: Optional[str] = None


class NoteCreateRequest(BaseModel):
    message: str = Field(..., min_length=2, max_length=3000)
    response_type: str = Field(default="internal_note", max_length=40)
    is_internal: bool = True


class ResolutionSubmitRequest(BaseModel):
    explanation: str = Field(..., min_length=10, max_length=4000)
    action_taken: Optional[str] = Field(default=None, max_length=1000)
    work_completed: Optional[str] = Field(default=None, max_length=2000)
    resolution_date: Optional[str] = None
    remarks: Optional[str] = Field(default=None, max_length=2000)
    preventive_steps: Optional[str] = Field(default=None, max_length=1000)


class EmployeeWorkSubmitRequest(BaseModel):
    completion_description: str = Field(..., min_length=5, max_length=4000)
    remarks: Optional[str] = Field(default=None, max_length=2000)
    employee_id: Optional[int] = None


class OfficerApprovalDecisionRequest(BaseModel):
    reason: Optional[str] = Field(default=None, max_length=2000)
    resolution_record_id: Optional[int] = None


class TransferRecommendRequest(BaseModel):
    recommended_department_id: int
    reason: str = Field(..., min_length=3, max_length=2000)


class TransferDecisionRequest(BaseModel):
    decision: str = Field(..., max_length=20)  # approve, reject
    final_department_id: Optional[int] = None
    decision_notes: Optional[str] = Field(default=None, max_length=1000)


class CitizenVerificationRequest(BaseModel):
    is_resolved: bool
    satisfaction_rating: Optional[int] = Field(default=None, ge=1, le=5)
    feedback_comment: Optional[str] = Field(default=None, max_length=2000)
    reopen_reason: Optional[str] = Field(default=None, max_length=2000)


class CitizenAdditionalInfoRequest(BaseModel):
    message: str = Field(..., min_length=3, max_length=3000)


class EscalationRecommendRequest(BaseModel):
    reason: str = Field(..., min_length=5, max_length=2000)
    recommended_department_id: Optional[int] = None
    request_type: str = Field(default="escalation", max_length=30)  # escalation or transfer


class AdminTransferRequest(BaseModel):
    department_id: Optional[int] = None
    region_id: Optional[int] = None
    officer_id: Optional[int] = None
    category_id: Optional[int] = None
    priority: Optional[str] = None
    reason: str = Field(..., min_length=5, max_length=2000)
    assignment_type: str = Field(default="transfer", max_length=40)  # admin_assign, transfer, escalation


# --- Admin Management Schemas ---

class DepartmentCreateRequest(BaseModel):
    code: str = Field(..., min_length=2, max_length=30)
    name: str = Field(..., min_length=2, max_length=150)
    description: Optional[str] = None
    contact_email: Optional[str] = None
    contact_phone: Optional[str] = None
    sla_days: int = Field(default=7, ge=1, le=180)
    is_active: bool = True


class DepartmentUpdateRequest(BaseModel):
    name: Optional[str] = None
    description: Optional[str] = None
    contact_email: Optional[str] = None
    contact_phone: Optional[str] = None
    sla_days: Optional[int] = Field(default=None, ge=1, le=180)
    is_active: Optional[bool] = None


class RegionCreateRequest(BaseModel):
    code: str = Field(..., min_length=2, max_length=30)
    name: str = Field(..., min_length=2, max_length=150)
    district: Optional[str] = None
    state: Optional[str] = None
    zone: Optional[str] = None
    center_lat: Optional[float] = Field(default=None, ge=-90, le=90)
    center_lng: Optional[float] = Field(default=None, ge=-180, le=180)
    is_active: bool = True


class RegionUpdateRequest(BaseModel):
    name: Optional[str] = None
    district: Optional[str] = None
    state: Optional[str] = None
    zone: Optional[str] = None
    center_lat: Optional[float] = Field(default=None, ge=-90, le=90)
    center_lng: Optional[float] = Field(default=None, ge=-180, le=180)
    is_active: Optional[bool] = None


class CategoryCreateRequest(BaseModel):
    code: str = Field(..., min_length=2, max_length=40)
    name: str = Field(..., min_length=2, max_length=120)
    description: Optional[str] = None
    semantic_examples: Optional[List[str]] = None
    default_priority: str = Field(default="Medium")
    department_id: Optional[int] = None
    sla_days: int = Field(default=7, ge=1, le=180)
    is_active: bool = True


class CategoryUpdateRequest(BaseModel):
    name: Optional[str] = None
    description: Optional[str] = None
    semantic_examples: Optional[List[str]] = None
    default_priority: Optional[str] = None
    department_id: Optional[int] = None
    sla_days: Optional[int] = Field(default=None, ge=1, le=180)
    is_active: Optional[bool] = None


class OfficerCreateRequest(BaseModel):
    full_name: str = Field(..., min_length=1, max_length=150)
    email: str = Field(..., min_length=5, max_length=255)
    mobile: Optional[str] = None
    password: str = Field(..., min_length=8, max_length=128)
    employee_code: str = Field(..., min_length=2, max_length=50)
    designation: str = Field(default="Regional Grievance Officer", max_length=120)
    department_id: int
    region_id: int
    max_active_complaints: int = Field(default=50, ge=1, le=500)

    @field_validator("full_name")
    @classmethod
    def check_officer_full_name(cls, v: str) -> str:
        return validate_person_name(v)

    @field_validator("email")
    @classmethod
    def check_officer_email(cls, v: str) -> str:
        return validate_email_address(v, allow_none=False)

    @field_validator("mobile")
    @classmethod
    def check_officer_mobile(cls, v: Optional[str]) -> Optional[str]:
        return validate_indian_mobile(v, allow_none=True)


class OfficerUpdateRequest(BaseModel):
    full_name: Optional[str] = Field(default=None, max_length=150)
    mobile: Optional[str] = None
    designation: Optional[str] = None
    department_id: Optional[int] = None
    region_id: Optional[int] = None
    is_available: Optional[bool] = None
    is_active: Optional[bool] = None
    max_active_complaints: Optional[int] = Field(default=None, ge=1, le=500)

    @field_validator("full_name")
    @classmethod
    def check_officer_update_name(cls, v: Optional[str]) -> Optional[str]:
        return validate_person_name(v, allow_none=True)

    @field_validator("mobile")
    @classmethod
    def check_officer_update_mobile(cls, v: Optional[str]) -> Optional[str]:
        return validate_indian_mobile(v, allow_none=True)


class UserStatusUpdateRequest(BaseModel):
    is_active: bool


class AIReviewResolveRequest(BaseModel):
    status: str = Field(default="resolved")  # resolved, dismissed
    category_id: Optional[int] = None
    department_id: Optional[int] = None
    officer_id: Optional[int] = None
    priority: Optional[str] = None
    resolution_notes: str = Field(..., min_length=3, max_length=2000)


class DuplicateReviewRequest(BaseModel):
    review_status: str = Field(...)  # confirmed_cluster, dismissed


class SettingsUpdateRequest(BaseModel):
    settings: dict[str, Any]


# --- Department Employee & Officer Workflow Schemas ---

class EmployeeCreateRequest(BaseModel):
    full_name: str = Field(..., min_length=1, max_length=150)
    employee_code: str = Field(..., min_length=2, max_length=50)
    designation: str = Field(default="Field Engineer", max_length=120)
    email: Optional[str] = None
    mobile: Optional[str] = None
    department_id: Optional[int] = None
    region_id: Optional[int] = None
    district_id: Optional[int] = None

    @field_validator("full_name")
    @classmethod
    def check_emp_full_name(cls, v: str) -> str:
        return validate_person_name(v)

    @field_validator("email")
    @classmethod
    def check_emp_email(cls, v: Optional[str]) -> Optional[str]:
        return validate_email_address(v, allow_none=True)

    @field_validator("mobile")
    @classmethod
    def check_emp_mobile(cls, v: Optional[str]) -> Optional[str]:
        return validate_indian_mobile(v, allow_none=True)


class EmployeeUpdateRequest(BaseModel):
    full_name: Optional[str] = Field(default=None, max_length=150)
    designation: Optional[str] = None
    email: Optional[str] = None
    mobile: Optional[str] = None
    department_id: Optional[int] = None
    region_id: Optional[int] = None
    is_available: Optional[bool] = None
    is_active: Optional[bool] = None

    @field_validator("full_name")
    @classmethod
    def check_emp_update_name(cls, v: Optional[str]) -> Optional[str]:
        return validate_person_name(v, allow_none=True)

    @field_validator("email")
    @classmethod
    def check_emp_update_email(cls, v: Optional[str]) -> Optional[str]:
        return validate_email_address(v, allow_none=True)

    @field_validator("mobile")
    @classmethod
    def check_emp_update_mobile(cls, v: Optional[str]) -> Optional[str]:
        return validate_indian_mobile(v, allow_none=True)


class AssignEmployeeRequest(BaseModel):
    employee_id: int
    instructions: Optional[str] = Field(default=None, max_length=2000)
    estimated_resolution_date: Optional[str] = None  # ISO date string YYYY-MM-DD
    priority: Optional[str] = None


class EmployeeProgressUpdateRequest(BaseModel):
    employee_status: str = Field(..., max_length=40)  # Assigned, Working, Completed, Pending Verification
    work_notes: str = Field(..., min_length=3, max_length=2000)
    mark_complaint_in_progress: bool = True


class OfficerComplaintDetailsUpdateRequest(BaseModel):
    estimated_resolution_date: Optional[str] = None
    delay_reason: Optional[str] = Field(default=None, max_length=1000)
    priority: Optional[str] = None
    official_remark: Optional[str] = Field(default=None, max_length=2000)
    is_public: bool = True


class DistrictCreateRequest(BaseModel):
    code: str = Field(..., min_length=2, max_length=30)
    name: str = Field(..., min_length=2, max_length=120)
    state: str = Field(default="Andhra Pradesh", max_length=120)
    region_id: Optional[int] = None


class MandalCreateRequest(BaseModel):
    district_id: int
    name: str = Field(..., min_length=2, max_length=120)
    code: Optional[str] = None


class VillageCreateRequest(BaseModel):
    mandal_id: int
    name: str = Field(..., min_length=2, max_length=150)
    pincode: Optional[str] = None
