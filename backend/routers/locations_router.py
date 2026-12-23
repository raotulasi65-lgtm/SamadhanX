"""Public hierarchical location & reverse geocoding endpoints."""
import json
import math
import urllib.parse
import urllib.request
from typing import Optional
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from backend.database import get_db
from backend.models import District, Mandal, Region, Village

router = APIRouter(prefix="/api/locations", tags=["Locations"])


class ReverseGeocodeRequest(BaseModel):
    latitude: float = Field(..., ge=-90, le=90)
    longitude: float = Field(..., ge=-180, le=180)


def _haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def _match_region(db: Session, district_name: Optional[str], state_name: Optional[str], lat: float, lng: float) -> Optional[Region]:
    if district_name:
        dist = db.query(District).filter(District.name.ilike(f"%{district_name.strip()}%")).first()
        if dist and dist.region_id:
            reg = db.query(Region).filter(Region.id == dist.region_id, Region.is_active == True).first()
            if reg:
                return reg
    regions = db.query(Region).filter(Region.is_active == True).all()
    best_reg = None
    best_km = float("inf")
    for r in regions:
        if r.center_lat is not None and r.center_lng is not None:
            km = _haversine_km(lat, lng, r.center_lat, r.center_lng)
            if km < best_km:
                best_km = km
                best_reg = r
    return best_reg or (regions[0] if regions else None)


@router.post("/reverse-geocode")
def reverse_geocode(payload: ReverseGeocodeRequest, db: Session = Depends(get_db)):
    """
    Reverse geocodes citizen-consented coordinates into locality/village/mandal/district/state.
    Falls back cleanly to nearest configured region if external geocoder is unreachable.
    """
    lat, lng = payload.latitude, payload.longitude
    locality = None
    village = None
    mandal = None
    district = None
    state = None
    provider = "nominatim"

    try:
        params = urllib.parse.urlencode({
            "format": "jsonv2",
            "lat": f"{lat:.6f}",
            "lon": f"{lng:.6f}",
            "zoom": 16,
            "addressdetails": 1,
        })
        url = f"https://nominatim.openstreetmap.org/reverse?{params}"
        req = urllib.request.Request(url, headers={"User-Agent": "SAMADHANX-GrievancePortal/2.0"})
        with urllib.request.urlopen(req, timeout=5) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            addr = data.get("address") or {}
            village = addr.get("suburb") or addr.get("neighbourhood") or addr.get("village") or addr.get("town") or addr.get("residential")
            mandal = addr.get("county") or addr.get("city_district") or addr.get("subdistrict") or addr.get("municipality")
            district = addr.get("state_district") or addr.get("city") or addr.get("district") or mandal
            state = addr.get("state")
            parts = [p for p in [village, mandal, district] if p]
            locality = ", ".join(dict.fromkeys(parts)) if parts else data.get("display_name", "")[:120]
    except Exception:
        provider = "region_fallback"

    matched_region = _match_region(db, district, state, lat, lng)
    if not locality and matched_region:
        locality = matched_region.district or matched_region.name
        district = district or matched_region.district
        state = state or matched_region.state
    if not locality:
        locality = f"Area ({lat:.4f}, {lng:.4f})"

    return {
        "latitude": round(lat, 6),
        "longitude": round(lng, 6),
        "locality": locality,
        "village_name": village or locality,
        "mandal_name": mandal or "",
        "district_name": district or (matched_region.district if matched_region else ""),
        "state_name": state or (matched_region.state if matched_region else "Andhra Pradesh"),
        "region_id": matched_region.id if matched_region else None,
        "region_name": matched_region.name if matched_region else None,
        "provider": provider,
    }


@router.get("/states")
def list_states(db: Session = Depends(get_db)):
    rows = db.query(District.state).filter(District.is_active == True).distinct().order_by(District.state.asc()).all()
    states = [r[0] for r in rows if r[0]]
    return states or ["Andhra Pradesh", "Telangana", "Tamil Nadu", "Karnataka"]


@router.get("/districts")
def list_districts(state: Optional[str] = Query(default=None), db: Session = Depends(get_db)):
    q = db.query(District).filter(District.is_active == True)
    if state and state.strip():
        q = q.filter(District.state.ilike(state.strip()))
    rows = q.order_by(District.name.asc()).all()
    return [
        {
            "id": d.id,
            "code": d.code,
            "name": d.name,
            "state": d.state,
            "region_id": d.region_id,
        }
        for d in rows
    ]


@router.get("/mandals")
def list_mandals(district_id: Optional[int] = Query(default=None), db: Session = Depends(get_db)):
    q = db.query(Mandal).filter(Mandal.is_active == True)
    if district_id is not None:
        q = q.filter(Mandal.district_id == district_id)
    rows = q.order_by(Mandal.name.asc()).all()
    return [
        {
            "id": m.id,
            "district_id": m.district_id,
            "code": m.code,
            "name": m.name,
        }
        for m in rows
    ]


@router.get("/villages")
def list_villages(mandal_id: Optional[int] = Query(default=None), db: Session = Depends(get_db)):
    q = db.query(Village).filter(Village.is_active == True)
    if mandal_id is not None:
        q = q.filter(Village.mandal_id == mandal_id)
    rows = q.order_by(Village.name.asc()).all()
    return [
        {
            "id": v.id,
            "mandal_id": v.mandal_id,
            "name": v.name,
            "pincode": v.pincode,
        }
        for v in rows
    ]
