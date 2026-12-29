"""
Authoritative Indian Administrative Location Dataset Service for SAMADHANX.
Uses GODL-India LGD exports for Andhra Pradesh (28 districts, 688 mandals, 17,805 villages),
Telangana (33 districts, 617 mandals, 11,246 villages), Tamil Nadu (38 districts, 317 taluks, 18,600 villages),
Karnataka (31 districts, 240 taluks, 29,983 villages), and Kerala (14 districts, 78 taluks, 1,666 villages),
plus all remaining Indian States/UTs with their districts (36 total States/UTs).

Features:
- Lazy, fast in-memory loading (zero Render cold-start slowdown).
- Strict parent-child cascading hierarchy (Country -> State -> District -> Mandal -> Village).
- Zero duplicates and zero cross-district mixing.
- Alias-aware GPS reverse-geocoding matching that NEVER selects an unrelated mandal.
- Safe lazy upsert into SQLAlchemy District / Mandal / Village tables for FK integrity.
"""
import gzip
import json
import re
import threading
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy.orm import Session

from backend.models import District, Mandal, Region, Village

DATA_DIR = Path(__file__).resolve().parent.parent / "data"
INDEX_PATH = DATA_DIR / "india_locations.json"
VILLAGES_DIR = DATA_DIR / "villages"

_LOCK = threading.Lock()
_INDEX: Optional[Dict[str, Any]] = None
_VILLAGE_CACHE: Dict[str, Dict[str, List[List[str]]]] = {}

# Normalize common historical/alternate Indian administrative names for GPS matching
_STATE_ALIASES = {
    "andhra pradesh": "Andhra Pradesh",
    "telangana": "Telangana",
    "telangana state": "Telangana",
    "tamil nadu": "Tamil Nadu",
    "tamilnadu": "Tamil Nadu",
    "karnataka": "Karnataka",
    "kerala": "Kerala",
    "delhi": "Delhi (NCT)",
    "nct of delhi": "Delhi (NCT)",
    "chandigarh": "Chandigarh (UT)",
    "puducherry": "Puducherry (UT)",
    "pondicherry": "Puducherry (UT)",
    "lakshadweep": "Lakshadweep (UT)",
    "andaman and nicobar": "Andaman and Nicobar Islands (UT)",
    "andaman and nicobar islands": "Andaman and Nicobar Islands (UT)",
    "jammu & kashmir": "Jammu and Kashmir",
    "orissa": "Odisha",
    "uttaranchal": "Uttarakhand",
    "dadra and nagar haveli": "Dadra and Nagar Haveli and Daman and Diu",
    "daman and diu": "Dadra and Nagar Haveli and Daman and Diu",
}

_DISTRICT_ALIASES = {
    "vizag": "visakhapatnam",
    "vijayawada": "ntr",
    "ntr district": "ntr",
    "nellore": "sri potti sriramulu nellore",
    "spsr nellore": "sri potti sriramulu nellore",
    "kadapa": "y.s.r. kadapa",
    "ysr": "y.s.r. kadapa",
    "ysr kadapa": "y.s.r. kadapa",
    "cuddapah": "y.s.r. kadapa",
    "konaseema": "dr. b.r. ambedkar konaseema",
    "dr b r ambedkar konaseema": "dr. b.r. ambedkar konaseema",
    "anantapur": "ananthapuramu",
    "anantapuramu": "ananthapuramu",
    "rangareddy": "ranga reddy",
    "k v rangareddy": "ranga reddy",
    "kv rangareddy": "ranga reddy",
    "medchal-malkajgiri": "medchal malkajgiri",
    "medchal": "medchal malkajgiri",
    "warangal urban": "hanumakonda",
    "warangal rural": "warangal",
    "jagtial": "jagitial",
    "jangaon": "jangoan",
    "kumuram bheem": "kumuram bheem asifabad",
    "asifabad": "kumuram bheem asifabad",
    "bhadradri": "bhadradri kothagudem",
    "kothagudem": "bhadradri kothagudem",
    "jayashankar": "jayashankar bhupalapally",
    "jogulamba": "jogulamba gadwal",
    "yadadri": "yadadri bhuvanagiri",
    "rajanna": "rajanna sircilla",
    "bangalore": "bengaluru urban",
    "bengaluru": "bengaluru urban",
    "mysore": "mysuru",
    "mangalore": "dakshina kannada",
    "belgaum": "belagavi",
    "hubli": "dharwad",
    "trivandrum": "thiruvananthapuram",
    "cochin": "ernakulam",
    "calicut": "kozhikode",
    "madras": "chennai",
    "trichinopoly": "tiruchirappalli",
    "trichy": "tiruchirappalli",
}

_ADMIN_SUFFIX_RE = re.compile(
    r"\b(district|dist|mandal|tahsil|tehsil|taluk|taluka|block|subdistrict|sub-district|"
    r"municipality|municipal corporation|corporation|urban|rural|city|town|zone|circle|division)\b",
    re.IGNORECASE,
)


def _norm(text: Optional[str]) -> str:
    if not text:
        return ""
    s = text.strip().lower()
    s = re.sub(r"\([^)]*\)", " ", s)  # drop (Ct), (M), (Og), etc.
    s = re.sub(r"[.\-_,/]+", " ", s)
    s = re.sub(r"\s+", " ", s).strip()
    return s


def _norm_admin(text: Optional[str]) -> str:
    s = _norm(text)
    if not s:
        return ""
    stripped = _ADMIN_SUFFIX_RE.sub(" ", s)
    stripped = re.sub(r"\s+", " ", stripped).strip()
    return stripped or s


def _load_index() -> Dict[str, Any]:
    global _INDEX
    if _INDEX is not None:
        return _INDEX
    with _LOCK:
        if _INDEX is None:
            if INDEX_PATH.exists():
                with open(INDEX_PATH, "r", encoding="utf-8") as f:
                    _INDEX = json.load(f)
            else:
                _INDEX = {"country": "India", "states": {}}
    return _INDEX


def _load_state_villages(slug: str) -> Dict[str, List[List[str]]]:
    if slug in _VILLAGE_CACHE:
        return _VILLAGE_CACHE[slug]
    with _LOCK:
        if slug in _VILLAGE_CACHE:
            return _VILLAGE_CACHE[slug]
        gz_path = VILLAGES_DIR / f"{slug}.json.gz"
        if gz_path.exists():
            with gzip.open(gz_path, "rt", encoding="utf-8") as gf:
                data = json.load(gf)
        else:
            data = {}
        _VILLAGE_CACHE[slug] = data
        return data


def get_dataset_summary() -> Dict[str, Any]:
    idx = _load_index()
    states = idx.get("states", {})
    return {
        "country": idx.get("country", "India"),
        "source_note": idx.get("source_note", ""),
        "state_count": len(states),
        "district_count": sum(len(s.get("districts", [])) for s in states.values()),
        "mandal_count": sum(len(d.get("mandals", [])) for s in states.values() for d in s.get("districts", [])),
    }


def list_states() -> List[str]:
    return sorted(_load_index().get("states", {}).keys())


def resolve_state_name(raw_state: Optional[str]) -> Optional[str]:
    if not raw_state:
        return None
    states = _load_index().get("states", {})
    if raw_state in states:
        return raw_state
    low = _norm(raw_state)
    if low in _STATE_ALIASES and _STATE_ALIASES[low] in states:
        return _STATE_ALIASES[low]
    for name in states.keys():
        if _norm(name) == low or _norm_admin(name) == _norm_admin(raw_state):
            return name
    return None


def find_district_entry(state_name: Optional[str], *, district_code: Optional[str] = None, district_name: Optional[str] = None) -> Tuple[Optional[str], Optional[Dict[str, Any]]]:
    states = _load_index().get("states", {})
    if district_code:
        # Search inside requested state first, then globally
        search_states = [resolve_state_name(state_name)] if state_name else []
        search_states = [s for s in search_states if s] + [s for s in states.keys() if s != state_name]
        for st in search_states:
            for d in states[st].get("districts", []):
                if d["code"] == district_code:
                    return st, d
    resolved_st = resolve_state_name(state_name)
    if not resolved_st or not district_name:
        return resolved_st, None
    target_raw = _norm(district_name)
    target = _DISTRICT_ALIASES.get(target_raw, _norm_admin(district_name))
    target = _DISTRICT_ALIASES.get(target, target)
    dists = states[resolved_st].get("districts", [])
    # Exact normalized match first
    for d in dists:
        if _norm(d["name"]) == target_raw or _norm_admin(d["name"]) == target:
            return resolved_st, d
    # Exact match after stripping punctuation/spaces
    target_compact = target.replace(" ", "")
    for d in dists:
        if _norm_admin(d["name"]).replace(" ", "") == target_compact:
            return resolved_st, d
    # Contained word match only if unambiguous & >= 4 chars
    if len(target) >= 4:
        matches = [d for d in dists if target in _norm_admin(d["name"]) or _norm_admin(d["name"]) in target]
        if len(matches) == 1:
            return resolved_st, matches[0]
    return resolved_st, None


def list_districts(state_name: Optional[str]) -> List[Dict[str, Any]]:
    st = resolve_state_name(state_name)
    if not st:
        return []
    entry = _load_index()["states"][st]
    return [
        {
            "code": d["code"],
            "lgd_code": d.get("lgd_code", ""),
            "name": d["name"],
            "state": st,
            "region_code": d.get("region_code", "NORTH"),
            "has_mandals": bool(d.get("mandals")),
            "mandal_count": len(d.get("mandals", [])),
        }
        for d in entry.get("districts", [])
    ]


def list_mandals(state_name: Optional[str], district_code: Optional[str]) -> List[Dict[str, Any]]:
    st, dist = find_district_entry(state_name, district_code=district_code)
    if not dist:
        return []
    seen = set()
    out = []
    for m in dist.get("mandals", []):
        key = m["name"].strip().lower()
        if key in seen:
            continue
        seen.add(key)
        out.append({
            "code": m["code"],
            "lgd_code": m.get("lgd_code", ""),
            "district_code": dist["code"],
            "district_name": dist["name"],
            "state": st,
            "name": m["name"],
        })
    return out


def list_villages(state_name: Optional[str], district_code: Optional[str], mandal_code: Optional[str]) -> List[Dict[str, Any]]:
    st, dist = find_district_entry(state_name, district_code=district_code)
    if not st or not dist or not mandal_code:
        return []
    # Verify mandal belongs strictly to this district!
    valid_mandal = next((m for m in dist.get("mandals", []) if m["code"] == mandal_code), None)
    if not valid_mandal:
        return []
    slug = _load_index()["states"][st].get("slug", "")
    vmap = _load_state_villages(slug)
    raw_list = vmap.get(mandal_code, [])
    seen = set()
    out = []
    for row in raw_list:
        v_name = row[0]
        pin = row[1] if len(row) > 1 else ""
        v_code = row[2] if len(row) > 2 else ""
        key = v_name.strip().lower()
        if key in seen:
            continue
        seen.add(key)
        out.append({
            "code": f"{mandal_code}-V{v_code}" if v_code else f"{mandal_code}-{re.sub(r'[^A-Z0-9]+', '', v_name.upper())[:12]}",
            "lgd_code": v_code,
            "mandal_code": mandal_code,
            "name": v_name,
            "pincode": pin or None,
        })
    return out


def match_gps_address(
    *,
    state_hint: Optional[str],
    district_hints: List[str],
    mandal_hints: List[str],
    village_hints: List[str],
) -> Dict[str, Any]:
    """
    Strictly match reverse-geocoded hints against the authoritative LGD dataset.
    NEVER returns an unrelated mandal or mixes mandals across districts!
    """
    matched_state = resolve_state_name(state_hint)
    matched_district = None
    matched_mandal = None
    matched_village = None

    if matched_state:
        for dh in district_hints:
            if not dh:
                continue
            _, d = find_district_entry(matched_state, district_name=dh)
            if d:
                matched_district = d
                break

    if matched_state and matched_district:
        mandals = matched_district.get("mandals", [])

        def _compatible_urban_rural(hint: str, candidate: str) -> bool:
            hl, cl = hint.lower(), candidate.lower()
            if "urban" in hl and "rural" in cl:
                return False
            if "rural" in hl and "urban" in cl:
                return False
            return True

        # 1) Exact raw normalized match (preserving urban/rural distinction)
        for mh in mandal_hints:
            raw_n = _norm(mh)
            if not raw_n:
                continue
            exact_raw = [m for m in mandals if _norm(m["name"]) == raw_n]
            if len(exact_raw) == 1:
                matched_mandal = exact_raw[0]
                break
        # 2) Admin-suffix-stripped exact match (only if urban/rural compatible)
        if not matched_mandal:
            for mh in mandal_hints:
                tn = _norm_admin(mh)
                if not tn:
                    continue
                exact = [m for m in mandals if _norm_admin(m["name"]) == tn and _compatible_urban_rural(mh, m["name"])]
                if len(exact) == 1:
                    matched_mandal = exact[0]
                    break
        # 3) Word-boundary match only when unambiguous, >= 4 chars, and urban/rural compatible
        if not matched_mandal:
            for mh in mandal_hints:
                tn = _norm_admin(mh)
                if len(tn) < 4:
                    continue
                partial = [
                    m for m in mandals
                    if _compatible_urban_rural(mh, m["name"])
                    and (_norm_admin(m["name"]) == tn or tn in _norm_admin(m["name"]).split() or _norm_admin(m["name"]) in tn.split())
                ]
                if len(partial) == 1:
                    matched_mandal = partial[0]
                    break
        # 4) Compact match (ignoring spaces/hyphens)
        if not matched_mandal:
            for mh in mandal_hints:
                tc = _norm(mh).replace(" ", "")
                if len(tc) < 4:
                    continue
                hits = [m for m in mandals if _norm(m["name"]).replace(" ", "") == tc and _compatible_urban_rural(mh, m["name"])]
                if len(hits) == 1:
                    matched_mandal = hits[0]
                    break

        # If we have a village hint AND no mandal matched yet, check if the village uniquely identifies its mandal within the matched district
        if not matched_mandal and village_hints:
            slug = _load_index()["states"][matched_state].get("slug", "")
            vmap = _load_state_villages(slug)
            v_norms = {_norm(v) for v in village_hints if v and len(_norm(v)) >= 4}
            if v_norms:
                cand_mandals = []
                for m in mandals:
                    for row in vmap.get(m["code"], []):
                        if _norm(row[0]) in v_norms:
                            cand_mandals.append((m, row))
                            break
                if len(cand_mandals) == 1:
                    matched_mandal, vrow = cand_mandals[0]
                    matched_village = {
                        "code": f"{matched_mandal['code']}-V{vrow[2]}" if len(vrow) > 2 and vrow[2] else "",
                        "name": vrow[0],
                        "pincode": vrow[1] if len(vrow) > 1 and vrow[1] else None,
                    }

        # If mandal matched, try matching village strictly inside THAT mandal
        if matched_mandal and not matched_village and village_hints:
            vlist = list_villages(matched_state, matched_district["code"], matched_mandal["code"])
            for vh in village_hints:
                vn = _norm(vh)
                if not vn:
                    continue
                exact = [v for v in vlist if _norm(v["name"]) == vn]
                if len(exact) == 1:
                    matched_village = exact[0]
                    break

    return {
        "matched_state": matched_state,
        "matched_district": matched_district,
        "matched_mandal": matched_mandal,
        "matched_village": matched_village,
    }


def upsert_location_to_db(
    db: Session,
    *,
    state_name: Optional[str],
    district_code: Optional[str] = None,
    district_name: Optional[str] = None,
    mandal_code: Optional[str] = None,
    mandal_name: Optional[str] = None,
    village_code: Optional[str] = None,
    village_name: Optional[str] = None,
    pincode: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Lazily ensure selected LGD District / Mandal / Village exist in SQLAlchemy DB
    so foreign keys on CitizenProfile & Complaint stay 100% valid and consistent.
    """
    st, d_entry = find_district_entry(state_name, district_code=district_code, district_name=district_name)
    if not d_entry:
        return {"state_name": st or state_name, "region_id": None, "district_id": None, "mandal_id": None, "village_id": None, "pincode": pincode}

    reg = db.query(Region).filter(Region.code == d_entry.get("region_code", "NORTH"), Region.is_active == True).first()
    if not reg:
        reg = db.query(Region).filter(Region.is_active == True).first()

    # Upsert District by code (or exact state+name)
    dist = db.query(District).filter(District.code == d_entry["code"]).first()
    if not dist:
        dist = db.query(District).filter(District.state.ilike(st), District.name.ilike(d_entry["name"])).first()
    if not dist:
        dist = District(
            code=d_entry["code"],
            name=d_entry["name"],
            state=st,
            region_id=reg.id if reg else None,
            is_active=True,
        )
        db.add(dist)
        db.flush()

    mandal_obj = None
    m_entry = None
    if mandal_code:
        m_entry = next((m for m in d_entry.get("mandals", []) if m["code"] == mandal_code), None)
    elif mandal_name:
        mn = _norm_admin(mandal_name)
        m_entry = next((m for m in d_entry.get("mandals", []) if _norm_admin(m["name"]) == mn), None)

    if m_entry:
        mandal_obj = db.query(Mandal).filter(Mandal.district_id == dist.id, Mandal.name.ilike(m_entry["name"])).first()
        if not mandal_obj:
            mandal_obj = Mandal(
                district_id=dist.id,
                code=m_entry["code"],
                name=m_entry["name"],
                is_active=True,
            )
            db.add(mandal_obj)
            db.flush()

    village_obj = None
    resolved_pin = pincode
    if mandal_obj and (village_code or village_name):
        vlist = list_villages(st, d_entry["code"], m_entry["code"])
        v_entry = None
        if village_code:
            v_entry = next((v for v in vlist if v["code"] == village_code), None)
        elif village_name:
            vn = _norm(village_name)
            v_entry = next((v for v in vlist if _norm(v["name"]) == vn), None)
        if v_entry:
            village_obj = db.query(Village).filter(Village.mandal_id == mandal_obj.id, Village.name.ilike(v_entry["name"])).first()
            if not village_obj:
                village_obj = Village(
                    mandal_id=mandal_obj.id,
                    name=v_entry["name"],
                    pincode=v_entry.get("pincode") or pincode,
                    is_active=True,
                )
                db.add(village_obj)
                db.flush()
            if not resolved_pin and v_entry.get("pincode"):
                resolved_pin = v_entry["pincode"]

    return {
        "state_name": st,
        "region_id": dist.region_id or (reg.id if reg else None),
        "district_id": dist.id,
        "district_name": dist.name,
        "mandal_id": mandal_obj.id if mandal_obj else None,
        "mandal_name": mandal_obj.name if mandal_obj else None,
        "village_id": village_obj.id if village_obj else None,
        "village_name": village_obj.name if village_obj else None,
        "pincode": resolved_pin,
    }
