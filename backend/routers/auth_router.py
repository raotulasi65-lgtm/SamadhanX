from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from sqlalchemy import or_
from sqlalchemy.orm import Session

from backend.auth import create_access_token, get_current_user, hash_password, verify_password
from backend.database import get_db
from backend.models import CitizenProfile, Region, User, utcnow
from backend.routers.serializers import serialize_user
from backend.schemas import LoginRequest, PasswordChangeRequest, ProfileUpdateRequest, RegisterRequest
from backend.services.audit_service import log_audit
from backend.services.notification_service import create_notification

router = APIRouter(prefix="/api/auth", tags=["Authentication"])


@router.post("/register", status_code=status.HTTP_201_CREATED)
def register_citizen(payload: RegisterRequest, request: Request, response: Response, db: Session = Depends(get_db)):
    existing_email = db.query(User).filter(User.email == payload.email).first()
    if existing_email:
        raise HTTPException(status_code=400, detail="An account with this email address already exists.")

    clean_mobile = payload.mobile.strip() if payload.mobile and payload.mobile.strip() else None
    if clean_mobile:
        existing_mobile = db.query(User).filter(User.mobile == clean_mobile).first()
        if existing_mobile:
            raise HTTPException(status_code=400, detail="An account with this mobile number already exists.")

    if payload.region_id is not None:
        reg = db.query(Region).filter(Region.id == payload.region_id, Region.is_active == True).first()
        if not reg:
            raise HTTPException(status_code=400, detail="Selected region is invalid.")

    user = User(
        email=payload.email,
        mobile=clean_mobile,
        full_name=payload.full_name.strip(),
        password_hash=hash_password(payload.password),
        role="citizen",  # Self-registration is strictly citizen role only
        is_active=True,
        preferred_language=payload.preferred_language or "en",
        consent_accepted=True,
        consent_accepted_at=utcnow(),
        last_login_at=utcnow(),
    )
    db.add(user)
    db.flush()

    profile = CitizenProfile(
        user_id=user.id,
        region_id=payload.region_id,
        address=payload.address.strip() if payload.address else None,
        ward_number=payload.ward_number.strip() if payload.ward_number else None,
        pincode=payload.pincode.strip() if payload.pincode else None,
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
        details={"role": "citizen", "region_id": payload.region_id},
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


@router.post("/login")
def login(payload: LoginRequest, request: Request, response: Response, db: Session = Depends(get_db)):
    ident = payload.identifier.strip().lower()
    user = (
        db.query(User)
        .filter(or_(User.email == ident, User.mobile == payload.identifier.strip()))
        .first()
    )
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
    if payload.full_name:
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
        if payload.region_id is not None:
            reg = db.query(Region).filter(Region.id == payload.region_id, Region.is_active == True).first()
            if not reg:
                raise HTTPException(status_code=400, detail="Invalid region.")
            cp.region_id = payload.region_id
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
