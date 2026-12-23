from typing import Optional
from sqlalchemy.orm import Session
from backend.models import Notification, User
from backend.services.translation_service import format_localized_notification


def create_notification(
    db: Session,
    user_id: int,
    notification_type: str,
    title: str,
    message: str,
    complaint_id: Optional[int] = None,
    link_url: Optional[str] = None,
) -> Notification:
    notif = Notification(
        user_id=user_id,
        complaint_id=complaint_id,
        notification_type=notification_type,
        title=title,
        message=message,
        link_url=link_url,
    )
    db.add(notif)
    return notif


def create_localized_notification(
    db: Session,
    user: User,
    notification_type: str,
    fallback_title: str,
    fallback_message: str,
    complaint_id: Optional[int] = None,
    link_url: Optional[str] = None,
    **template_vars,
) -> Notification:
    lang = (user.preferred_language or "en").lower()
    localized = format_localized_notification(notification_type, lang, **template_vars)
    if localized:
        title, message = localized
    else:
        title, message = fallback_title, fallback_message
    return create_notification(
        db,
        user_id=user.id,
        notification_type=notification_type,
        title=title,
        message=message,
        complaint_id=complaint_id,
        link_url=link_url,
    )


def notify_admins(
    db: Session,
    notification_type: str,
    title: str,
    message: str,
    complaint_id: Optional[int] = None,
    link_url: Optional[str] = None,
) -> None:
    admins = db.query(User).filter(User.role == "admin", User.is_active == True).all()
    for admin in admins:
        create_notification(
            db,
            user_id=admin.id,
            notification_type=notification_type,
            title=title,
            message=message,
            complaint_id=complaint_id,
            link_url=link_url,
        )
