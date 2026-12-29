import base64, binascii, csv, json, math, hashlib, threading, datetime as dt
from pathlib import Path
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse, FileResponse
from pydantic import BaseModel, Field
from metrics import completeness, timer, compare

DATA = Path(__file__).parent.parent / "data"
STATE = DATA / "state.json"
PHOTOS = DATA / "photos"
LOCK = threading.RLock()  # one writer at a time
# Venue for the TEST claim T1, as (lat, lon). None hides T1. Example: (18.5000, 73.8000)
TEST_CENTRE = None
# Parcel centres (lat, lon). Update P2 if you moved it in Earth Engine.
PARCELS = {"P1": (17.937779, 75.613444), "P2": (17.946404, 75.627804), "P3": (17.943413, 75.606320)}
TINY = {"P3"}
CLAIMS = {  # all synthetic
    "C1": {"farmer": "Test Farmer A", "parcel": "P1", "geotag": PARCELS["P1"]},
    "C2": {"farmer": "Test Farmer B", "parcel": "P3", "geotag": PARCELS["P3"]},
    "C3": {"farmer": "Test Farmer C", "parcel": "P2", "geotag": PARCELS["P1"]},
}
if TEST_CENTRE:
    PARCELS["T1"] = TEST_CENTRE
    CLAIMS["T1"] = {"farmer": "TEST at venue", "parcel": "T1", "geotag": TEST_CENTRE}
app = FastAPI(title="Saakshya")
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])

def now(): return dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")
def digest(e): return hashlib.sha256(json.dumps({k: v for k, v in e.items() if k != "hash"}, sort_keys=True).encode()).hexdigest()
def metres(a, b):
    return math.hypot((a[0]-b[0])*111320, (a[1]-b[1])*111320*math.cos(math.radians(a[0])))
def rows(name): return list(csv.DictReader(open(DATA / name)))

def satellite(parcel):
    if parcel == "T1": return {"flood_share": 0.0, "ndvi": []}  # no satellite data for the test parcel
    share = float(next(r["mean"] for r in rows("flood_by_parcel.csv") if r["parcel_id"] == parcel))
    series = {}
    for r in rows("ndvi_by_parcel.csv"):
        if r["parcel_id"] == parcel and r["ndvi"]:
            series.setdefault(r["date"], []).append(float(r["ndvi"]))
    return {"flood_share": round(share, 3),
            "ndvi": [[d, round(sum(v)/len(v), 3)] for d, v in sorted(series.items())]}

def add(state, claim, kind, data):
    chain = state[claim]
    e = {"kind": kind, "time": now(), "data": data, "prev": chain[-1]["hash"] if chain else "0"*64}
    e["hash"] = digest(e)
    chain.append(e)
    STATE.write_text(json.dumps(state, indent=1))

def load():
    with LOCK:
        state = json.loads(STATE.read_text(encoding="utf-8")) if STATE.exists() else {}
        for c, info in CLAIMS.items():
            # add new claims; restart the TEST claim if the venue was moved
            moved = c == "T1" and state.get(c) and state[c][0]["data"]["geotag"] != list(info["geotag"])
            if not state.get(c) or moved:
                state[c] = []
                add(state, c, "claim", {**info, "satellite": satellite(info["parcel"])})
        return {c: state[c] for c in CLAIMS}  # hides T1 when TEST_CENTRE is None

def save_event(claim, kind, data):
    """Like add(), but keeps a hidden T1 chain in the file."""
    full = json.loads(STATE.read_text(encoding="utf-8"))
    add(full, claim, kind, data)
    return full[claim]

def evidence(chain):
    claim = chain[0]["data"]; sat = claim["satellite"]; parcel = claim["parcel"]; tiny = parcel in TINY
    out = []
    def item(name, status, reason, source):
        out.append({"item": name, "status": status, "reason": reason, "source": source, "time": chain[0]["time"]})
    pre = [v for d, v in sat["ndvi"] if "2025-08-01" <= d <= "2025-09-21"]
    green = sum(v >= 0.4 for v in pre)
    item("crop_history", "missing" if not pre else "present" if green >= 2 and not tiny else "uncertain",
         f"{len(pre)} clear readings before flood, {green} with NDVI >= 0.4", "Sentinel-2")
    s = sat["flood_share"]
    item("flood_extent", "missing" if s == 0 else "uncertain" if tiny or s < 0.2 else "present",
         "No satellite data for the test parcel" if parcel == "T1" else f"{s:.0%} of parcel flagged" + (" (very small plot, mixed pixels)" if tiny else ""), "Sentinel-1")
    d = metres(claim["geotag"], PARCELS[parcel])
    item("parcel_match", "missing" if d > 60 else "uncertain" if tiny else "present",
         "Claim location is outside parcel" if d > 60 else "Claim location matches parcel", "synthetic parcel")
    item("geotag", "present", f"{d:.0f} m from parcel centre", "synthetic claim")
    att = [e for e in chain if e["kind"] == "attestation"]
    for role, need in (("neighbour", 2), ("official", 1)):
        mine = [e["data"] for e in att if e["data"]["role"] == role]
        ok = {a["phone"] for a in mine if a["confirms"] and metres(a["location"], PARCELS[parcel]) <= 500}
        conflict = any(not a["confirms"] for a in mine)
        status = "missing" if not mine else "present" if len(ok) >= need and not conflict else "uncertain"
        item(f"{role}_attestation", status,
             f"{len(ok)} of {need} independent nearby confirmations" + ("; conflicting statement" if conflict else ""), "simulated")
    return out

def get(claim):
    state = load()
    if claim not in state: raise HTTPException(404, "Unknown claim")
    return state, state[claim]

@app.get("/claims")
def claims():
    return [{"id": c, **CLAIMS[c], "present": sum(i["status"] == "present" for i in evidence(ch))} for c, ch in load().items()]

@app.get("/claims/{claim}")
def packet(claim: str):
    _, chain = get(claim)
    with timer(claim, "saakshya"):
        satellite(chain[0]["data"]["parcel"])  # re-read the data so that work is timed too
        items = evidence(chain)
    score = completeness({i["item"]: i["status"] for i in items})
    return {"completeness": score, "claim_id": claim, "synthetic": True, "parcel_centre": PARCELS[chain[0]["data"]["parcel"]], **chain[0]["data"], "evidence": items,
            "events": chain, "final_hash": chain[-1]["hash"]}

class Attestation(BaseModel):
    role: str
    name: str
    phone: str
    confirms: bool
    location: list[float]
    simulated_location: bool = False

@app.post("/claims/{claim}/attest")
def attest(claim: str, a: Attestation):
    with LOCK:
        _, chain = get(claim)
        if a.role not in ("neighbour", "official") or len(a.location) != 2: raise HTTPException(400, "Bad input")
        if any(e["kind"] == "attestation" and e["data"]["phone"] == a.phone for e in chain):
            raise HTTPException(409, "This phone has already attested")
        save_event(claim, "attestation", a.model_dump())
    return {"ok": True}

class Decision(BaseModel):
    decision: str
    note: str = ""

@app.post("/claims/{claim}/decision")
def decide(claim: str, d: Decision):
    with LOCK:
        _, chain = get(claim)
        if d.decision not in ("approve", "reject", "need_more"): raise HTTPException(400, "Bad decision")
        chain = save_event(claim, "decision", {**d.model_dump(), "evidence_seen": evidence(chain)})
    return {"final_hash": chain[-1]["hash"]}

@app.get("/verify/{claim}")
def verify(claim: str, expected: str = ""):
    _, chain = get(claim)
    prev = "0"*64
    for n, e in enumerate(chain):
        if e["prev"] != prev or digest(e) != e["hash"]: return {"valid": False, "broken_at": n}
        if e["kind"] == "photo":  # the saved file must still match its recorded hash
            f = PHOTOS / e["data"]["file"]
            if not f.is_file() or hashlib.sha256(f.read_bytes()).hexdigest() != e["data"]["sha256"]:
                return {"valid": False, "broken_at": n}
        prev = e["hash"]
    return {"valid": not expected or expected == prev, "final_hash": prev}

# ---- Field Photo Proof: supporting evidence only, not one of the six items ----
MAX_PHOTO = 15 * 1024 * 1024

def locate(parcel, point, accuracy):
    """Return (result, metres outside the square). Uncertain if GPS error could cross the edge."""
    centre = PARCELS[parcel]
    half = 8 if parcel in TINY else 50
    north = abs(point[0] - centre[0]) * 111320
    east = abs(point[1] - centre[1]) * 111320 * math.cos(math.radians(centre[0]))
    outside = math.hypot(max(north - half, 0), max(east - half, 0))
    if outside > accuracy: return "Outside parcel", round(outside)
    if outside == 0 and half - max(north, east) >= accuracy: return "Inside parcel", 0
    return "Uncertain", round(outside)

class Photo(BaseModel):
    image: str = Field(max_length=MAX_PHOTO * 4 // 3 + 4)  # base64
    lat: float = Field(ge=-90, le=90)
    lon: float = Field(ge=-180, le=180)
    accuracy: float = Field(gt=0, allow_inf_nan=False)

@app.post("/claims/{claim}/photo")
def add_photo(claim: str, p: Photo):
    get(claim)
    try: raw = base64.b64decode(p.image, validate=True)
    except (binascii.Error, ValueError): raise HTTPException(400, "Bad image data")
    ext = ".jpg" if raw.startswith(b"\xff\xd8\xff") else ".png" if raw.startswith(b"\x89PNG\r\n\x1a\n") else None
    if not ext: raise HTTPException(400, "Send a JPEG or PNG photo")
    if len(raw) > MAX_PHOTO: raise HTTPException(413, "Photo is larger than 15 MB")
    sha = hashlib.sha256(raw).hexdigest()
    with LOCK:
        state = load()
        stored = json.loads(STATE.read_text(encoding="utf-8"))  # includes a hidden T1
        if any(e["kind"] == "photo" and e["data"]["sha256"] == sha for ch in stored.values() for e in ch):
            raise HTTPException(409, "This photo has already been submitted")
        parcel = state[claim][0]["data"]["parcel"]
        result, distance = locate(parcel, (p.lat, p.lon), p.accuracy)
        PHOTOS.mkdir(exist_ok=True)
        (PHOTOS / (sha + ext)).write_bytes(raw)
        data = {"file": sha + ext, "sha256": sha, "location": [p.lat, p.lon],
                "accuracy_m": round(p.accuracy, 1), "result": result, "distance_m": distance}
        save_event(claim, "photo", data)
    return data

@app.get("/claims/{claim}/photo/{sha}")
def photo_file(claim: str, sha: str):
    _, chain = get(claim)
    for e in chain:
        if e["kind"] == "photo" and e["data"]["sha256"] == sha and (PHOTOS / e["data"]["file"]).is_file():
            return FileResponse(PHOTOS / e["data"]["file"])
    raise HTTPException(404, "No such photo")

@app.get("/photo/{claim}", response_class=HTMLResponse)
def capture_page(claim: str):
    get(claim)
    return (Path(__file__).parent / "photo.html").read_text(encoding="utf-8").replace("__CLAIM__", claim if claim in CLAIMS else "")

@app.get("/attest/{claim}", response_class=HTMLResponse)
def page(claim: str):
    get(claim)
    return (Path(__file__).parent / "attest.html").read_text(encoding="utf-8").replace("__CLAIM__", claim if claim in CLAIMS else "")

@app.get("/", response_class=HTMLResponse)
def dashboard():
    return (Path(__file__).parent / "dashboard.html").read_text(encoding="utf-8")

@app.get("/check/{claim}", response_class=HTMLResponse)
def check(claim: str, h: str = ""):
    _, chain = get(claim)
    hashes = [e["hash"] for e in chain]
    if not verify(claim)["valid"]:
        msg = "FAILED: the record has been altered."
    elif h not in hashes:
        msg = "NOT MATCHED: this code does not match the stored record."
    else:
        later = len(hashes) - 1 - hashes.index(h)
        msg = f"VERIFIED: chain intact. {later} event(s) added after this code was made."
    return f'<meta charset="utf-8"><meta name="viewport" content="width=device-width"><body style="font-family:sans-serif;padding:20px"><h2>Claim {claim if claim in CLAIMS else ""}</h2><p>{msg}</p><p>Prototype with synthetic data.</p>'


@app.get("/metrics")
def metrics():
    return compare() or {"message": "Time at least one claim with both methods."}

@app.get("/flood.geojson")
def flood_area():
    f = DATA / "flood_area.geojson"
    if not f.exists(): raise HTTPException(404, "No flood file yet")
    return FileResponse(f)