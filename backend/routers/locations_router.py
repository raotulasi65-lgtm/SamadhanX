"""Public authoritative Indian administrative location & reverse geocoding endpoints."""
import json
import urllib.parse
import urllib.request
from typing import Optional
from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from backend.database import get_db
from backend.models import District, Mandal, Region, Village
from backend.services.location_data_service import (
    find_district_entry,
    get_dataset_summary,
    list_districts as lgd_list_districts,
    list_mandals as lgd_list_mandals,
    list_states as lgd_list_states,
    list_villages as lgd_list_villages,
    match_gps_address,
)

router = APIRouter(prefix="/api/locations", tags=["Locations"])


class ReverseGeocodeRequest(BaseModel):
    latitude: float = Field(..., ge=-90, le=90)
    longitude: float = Field(..., ge=-180, le=180)


@router.get("/summary")
def location_summary():
    """Authoritative dataset coverage summary (states, districts, mandals/taluks)."""
    return get_dataset_summary()


@router.get("/countries")
def list_countries():
    return ["India"]


@router.post("/reverse-geocode")
def reverse_geocode(payload: ReverseGeocodeRequest, db: Session = Depends(get_db)):
    """
    Reverse geocodes citizen-consented coordinates into state/district/mandal/village/address.
    Strictly matches against the authoritative LGD administrative dataset.
    - Never fabricates missing address fields.
    - Never picks an unrelated mandal when GPS does not match cleanly.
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
    addr = {}

    try:
        params = urllib.parse.urlencode({
            "format": "jsonv2",
            "lat": f"{lat:.6f}",
            "lon": f"{lng:.6f}",
            "zoom": 16,
            "addressdetails": 1,
        })
        url = f"https://nominatim.openstreetmap.org/reverse?{params}"
        req = urllib.request.Request(url, headers={"User-Agent": "SAMADHANX-GrievancePortal/2.1"})
        with urllib.request.urlopen(req, timeout=7) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            addr = data.get("address") or {}
            village = (
                addr.get("village")
                or addr.get("suburb")
                or addr.get("neighbourhood")
                or addr.get("town")
                or addr.get("residential")
                or addr.get("hamlet")
                or ""
            ).strip()
            mandal = (
                addr.get("county")
                or addr.get("subdistrict")
                or addr.get("city_district")
                or addr.get("municipality")
                or ""
            ).strip()
            district = (
                addr.get("state_district")
                or addr.get("district")
                or addr.get("city")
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
                message = "Only partial address details were detected. Please review and select any missing fields manually."
    except Exception:
        provider = "unavailable"
        status_val = "failed"
        message = "Reverse geocoding is currently unavailable. Please select your location manually."

    matched_state = None
    matched_district = None
    matched_mandal = None
    matched_village = None
    matched_region = None

    if status_val in ("ok", "partial"):
        district_hints = [
            addr.get("state_district") or "",
            addr.get("district") or "",
            addr.get("city") or "",
            addr.get("county") or "",
        ]
        mandal_hints = [
            addr.get("subdistrict") or "",
            addr.get("county") or "",
            addr.get("city_district") or "",
            addr.get("municipality") or "",
            addr.get("town") or "",
            addr.get("city") or "",
            addr.get("suburb") or "",
            addr.get("village") or "",
        ]
        village_hints = [
            addr.get("village") or "",
            addr.get("hamlet") or "",
            addr.get("suburb") or "",
            addr.get("neighbourhood") or "",
            addr.get("town") or "",
            addr.get("residential") or "",
        ]
        hit = match_gps_address(
            state_hint=state,
            district_hints=district_hints,
            mandal_hints=mandal_hints,
            village_hints=village_hints,
        )
        matched_state = hit["matched_state"]
        matched_district = hit["matched_district"]
        matched_mandal = hit["matched_mandal"]
        matched_village = hit["matched_village"]

        if matched_district:
            reg_code = matched_district.get("region_code")
            if reg_code:
                matched_region = db.query(Region).filter(Region.code == reg_code, Region.is_active == True).first()

        # If mandal didn't cleanly match inside the matched district, inform clearly (never select an unrelated mandal!)
        if matched_district and matched_district.get("mandals") and not matched_mandal:
            status_val = "partial"
            message = "State and district were detected, but the exact mandal could not be matched automatically. Please choose your mandal manually after confirming."

    return {
        "status": status_val,
        "provider": provider,
        "message": message,
        "country": "India",
        "state_name": matched_state or state or None,
        "district_name": (matched_district["name"] if matched_district else district) or None,
        "mandal_name": (matched_mandal["name"] if matched_mandal else mandal) or None,
        "village_name": (matched_village["name"] if matched_village else village) or None,
        "locality": locality or None,
        "address": address_line or None,
        "pincode": (matched_village.get("pincode") if matched_village and matched_village.get("pincode") else pincode) or None,
        "matched_district_code": matched_district["code"] if matched_district else None,
        "matched_mandal_code": matched_mandal["code"] if matched_mandal else None,
        "matched_village_code": matched_village["code"] if matched_village and matched_village.get("code") else None,
        "region_id": matched_region.id if matched_region else None,
        "region_name": matched_region.name if matched_region else None,
        "partial": status_val == "partial",
    }


@router.get("/states")
def list_states(db: Session = Depends(get_db)):
    states = set(lgd_list_states())
    for row in db.query(District.state).filter(District.is_active == True).distinct().all():
        if row[0]:
            states.add(row[0].strip())
    return sorted(states)


@router.get("/districts")
def list_districts(state: Optional[str] = Query(default=None), db: Session = Depends(get_db)):
    lgd_rows = lgd_list_districts(state) if state else []
    regions_by_code = {r.code: r.id for r in db.query(Region).filter(Region.is_active == True).all()}
    if lgd_rows:
        out = []
        seen = set()
        for d in lgd_rows:
            k = d["name"].strip().lower()
            if k in seen:
                continue
            seen.add(k)
            out.append({
                "id": d["code"],
                "code": d["code"],
                "lgd_code": d.get("lgd_code", ""),
                "name": d["name"],
                "state": d["state"],
                "region_id": regions_by_code.get(d.get("region_code", "NORTH")),
                "has_mandals": d.get("has_mandals", False),
                "mandal_count": d.get("mandal_count", 0),
            })
        return out

    q = db.query(District).filter(District.is_active == True)
    if state and state.strip():
        q = q.filter(District.state.ilike(state.strip()))
    rows = q.order_by(District.name.asc()).all()
    return [
        {
            "id": d.code or str(d.id),
            "code": d.code or str(d.id),
            "name": d.name,
            "state": d.state,
            "region_id": d.region_id,
            "has_mandals": True,
        }
        for d in rows
    ]


@router.get("/mandals")
def list_mandals(
    state: Optional[str] = Query(default=None),
    district_code: Optional[str] = Query(default=None),
    district_id: Optional[str] = Query(default=None),
    db: Session = Depends(get_db),
):
    key = (district_code or district_id or "").strip()
    if not key:
        return []

    # Try LGD dataset first (strictly scoped to this single district!)
    lgd_rows = lgd_list_mandals(state, key)
    if lgd_rows:
        return [
            {
                "id": m["code"],
                "code": m["code"],
                "lgd_code": m.get("lgd_code", ""),
                "district_code": m["district_code"],
                "name": m["name"],
            }
            for m in lgd_rows
        ]

    # Check if key is an LGD district with intentionally 0 mandals (never leak other districts!)
    _, d_entry = find_district_entry(state, district_code=key)
    if d_entry is not None:
        return []

    # Fallback to numeric DB district ID (legacy compatibility)
    if key.isdigit():
        rows = db.query(Mandal).filter(Mandal.district_id == int(key), Mandal.is_active == True).order_by(Mandal.name.asc()).all()
        return [
            {
                "id": m.code or str(m.id),
                "code": m.code or str(m.id),
                "district_id": m.district_id,
                "name": m.name,
            }
            for m in rows
        ]
    return []


@router.get("/villages")
def list_villages(
    state: Optional[str] = Query(default=None),
    district_code: Optional[str] = Query(default=None),
    mandal_code: Optional[str] = Query(default=None),
    mandal_id: Optional[str] = Query(default=None),
    db: Session = Depends(get_db),
):
    mkey = (mandal_code or mandal_id or "").strip()
    if not mkey:
        return []

    if district_code:
        lgd_rows = lgd_list_villages(state, district_code, mkey)
        if lgd_rows:
            return [
                {
                    "id": v["code"],
                    "code": v["code"],
                    "lgd_code": v.get("lgd_code", ""),
                    "mandal_code": v["mandal_code"],
                    "name": v["name"],
                    "pincode": v.get("pincode"),
                }
                for v in lgd_rows
            ]

    if mkey.isdigit():
        rows = db.query(Village).filter(Village.mandal_id == int(mkey), Village.is_active == True).order_by(Village.name.asc()).all()
        return [
            {
                "id": str(v.id),
                "code": str(v.id),
                "mandal_id": v.mandal_id,
                "name": v.name,
                "pincode": v.pincode,
            }
            for v in rows
        ]
    return []
