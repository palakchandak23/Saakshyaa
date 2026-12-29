# Saakshya (Team Parallax)

Draft disaster-compensation claim files from satellite, parcel and attestation evidence.
**The officer decides. Nothing is approved automatically.**

Incursion 2027, Final Hour, FH03: Disaster Compensation Claim Reconstruction Using Geospatial Evidence.

> Prototype. Farmers, parcels, claims, attestations and locations are synthetic or simulated.
> No real personal data and no payments.

## Problem

Floods and fires destroy ownership papers, crop records and IDs, and many tenants and sharecroppers never had them. Farmers then struggle to prove who farmed which plot, claims stall, and officers have to build files by hand with no traceable evidence trail.

Core question: How do we rebuild a credible, officer-reviewable claim file when the paper trail is gone?

Who is affected: small, marginal, tenant and sharecropper farmers, women farmers, and claim officers.

## Features
- Six evidence items, each marked present, missing or uncertain, with a reason and source
- Crop history (NDVI) before and after the flood
- Neighbour and official attestation page
- Radar and optical cross-check, next-step suggestions, claims sorted by evidence count
- Map overlay of the radar flood areas exported from Earth Engine (`data/flood_area.geojson`)
- Printable claim packet listing evidence, gaps and uncertainties
- Officer decision: approve, reject or need more evidence
- Field Photo Proof: phone photo with GPS, checked against the parcel and added to the hash chain (supporting evidence only)
- SHA-256 hash chain with a QR verification page
- Entry boxes for manual vs Saakshya claim-preparation time

## Tech stack
Python, FastAPI, Uvicorn, HTML/JavaScript, Leaflet, OpenStreetMap, qrcodejs, Google Earth Engine.

## Setup (Windows)
Install Python 3.13, download this repository, open a terminal in its folder and run:

    cd backend
    py -V:3.13 -m pip install -r requirements.txt
    py -V:3.13 -m uvicorn main:app --reload

Open http://127.0.0.1:8000/ (internet is needed for the map and QR code).
To reset attestations and decisions, delete `data/state.json`.

To scan the QR from a phone on the same Wi-Fi, add `--host 0.0.0.0` to the last command and open the dashboard using the computer's IPv4 address.

## Field Photo Proof
Phone location works only over HTTPS. With the app running, open a second terminal:

    winget install --id Cloudflare.cloudflared

Open a new terminal after installing, then run:

    cloudflared tunnel --url http://localhost:8000

Open the printed `https://....trycloudflare.com` address on the computer, pick a claim and scan the photo QR with the phone. Allow location, take the photo, send, then press Refresh on the dashboard. Anyone with that address can use the whole dashboard, so close the tunnel after the demo.

- Parcels are squares about 100 m wide (P3: 16 m). The result is Uncertain when the GPS error could cross the edge.
- To test at your venue, set `TEST_CENTRE = (lat, lon)` in `backend/main.py` and restart. Claim T1 appears. Changing the venue restarts T1.
- Photos are saved in `data/photos/`. To reset, delete `data/state.json` and `data/photos/`.
- Limits: location can be faked, a gallery image may be accepted, and only identical files count as duplicates.

## Solution

Saakshya builds a draft claim file from three independent kinds of evidence:

**Evidence	What it does**
**Satellite**	Sentinel-2 NDVI crop history and Sentinel-1 radar flood extent, before and after the event
**Parcel**	Matches the claim geotag to a land parcel and flags mismatches
**People**	Neighbours and the village official attest by mobile link, under quorum rules

Every item carries a source. The packet lists what is present, what is missing and what is uncertain.

## Key features
**Gap-first review:** missing and uncertain evidence is shown up front.

**Radar and optical cross-check:** radar sees flooding through cloud, NDVI shows vegetation, and disagreement lowers confidence.

**Tenant-friendly proof:** attestations link a cultivator to a plot when no title or record exists.

**Collusion-resistant attestation:** quorum, independence and geotag-distance checks.

**Tamper-evident record:** hash-chained events with QR verification.

**Evidence before the field visit:** satellite data starts the file without waiting for lost papers.

## Data sources and generation
- **Sentinel-1 radar** (Copernicus): flood mask. Before: 1 Aug to 10 Sep 2025. After: 22 Sep to 6 Oct 2025. A pixel is flagged when VV is below -16 dB, has dropped by more than 3 dB, and is not usually water.
- **Sentinel-2** (Copernicus): NDVI per parcel, with cloudy pixels removed.
- **JRC Global Surface Water:** removes usual water bodies.
- **Map backgrounds:** OpenStreetMap, and Esri World Imagery (general imagery, not from the flood date).
- **Area:** along the Sina river, Madha, Solapur.
- **Synthetic data:** parcels are square areas placed around points chosen by the team (about 100 m wide; 16 m for the tiny plot P3). Farmer names and claims were written by hand for testing. Attestations are entered during the demo.

Script: `satellite/gee_script.js`. Exports: `data/`.

Contains modified Copernicus Sentinel data (2025).

## Sample claims
| Claim | Case tested |
|---|---|
| C1 | Stronger evidence; reaches 6/6 after 2 neighbour and 1 official confirmations |
| C2 | Very small plot with weak satellite evidence |
| C3 | Wrong claim location and no flood detected |

## Must-show demo (sample parcel P1, claim C1)
| Requirement | Where to see it |
|---|---|
| Crop history before and after the flood | NDVI chart and before/after averages in the claim packet |
| Collected attestations | Attestation page; listed in the claim packet (2 neighbour, 1 official, all simulated) |
| Claim packet with evidence | Claim packet section, printable as PDF |
| Gaps and uncertainties | Listed separately in the claim packet, with next steps |
| Evidence completeness | "X of 6 present" at the top of the claim and packet |
| Claim-preparation time vs manual baseline | Time boxes under the claim packet |

## Metrics
- **Evidence completeness (C1):** 4 of 6 before attestations, 6 of 6 after.
- **Claim-preparation time (estimated, not yet measured):** manual about 15 min, Saakshya about 3 min (about 80% less), for one synthetic claim (C1); time to collect attestations not included.
- **Manual baseline:** a team member builds the same evidence, gaps and uncertainties list from the CSV files and claim notes, without the dashboard.
- **Traceability:** every evidence item shows a source and time; events are hash-chained. The time on an evidence item is when the claim file was created.

