from datetime import datetime, timedelta, timezone
import hashlib
import hmac
import secrets
from typing import Optional
import jwt
from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from fastapi.responses import HTMLResponse
from sqlalchemy import or_
from sqlalchemy.orm import Session

from backend.auth import create_access_token, get_current_user, hash_password, verify_password
from backend.config import settings
from backend.database import get_db
from backend.models import CitizenProfile, District, EmailVerificationOTP, Mandal, Region, User, Village, utcnow
from backend.routers.serializers import serialize_user
from backend.schemas import (
    ForgotPasswordRequest,
    LoginOtpSendRequest,
    LoginOtpVerifyRequest,
    LoginRequest,
    PasswordChangeRequest,
    ProfileUpdateRequest,
    RegisterRequest,
    ResetPasswordRequest,
)
from backend.services.audit_service import log_audit
from backend.services.email_service import get_email_provider_status, send_verification_email
from backend.services.location_data_service import upsert_location_to_db
from backend.services.notification_service import create_notification
from backend.validators import try_normalize_mobile_for_login, validate_gmail_address

router = APIRouter(prefix="/api/auth", tags=["Authentication"])


def _hash_secret(value: str, salt: str) -> str:
    return hashlib.sha256(f"{settings.SECRET_KEY}:{salt}:{value}".encode("utf-8")).hexdigest()


def _create_verification_token(email: str, otp_id: int) -> str:
    now = datetime.now(timezone.utc)
    exp = now + timedelta(minutes=30)
    return jwt.encode(
        {
            "sub": email,
            "purpose": "gmail_verified",
            "otp_id": otp_id,
            "iat": int(now.timestamp()),
            "exp": int(exp.timestamp()),
        },
        settings.SECRET_KEY,
        algorithm=settings.JWT_ALGORITHM,
    )


def _decode_verification_token(token: str, expected_email: str) -> Optional[int]:
    try:
        payload = jwt.decode(token, settings.SECRET_KEY, algorithms=[settings.JWT_ALGORITHM])
    except Exception:
        return None
    if payload.get("purpose") != "gmail_verified":
        return None
    if (payload.get("sub") or "").lower() != expected_email.lower():
        return None
    return int(payload["otp_id"]) if payload.get("otp_id") else None


def _resolve_citizen_location(
    db: Session,
    *,
    region_id: Optional[int],
    state_name: Optional[str],
    district_id: Optional[int],
    district_code: Optional[str] = None,
    district_name: Optional[str] = None,
    mandal_id: Optional[int] = None,
    mandal_code: Optional[str] = None,
    mandal_name: Optional[str] = None,
    village_id: Optional[int] = None,
    village_code: Optional[str] = None,
    village_name: Optional[str] = None,
    pincode: Optional[str] = None,
    require_location: bool = True,
):
    """Validate and resolve hierarchical citizen primary region fields using LGD dataset + DB FKs."""
    resolved_state = state_name.strip() if state_name and state_name.strip() else None
    resolved_region_id = region_id
    resolved_district_id = district_id
    resolved_mandal_id = mandal_id
    resolved_village_id = village_id
    resolved_pincode = pincode.strip() if pincode and pincode.strip() else None

    # Resolve authoritative LGD codes (creates/reuses DB rows safely for FK integrity)
    if district_code or (district_name and resolved_state):
        loc_res = upsert_location_to_db(
            db,
            state_name=resolved_state,
            district_code=district_code,
            district_name=district_name,
            mandal_code=mandal_code,
            mandal_name=mandal_name,
            village_code=village_code,
            village_name=village_name,
            pincode=resolved_pincode,
        )
        if loc_res.get("district_id"):
            resolved_district_id = loc_res["district_id"]
            resolved_state = loc_res.get("state_name") or resolved_state
            resolved_region_id = resolved_region_id or loc_res.get("region_id")
            resolved_mandal_id = loc_res.get("mandal_id") or resolved_mandal_id
            resolved_village_id = loc_res.get("village_id") or resolved_village_id
            resolved_pincode = resolved_pincode or loc_res.get("pincode")
        elif require_location:
            raise HTTPException(status_code=400, detail="Selected district does not match the chosen state.")

    if resolved_district_id is not None:
        dist = db.query(District).filter(District.id == resolved_district_id, District.is_active == True).first()
        if not dist:
            raise HTTPException(status_code=400, detail="Selected district is invalid or inactive.")
        if resolved_state and dist.state and dist.state.lower() != resolved_state.lower():
            raise HTTPException(status_code=400, detail="Selected district does not belong to the chosen state.")
        resolved_state = dist.state
        if not resolved_region_id and dist.region_id:
            resolved_region_id = dist.region_id

    if resolved_mandal_id is not None:
        mandal = db.query(Mandal).filter(Mandal.id == resolved_mandal_id, Mandal.is_active == True).first()
        if not mandal:
            raise HTTPException(status_code=400, detail="Selected mandal/municipality is invalid or inactive.")
        if resolved_district_id is not None and mandal.district_id != resolved_district_id:
            raise HTTPException(status_code=400, detail="Selected mandal/municipality does not belong to the chosen district.")

    if resolved_village_id is not None:
        village = db.query(Village).filter(Village.id == resolved_village_id, Village.is_active == True).first()
        if not village:
            raise HTTPException(status_code=400, detail="Selected village/locality is invalid or inactive.")
        if resolved_mandal_id is not None and village.mandal_id != resolved_mandal_id:
            raise HTTPException(status_code=400, detail="Selected village/locality does not belong to the chosen mandal.")
        if not resolved_pincode and village.pincode:
            resolved_pincode = village.pincode

    if resolved_region_id is not None:
        reg = db.query(Region).filter(Region.id == resolved_region_id, Region.is_active == True).first()
        if not reg:
            raise HTTPException(status_code=400, detail="Selected primary region is invalid or inactive.")
        if not resolved_state and reg.state:
            resolved_state = reg.state
    elif require_location:
        if resolved_state and resolved_district_id:
            reg = db.query(Region).filter(Region.is_active == True).first()
            if reg:
                resolved_region_id = reg.id
        else:
            raise HTTPException(status_code=400, detail="Please select your State and District.")

    return {
        "region_id": resolved_region_id,
        "state_name": resolved_state,
        "district_id": resolved_district_id,
        "mandal_id": resolved_mandal_id,
        "village_id": resolved_village_id,
        "pincode": resolved_pincode,
    }


@router.post("/login/send-otp")
def send_login_otp(payload: LoginOtpSendRequest, request: Request, db: Session = Depends(get_db)):
    """Send a 6-digit OTP to an existing user's email address for OTP login."""
    email = payload.email
    user = db.query(User).filter(User.email == email).first()
    if not user:
        raise HTTPException(status_code=404, detail="No account found with this email address.")
    if not user.is_active:
        raise HTTPException(status_code=403, detail="This account has been deactivated. Contact the portal administrator.")

    provider = get_email_provider_status()
    if not provider["configured"]:
        raise HTTPException(
            status_code=503,
            detail="Email OTP login is not configured on this server. Please sign in with your password.",
        )

    now = utcnow()
    latest = (
        db.query(EmailVerificationOTP)
        .filter(
            EmailVerificationOTP.email == email,
            EmailVerificationOTP.purpose == "login",
            EmailVerificationOTP.consumed_at.is_(None),
        )
        .order_by(EmailVerificationOTP.last_sent_at.desc())
        .first()
    )
    if latest:
        elapsed = (now - latest.last_sent_at).total_seconds()
        if elapsed < settings.OTP_RESEND_COOLDOWN_SECONDS:
            wait_s = int(settings.OTP_RESEND_COOLDOWN_SECONDS - elapsed) + 1
            raise HTTPException(status_code=429, detail=f"Please wait {wait_s} seconds before requesting another OTP.")

    hour_ago = now - timedelta(hours=1)
    sent_last_hour = (
        db.query(EmailVerificationOTP)
        .filter(
            EmailVerificationOTP.email == email,
            EmailVerificationOTP.purpose == "login",
            EmailVerificationOTP.created_at >= hour_ago,
        )
        .count()
    )
    if sent_last_hour >= settings.OTP_MAX_RESENDS_PER_HOUR:
        raise HTTPException(status_code=429, detail="Too many OTP requests. Please try again later.")

    otp_code = f"{secrets.randbelow(1_000_000):06d}"
    rec = EmailVerificationOTP(
        email=email,
        purpose="login",
        otp_hash=_hash_secret(otp_code, email),
        expires_at=now + timedelta(minutes=settings.OTP_EXPIRE_MINUTES),
        attempts=0,
        max_attempts=settings.OTP_MAX_ATTEMPTS,
        resend_count=sent_last_hour + 1,
        last_sent_at=now,
        ip_address=request.client.host if request.client else None,
    )
    db.add(rec)
    db.flush()

    ok, info = send_verification_email(email, otp_code, "", purpose="login")
    if not ok:
        db.rollback()
        raise HTTPException(
            status_code=502,
            detail="Could not send the login OTP email right now. Please sign in with your password.",
        )
    db.commit()
    return {
        "message": "Login OTP sent to your email.",
        "email": email,
        "expire_minutes": settings.OTP_EXPIRE_MINUTES,
        "cooldown_seconds": settings.OTP_RESEND_COOLDOWN_SECONDS,
    }


@router.post("/login/verify-otp")
def verify_login_otp(payload: LoginOtpVerifyRequest, request: Request, response: Response, db: Session = Depends(get_db)):
    """Verify the 6-digit login OTP and sign the user in."""
    email = payload.email
    now = utcnow()
    rec = (
        db.query(EmailVerificationOTP)
        .filter(
            EmailVerificationOTP.email == email,
            EmailVerificationOTP.purpose == "login",
            EmailVerificationOTP.consumed_at.is_(None),
        )
        .order_by(EmailVerificationOTP.created_at.desc())
        .first()
    )
    if not rec or rec.expires_at < now:
        raise HTTPException(status_code=400, detail="Verification code expired.")
    if rec.attempts >= rec.max_attempts:
        raise HTTPException(status_code=429, detail="Too many incorrect attempts. Please request a new OTP.")

    if not hmac.compare_digest(rec.otp_hash, _hash_secret(payload.otp, email)):
        rec.attempts += 1
        db.commit()
        if rec.attempts >= rec.max_attempts:
            raise HTTPException(status_code=429, detail="Too many incorrect attempts. Please request a new OTP.")
        raise HTTPException(status_code=400, detail="Incorrect verification code.")

    user = db.query(User).filter(User.email == email).first()
    if not user or not user.is_active:
        raise HTTPException(status_code=403, detail="Account not found or deactivated.")

    rec.verified_at = now
    rec.consumed_at = now
    user.is_email_verified = True
    user.email_verified_at = user.email_verified_at or now
    user.last_login_at = now
    log_audit(
        db,
        action="auth.login_otp",
        entity_type="user",
        entity_id=user.id,
        actor=user,
        details={"role": user.role},
        ip_address=request.client.host if request.client else None,
    )
    db.commit()
    db.refresh(user)

    token = create_access_token(user)
    response.set_cookie(
        key="samadhanx_token",
        value=token,
        httponly=True,
        samesite="lax",
        max_age=8 * 3600,
    )
    return {"access_token": token, "token_type": "bearer", "user": serialize_user(user)}


@router.post("/register", status_code=status.HTTP_201_CREATED)
def register_citizen(payload: RegisterRequest, request: Request, response: Response, db: Session = Depends(get_db)):
    if db.query(User).filter(User.email == payload.email).first():
        raise HTTPException(
            status_code=400,
            detail="This email address is already registered. Please sign in or use a different email.",
        )

    clean_mobile = payload.mobile
    if clean_mobile:
        if db.query(User).filter(User.mobile == clean_mobile).first():
            raise HTTPException(
                status_code=400,
                detail="This mobile number is already registered. Please sign in or use a different number.",
            )

    loc = _resolve_citizen_location(
        db,
        region_id=payload.region_id,
        state_name=payload.state_name,
        district_id=payload.district_id,
        district_code=payload.district_code,
        district_name=payload.district_name,
        mandal_id=payload.mandal_id,
        mandal_code=payload.mandal_code,
        mandal_name=payload.mandal_name,
        village_id=payload.village_id,
        village_code=payload.village_code,
        village_name=payload.village_name,
        pincode=payload.pincode,
        require_location=True,
    )

    now = utcnow()
    user = User(
        email=payload.email,
        mobile=clean_mobile,
        full_name=payload.full_name.strip(),
        password_hash=hash_password(payload.password),
        role="citizen",  # Self-registration is strictly citizen role only
        is_active=True,
        is_email_verified=False,
        preferred_language=payload.preferred_language or "en",
        consent_accepted=True,
        consent_accepted_at=now,
        last_login_at=now,
    )
    db.add(user)
    db.flush()

    profile = CitizenProfile(
        user_id=user.id,
        region_id=loc["region_id"],
        state_name=loc["state_name"],
        district_id=loc["district_id"],
        mandal_id=loc["mandal_id"],
        village_id=loc["village_id"],
        address=payload.address.strip() if payload.address else None,
        ward_number=payload.ward_number.strip() if payload.ward_number else None,
        pincode=loc["pincode"],
    )
    db.add(profile)

    create_notification(
        db,
        user_id=user.id,
        notification_type="welcome",
        title="Welcome to SAMADHANX",
        message="Your citizen account is ready. You can raise complaints in Telugu, Hindi, English, or other supported languages.",
        link_url="/citizen/submit",
    )

    log_audit(
        db,
        action="auth.register",
        entity_type="user",
        entity_id=user.id,
        actor=user,
        details={
            "role": "citizen",
            "is_email_verified": False,
            "region_id": loc["region_id"],
            "district_id": loc["district_id"],
            "mandal_id": loc["mandal_id"],
            "village_id": loc["village_id"],
        },
        ip_address=request.client.host if request.client else None,
    )
    db.commit()
    db.refresh(user)

    token = create_access_token(user)
    response.set_cookie(
        key="samadhanx_token",
        value=token,
        httponly=True,
        samesite="lax",
        max_age=8 * 3600,
    )
    return {"access_token": token, "token_type": "bearer", "user": serialize_user(user)}


@router.post("/forgot-password")
def forgot_password(payload: ForgotPasswordRequest, request: Request, db: Session = Depends(get_db)):
    provider = get_email_provider_status()
    if not provider["configured"]:
        raise HTTPException(
            status_code=503,
            detail=provider.get("message") or "Email delivery is not configured on this server.",
        )

    email = payload.email
    user = db.query(User).filter(User.email == email, User.is_active == True).first()
    # Do not leak account existence; only send if user exists
    if user:
        now = utcnow()
        latest = (
            db.query(EmailVerificationOTP)
            .filter(
                EmailVerificationOTP.email == email,
                EmailVerificationOTP.purpose == "password_reset",
                EmailVerificationOTP.consumed_at.is_(None),
            )
            .order_by(EmailVerificationOTP.last_sent_at.desc())
            .first()
        )
        if latest and (now - latest.last_sent_at).total_seconds() < settings.OTP_RESEND_COOLDOWN_SECONDS:
            wait_s = int(settings.OTP_RESEND_COOLDOWN_SECONDS - (now - latest.last_sent_at).total_seconds()) + 1
            raise HTTPException(status_code=429, detail=f"Please wait {wait_s} seconds before requesting another code.")

        otp_code = f"{secrets.randbelow(1_000_000):06d}"
        rec = EmailVerificationOTP(
            email=email,
            purpose="password_reset",
            otp_hash=_hash_secret(otp_code, email),
            expires_at=now + timedelta(minutes=settings.OTP_EXPIRE_MINUTES),
            attempts=0,
            max_attempts=settings.OTP_MAX_ATTEMPTS,
            last_sent_at=now,
            ip_address=request.client.host if request.client else None,
        )
        db.add(rec)
        db.flush()
        ok, info = send_verification_email(email, otp_code, "", purpose="password_reset")
        if not ok:
            db.rollback()
            raise HTTPException(status_code=502, detail=info)
        db.commit()

    return {"message": "If an account exists for that email address, a verification code has been sent."}


@router.post("/reset-password")
def reset_password(payload: ResetPasswordRequest, db: Session = Depends(get_db)):
    email = payload.email
    now = utcnow()
    rec = (
        db.query(EmailVerificationOTP)
        .filter(
            EmailVerificationOTP.email == email,
            EmailVerificationOTP.purpose == "password_reset",
            EmailVerificationOTP.consumed_at.is_(None),
        )
        .order_by(EmailVerificationOTP.created_at.desc())
        .first()
    )
    if not rec or rec.expires_at < now:
        raise HTTPException(status_code=400, detail="Verification code expired.")
    if rec.attempts >= rec.max_attempts:
        raise HTTPException(status_code=429, detail="Too many incorrect attempts. Please request a new code.")
    if not hmac.compare_digest(rec.otp_hash, _hash_secret(payload.otp.strip(), email)):
        rec.attempts += 1
        db.commit()
        raise HTTPException(status_code=400, detail="Incorrect verification code.")

    user = db.query(User).filter(User.email == email, User.is_active == True).first()
    if not user:
        raise HTTPException(status_code=400, detail="Account not found.")
    user.password_hash = hash_password(payload.new_password)
    user.must_change_password = False
    rec.verified_at = now
    rec.consumed_at = now
    db.commit()
    return {"message": "Password reset successful. You can now sign in with your new password."}


@router.post("/login")
def login(payload: LoginRequest, request: Request, response: Response, db: Session = Depends(get_db)):
    raw_ident = payload.identifier.strip()
    ident_email = raw_ident.lower()
    norm_mobile = try_normalize_mobile_for_login(raw_ident)
    filters = [User.email == ident_email, User.mobile == raw_ident]
    if norm_mobile:
        filters.append(User.mobile == norm_mobile)
    user = db.query(User).filter(or_(*filters)).first()
    if not user or not verify_password(payload.password, user.password_hash):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email/mobile or password.",
        )
    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="This account has been deactivated. Contact the portal administrator.",
        )

    user.last_login_at = utcnow()
    log_audit(
        db,
        action="auth.login",
        entity_type="user",
        entity_id=user.id,
        actor=user,
        details={"role": user.role},
        ip_address=request.client.host if request.client else None,
    )
    db.commit()
    db.refresh(user)

    token = create_access_token(user)
    response.set_cookie(
        key="samadhanx_token",
        value=token,
        httponly=True,
        samesite="lax",
        max_age=8 * 3600,
    )
    return {"access_token": token, "token_type": "bearer", "user": serialize_user(user)}


@router.post("/logout")
def logout(response: Response):
    response.delete_cookie("samadhanx_token")
    return {"message": "Signed out successfully."}


@router.get("/me")
def get_me(current_user: User = Depends(get_current_user)):
    return serialize_user(current_user)


@router.put("/profile")
def update_profile(
    payload: ProfileUpdateRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if payload.full_name is not None:
        current_user.full_name = payload.full_name.strip()
    if payload.mobile is not None:
        clean_mobile = payload.mobile.strip() or None
        if clean_mobile:
            dup = db.query(User).filter(User.mobile == clean_mobile, User.id != current_user.id).first()
            if dup:
                raise HTTPException(status_code=400, detail="Mobile number already in use.")
        current_user.mobile = clean_mobile
    if payload.preferred_language:
        current_user.preferred_language = payload.preferred_language

    if current_user.role == "citizen":
        cp = current_user.citizen_profile
        if not cp:
            cp = CitizenProfile(user_id=current_user.id)
            db.add(cp)
        if any(
            v is not None
            for v in (
                payload.region_id, payload.state_name, payload.district_id,
                payload.district_code, payload.mandal_id, payload.mandal_code,
                payload.village_id, payload.village_code,
            )
        ):
            loc = _resolve_citizen_location(
                db,
                region_id=payload.region_id,
                state_name=payload.state_name,
                district_id=payload.district_id,
                district_code=payload.district_code,
                district_name=payload.district_name,
                mandal_id=payload.mandal_id,
                mandal_code=payload.mandal_code,
                mandal_name=payload.mandal_name,
                village_id=payload.village_id,
                village_code=payload.village_code,
                village_name=payload.village_name,
                pincode=payload.pincode,
                require_location=False,
            )
            if loc["region_id"] is not None:
                cp.region_id = loc["region_id"]
            if loc["state_name"] is not None:
                cp.state_name = loc["state_name"]
            if loc["district_id"] is not None:
                cp.district_id = loc["district_id"]
                cp.mandal_id = loc["mandal_id"]
                cp.village_id = loc["village_id"]
            elif loc["mandal_id"] is not None:
                cp.mandal_id = loc["mandal_id"]
                cp.village_id = loc["village_id"]
            elif loc["village_id"] is not None:
                cp.village_id = loc["village_id"]
            if payload.pincode is None and loc["pincode"]:
                cp.pincode = loc["pincode"]
        if payload.address is not None:
            cp.address = payload.address.strip() or None
        if payload.ward_number is not None:
            cp.ward_number = payload.ward_number.strip() or None
        if payload.pincode is not None:
            cp.pincode = payload.pincode.strip() or None
    elif current_user.role == "officer" and current_user.officer_profile:
        op = current_user.officer_profile
        if payload.is_available is not None:
            op.is_available = payload.is_available

    log_audit(
        db,
        action="auth.profile_update",
        entity_type="user",
        entity_id=current_user.id,
        actor=current_user,
        ip_address=request.client.host if request.client else None,
    )
    db.commit()
    db.refresh(current_user)
    return serialize_user(current_user)


@router.post("/change-password")
def change_password(
    payload: PasswordChangeRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if not verify_password(payload.current_password, current_user.password_hash):
        raise HTTPException(status_code=400, detail="Current password is incorrect.")
    current_user.password_hash = hash_password(payload.new_password)
    if getattr(current_user, "must_change_password", False):
        current_user.must_change_password = False
    log_audit(
        db,
        action="auth.change_password",
        entity_type="user",
        entity_id=current_user.id,
        actor=current_user,
        ip_address=request.client.host if request.client else None,
    )
    db.commit()
    return {"message": "Password updated successfully."}
