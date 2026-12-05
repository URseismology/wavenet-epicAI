#!/usr/bin/env python
"""Write the RETIRED register: stations closed with a reason, not to be revisited.

WHY A REGISTER AND NOT A NOTE. Three separate sessions have now re-derived the same
population from scratch -- the sweep's "86 with no raw", the census's "241 blocked", and
this plan's "217 known zero-byte" are the same stations seen through three lenses, each
costing an investigation. A station closed without a durable, machine-readable reason gets
reopened by the next person who notices it missing.

WHAT RETIREMENT MEANS HERE, PRECISELY. It does NOT mean the data is unavailable for ever.
It means: this station has been attempted, the attempt produced a specific recorded
outcome, and REPEATING THE SAME ATTEMPT IS KNOWN TO BE WORTHLESS. A retired station is
re-opened only when its named RELEASE CONDITION changes -- for the D-6 population that is
"D-6 is diagnosed", not "someone is curious again". That is rule 18's terminal state
applied to an investigation rather than to a retry loop.

This is deliberately the opposite of a quiet write-off. Rule 2 says no case is benign until
retrieval is exhausted, so each row carries what was tried, what came back, and the exact
condition that would make trying again sensible.

    retire_217.py --plan blocked_download_plan.csv --census census.csv --out RETIRED.csv
"""
import argparse
import csv
import json
import os
import sys
import time

REASONS = {
    "KNOWN_ZERO_BYTE": {
        "code": "D6_ZERO_BYTE",
        "what_was_tried": "federated discovery routed the station and resolved a dataselect "
                          "endpoint; a download was executed against it",
        "what_came_back": "0 bytes of MiniSEED AND 0 bytes of StationXML, with the "
                          "pipeline's own contradiction detector firing",
        "why_not_retry": "the same request has already been made and returned nothing. Two "
                         "hypotheses were eliminated (channel patterns, the 1970->now date "
                         "window); the cause is UNKNOWN. Re-running it is a deterministic "
                         "repeat, which is rule 18's leak and R-25's guaranteed failure.",
        "reopen_when": "D-6 is DIAGNOSED -- i.e. the mechanism producing 0 bytes against a "
                       "routed endpoint is identified and fixed. Not before, and not "
                       "because the station appears missing in a later audit.",
        "owner": "D-6 / R-29",
    },
    "ABSENT": {
        "code": "NOT_IN_DISCOVERY",
        "what_was_tried": "looked up in the federated discovery manifest of all 1,999 "
                          "manifest stations",
        "what_came_back": "no row at all",
        "why_not_retry": "there is no endpoint to request from. A download cannot be "
                         "formulated, so retrying is not a slower route, it is not a route.",
        "reopen_when": "federated discovery is re-run and returns a route for it (rule 3: "
                       "prefer the federator over any fixed list, and re-ask rather than "
                       "assume the earlier answer is permanent).",
        "owner": "R-29",
    },
    "NO_WANTED_BAND": {
        "code": "NO_USABLE_BAND",
        "what_was_tried": "discovery resolved the station and listed its channels",
        "what_came_back": "no channel in a band this pipeline uses",
        "why_not_retry": "the instrument does not record what the NCF chain needs. This is "
                         "a property of the station, not of our request.",
        "reopen_when": "the wanted-band set changes, or the station adds a broadband "
                       "channel in a later epoch.",
        "owner": "R-29",
    },
}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--plan", required=True)
    ap.add_argument("--census", required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()

    census = {r["station"]: r for r in csv.DictReader(open(a.census))}
    rows, counts = [], {}
    for r in csv.DictReader(open(a.plan)):
        v = r["verdict"]
        if v not in REASONS:
            continue                      # ROUTABLE stations are live work, not retired
        meta = REASONS[v]
        c = census.get(r["station"], {})
        rows.append({
            "station": r["station"],
            "retired_on": time.strftime("%Y-%m-%d"),
            "reason_code": meta["code"],
            "discovery_verdict": v,
            "defect": r.get("why_blocked", "") or c.get("defects", ""),
            "raw_copies_held": c.get("raw_copies", "0"),
            "n_channel_epochs": r.get("n_channel_epochs", ""),
            "what_was_tried": meta["what_was_tried"],
            "what_came_back": meta["what_came_back"],
            "why_not_retry": meta["why_not_retry"],
            "reopen_when": meta["reopen_when"],
            "owner": meta["owner"],
        })
        counts[meta["code"]] = counts.get(meta["code"], 0) + 1

    rows.sort(key=lambda x: x["station"])
    with open(a.out, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        w.writeheader()
        for r in rows:
            w.writerow(r)

    print("[retire] retired {} station(s) -> {}".format(len(rows), a.out))
    for k, v in sorted(counts.items(), key=lambda x: -x[1]):
        print("[retire]   {:<18} {:>5}".format(k, v))
    print("[retire] ROUTABLE stations are NOT retired -- they are live work.")
    print(json.dumps({"retired": len(rows), "by_code": counts}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
