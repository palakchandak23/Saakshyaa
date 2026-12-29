"""Evidence completeness and claim-preparation time vs a manual baseline."""
import csv
import time
from contextlib import contextmanager
from pathlib import Path
from statistics import median

REQUIRED = ["crop_history", "flood_extent", "parcel_match", "geotag",
            "neighbour_attestation", "official_attestation"]
TIMINGS = Path(__file__).parent / "timings.csv"


def completeness(items):
    """items: {name: "present" | "uncertain" | "missing"}. Only "present" counts."""
    groups = {"present": [], "uncertain": [], "missing": []}
    for name in REQUIRED:
        groups[items.get(name, "missing")].append(name)
    found = len(groups["present"])
    return {**groups, "score": f"{found}/{len(REQUIRED)}",
            "percent": round(100 * found / len(REQUIRED), 1)}


@contextmanager
def timer(claim_id, method, path=TIMINGS):
    """Append one timing row. method is "saakshya" or "manual"."""
    start = time.perf_counter()
    yield
    seconds = time.perf_counter() - start  # skipped if the build fails
    with open(path, "a", newline="") as f:
        csv.writer(f).writerow([claim_id, method, round(seconds, 4)])


def compare(path=TIMINGS):
    """Compare only claims timed with both methods (latest run of each)."""
    if not Path(path).exists():
        return None
    times = {"manual": {}, "saakshya": {}}
    with open(path, newline="") as f:
        for claim_id, method, seconds in csv.reader(f):
            times[method][claim_id] = float(seconds)
    claims = sorted(times["manual"].keys() & times["saakshya"].keys())
    if not claims:
        return None
    manual = median(times["manual"][c] for c in claims)
    tool = median(times["saakshya"][c] for c in claims)
    return {"claims": len(claims), "manual_median_s": manual,
            "saakshya_median_s": tool,
            "time_saved_percent": round(100 * (manual - tool) / manual, 1)}


if __name__ == "__main__":
    # Stopwatch for the manual baseline
    claim = input("Claim ID: ")
    input("Press Enter to START the manual build")
    with timer(claim, "manual"):
        input("Press Enter when the file is complete")
    print(compare() or "Time this claim with Saakshya too.")
