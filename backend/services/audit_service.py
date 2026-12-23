import json
from typing import Any, Optional
from sqlalchemy.orm import Session
from backend.models import AuditLog, User


def log_audit(
    db: Session,
    action: str,
    entity_type: str,
    entity_id: Optional[Any] = None,
    actor: Optional[User] = None,
    details: Optional[dict] = None,
    ip_address: Optional[str] = None,
) -> AuditLog:
    entry = AuditLog(
        actor_id=actor.id if actor else None,
        actor_role=actor.role if actor else "system",
        actor_email=actor.email if actor else "system",
        action=action,
        entity_type=entity_type,
        entity_id=str(entity_id) if entity_id is not None else None,
        details_json=json.dumps(details, ensure_ascii=False, default=str) if details else None,
        ip_address=ip_address,
    )
    db.add(entry)
    return entry
