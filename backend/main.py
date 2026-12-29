import csv, json, math, hashlib, datetime as dt
from pathlib import Path
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse
from pydantic import BaseModel
from metrics import completeness, timer, compare

DATA = Path(__file__).parent.parent / "data"
STATE = DATA / "state.json"
# Parcel centres (lat, lon). Update P2 if you moved it in Earth Engine.
PARCELS = {"P1": (17.937779, 75.613444), "P2": (17.946404, 75.627804), "P3": (17.943413, 75.606320)}
TINY = {"P3"}
CLAIMS = {  # all synthetic
    "C1": {"farmer": "Test Farmer A", "parcel": "P1", "geotag": PARCELS["P1"]},
    "C2": {"farmer": "Test Farmer B", "parcel": "P3", "geotag": PARCELS["P3"]},
    "C3": {"farmer": "Test Farmer C", "parcel": "P2", "geotag": PARCELS["P1"]},
}
app = FastAPI(title="Saakshya")
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])

def now(): return dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")
def digest(e): return hashlib.sha256(json.dumps({k: v for k, v in e.items() if k != "hash"}, sort_keys=True).encode()).hexdigest()
def metres(a, b):
    return math.hypot((a[0]-b[0])*111320, (a[1]-b[1])*111320*math.cos(math.radians(a[0])))
def rows(name): return list(csv.DictReader(open(DATA / name)))

def satellite(parcel):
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
    if STATE.exists(): return json.loads(STATE.read_text(encoding="utf-8"))
    state = {c: [] for c in CLAIMS}
    for c, info in CLAIMS.items():
        add(state, c, "claim", {**info, "satellite": satellite(info["parcel"])})
    return state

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
         f"{s:.0%} of parcel flagged" + (" (very small plot, mixed pixels)" if tiny else ""), "Sentinel-1")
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
    state, chain = get(claim)
    if a.role not in ("neighbour", "official") or len(a.location) != 2: raise HTTPException(400, "Bad input")
    if any(e["kind"] == "attestation" and e["data"]["phone"] == a.phone for e in chain):
        raise HTTPException(409, "This phone has already attested")
    add(state, claim, "attestation", a.model_dump())
    return {"ok": True}

class Decision(BaseModel):
    decision: str
    note: str = ""

@app.post("/claims/{claim}/decision")
def decide(claim: str, d: Decision):
    state, chain = get(claim)
    if d.decision not in ("approve", "reject", "need_more"): raise HTTPException(400, "Bad decision")
    add(state, claim, "decision", {**d.model_dump(), "evidence_seen": evidence(chain)})
    return {"final_hash": chain[-1]["hash"]}

@app.get("/verify/{claim}")
def verify(claim: str, expected: str = ""):
    _, chain = get(claim)
    prev = "0"*64
    for n, e in enumerate(chain):
        if e["prev"] != prev or digest(e) != e["hash"]: return {"valid": False, "broken_at": n}
        prev = e["hash"]
    return {"valid": not expected or expected == prev, "final_hash": prev}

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


from fastapi.responses import FileResponse

@app.get("/metrics")
def metrics():
    return compare() or {"message": "Time at least one claim with both methods."}

@app.get("/flood.geojson")
def flood_area():
    f = DATA / "flood_area.geojson"
    if not f.exists(): raise HTTPException(404, "No flood file yet")
    return FileResponse(f)