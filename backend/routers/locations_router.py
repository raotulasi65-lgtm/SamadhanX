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
    Reverse geocodes citizen-consented coordinates into state/district/mandal/village/address.
    Privacy & accuracy rules:
    - Never fabricates missing address fields when reverse geocoding fails or is partial.
    - Matches DB hierarchy IDs only when real geocoder fields align with configured entries.
    - Returns explicit status: 'ok', 'partial', or 'failed'.
    """
    lat, lng = payload.latitude, payload.longitude
    locality = ""
    village = ""
    mandal = ""
    district = ""
    state = ""
    address_line = ""
    pincode = ""
    provider = "nominatim"
    status_val = "ok"
    message = ""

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
        with urllib.request.urlopen(req, timeout=6) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            addr = data.get("address") or {}
            village = (
                addr.get("suburb")
                or addr.get("neighbourhood")
                or addr.get("village")
                or addr.get("town")
                or addr.get("residential")
                or addr.get("hamlet")
                or ""
            ).strip()
            mandal = (
                addr.get("county")
                or addr.get("city_district")
                or addr.get("subdistrict")
                or addr.get("municipality")
                or ""
            ).strip()
            district = (
                addr.get("state_district")
                or addr.get("city")
                or addr.get("district")
                or ""
            ).strip()
            state = (addr.get("state") or "").strip()
            pincode = (addr.get("postcode") or "").strip()
            road_parts = [
                (addr.get("house_number") or "").strip(),
                (addr.get("road") or "").strip(),
                village,
            ]
            address_line = ", ".join([p for p in road_parts if p])
            parts = [p for p in [village, mandal, district] if p]
            locality = ", ".join(dict.fromkeys(parts)) if parts else ""
            if not any([state, district, mandal, village]):
                status_val = "failed"
                provider = "unavailable"
                message = "We could not determine your address from GPS coordinates. Please select your location manually."
            elif not (state and district):
                status_val = "partial"
                message = "Only partial address details were detected. Please review and complete any missing fields manually."
    except Exception:
        provider = "unavailable"
        status_val = "failed"
        message = "Reverse geocoding is currently unavailable. Please enter or select your location manually."

    matched_region = None
    matched_district = None
    matched_mandal = None
    matched_village = None

    if status_val in ("ok", "partial"):
        if district:
            dist_q = db.query(District).filter(District.is_active == True)
            if state:
                dist_q = dist_q.filter(District.state.ilike(state))
            for d in dist_q.all():
                dn = d.name.strip().lower()
                dt = district.lower()
                if dn == dt or dn in dt or dt in dn:
                    matched_district = d
                    break
            if not matched_district:
                for d in db.query(District).filter(District.is_active == True).all():
                    dn = d.name.strip().lower()
                    dt = district.lower()
                    if dn == dt or dn in dt or dt in dn:
                        matched_district = d
                        break

        if matched_district:
            if matched_district.region_id:
                matched_region = db.query(Region).filter(
                    Region.id == matched_district.region_id, Region.is_active == True
                ).first()
            if mandal:
                for m in db.query(Mandal).filter(
                    Mandal.district_id == matched_district.id, Mandal.is_active == True
                ).all():
                    mn = m.name.strip().lower()
                    mt = mandal.lower()
                    if mn == mt or mn in mt or mt in mn:
                        matched_mandal = m
                        break
            if matched_mandal and village:
                for v in db.query(Village).filter(
                    Village.mandal_id == matched_mandal.id, Village.is_active == True
                ).all():
                    vn = v.name.strip().lower()
                    vt = village.lower()
                    if vn == vt or vn in vt or vt in vn:
                        matched_village = v
                        break

    return {
        "status": status_val,
        "provider": provider,
        "message": message,
        "state_name": state or None,
        "district_name": district or None,
        "mandal_name": mandal or None,
        "village_name": village or None,
        "locality": locality or None,
        "address": address_line or None,
        "pincode": pincode or None,
        "matched_district_id": matched_district.id if matched_district else None,
        "matched_mandal_id": matched_mandal.id if matched_mandal else None,
        "matched_village_id": matched_village.id if matched_village else None,
        "region_id": matched_region.id if matched_region else None,
        "region_name": matched_region.name if matched_region else None,
        "partial": status_val == "partial",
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
