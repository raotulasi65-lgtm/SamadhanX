from typing import Optional
from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from sqlalchemy import or_
from sqlalchemy.orm import Session

from backend.auth import create_access_token, get_current_user, hash_password, verify_password
from backend.database import get_db
from backend.models import CitizenProfile, District, Mandal, Region, User, Village, utcnow
from backend.routers.serializers import serialize_user
from backend.schemas import LoginRequest, PasswordChangeRequest, ProfileUpdateRequest, RegisterRequest
from backend.services.audit_service import log_audit
from backend.services.notification_service import create_notification
from backend.validators import try_normalize_mobile_for_login

router = APIRouter(prefix="/api/auth", tags=["Authentication"])


def _resolve_citizen_location(
    db: Session,
    *,
    region_id: Optional[int],
    state_name: Optional[str],
    district_id: Optional[int],
    mandal_id: Optional[int],
    village_id: Optional[int],
    pincode: Optional[str],
    require_location: bool = True,
):
    """Validate and resolve hierarchical citizen primary region fields."""
    resolved_state = state_name.strip() if state_name and state_name.strip() else None
    resolved_region_id = region_id
    resolved_pincode = pincode.strip() if pincode and pincode.strip() else None

    if district_id is not None:
        dist = db.query(District).filter(District.id == district_id, District.is_active == True).first()
        if not dist:
            raise HTTPException(status_code=400, detail="Selected district is invalid or inactive.")
        if resolved_state and dist.state and dist.state.lower() != resolved_state.lower():
            raise HTTPException(status_code=400, detail="Selected district does not belong to the chosen state.")
        resolved_state = dist.state
        if not resolved_region_id and dist.region_id:
            resolved_region_id = dist.region_id

    if mandal_id is not None:
        mandal = db.query(Mandal).filter(Mandal.id == mandal_id, Mandal.is_active == True).first()
        if not mandal:
            raise HTTPException(status_code=400, detail="Selected mandal/municipality is invalid or inactive.")
        if district_id is not None and mandal.district_id != district_id:
            raise HTTPException(status_code=400, detail="Selected mandal/municipality does not belong to the chosen district.")

    if village_id is not None:
        village = db.query(Village).filter(Village.id == village_id, Village.is_active == True).first()
        if not village:
            raise HTTPException(status_code=400, detail="Selected village/locality is invalid or inactive.")
        if mandal_id is not None and village.mandal_id != mandal_id:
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
        raise HTTPException(status_code=400, detail="Please select your Primary Region (State and District).")

    return {
        "region_id": resolved_region_id,
        "state_name": resolved_state,
        "district_id": district_id,
        "mandal_id": mandal_id,
        "village_id": village_id,
        "pincode": resolved_pincode,
    }


@router.post("/register", status_code=status.HTTP_201_CREATED)
def register_citizen(payload: RegisterRequest, request: Request, response: Response, db: Session = Depends(get_db)):
    existing_email = db.query(User).filter(User.email == payload.email).first()
    if existing_email:
        raise HTTPException(
            status_code=400,
            detail="This email address is already registered. Please sign in or use a different email.",
        )

    clean_mobile = payload.mobile
    if clean_mobile:
        existing_mobile = db.query(User).filter(User.mobile == clean_mobile).first()
        if existing_mobile:
            raise HTTPException(
                status_code=400,
                detail="This mobile number is already registered. Please sign in or use a different number.",
            )

    loc = _resolve_citizen_location(
        db,
        region_id=payload.region_id,
        state_name=payload.state_name,
        district_id=payload.district_id,
        mandal_id=payload.mandal_id,
        village_id=payload.village_id,
        pincode=payload.pincode,
        require_location=True,
    )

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
            for v in (payload.region_id, payload.state_name, payload.district_id, payload.mandal_id, payload.village_id)
        ):
            loc = _resolve_citizen_location(
                db,
                region_id=payload.region_id,
                state_name=payload.state_name,
                district_id=payload.district_id,
                mandal_id=payload.mandal_id,
                village_id=payload.village_id,
                pincode=payload.pincode,
                require_location=False,
            )
            if loc["region_id"] is not None:
                cp.region_id = loc["region_id"]
            if loc["state_name"] is not None:
                cp.state_name = loc["state_name"]
            if payload.district_id is not None:
                cp.district_id = loc["district_id"]
                cp.mandal_id = loc["mandal_id"]
                cp.village_id = loc["village_id"]
            elif payload.mandal_id is not None:
                cp.mandal_id = loc["mandal_id"]
                cp.village_id = loc["village_id"]
            elif payload.village_id is not None:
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
