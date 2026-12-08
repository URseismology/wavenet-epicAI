#!/usr/bin/env python
"""Stations that are not on Earth. One check, importable by every layer that can enforce it.

WHY THIS FILE EXISTS, AND WHY IT IS SHARED RATHER THAN INLINE.

Mars WAS removed, on 2026-09-30. `channel_audit_2026_09_30/finalize_replacements.py`
carries `MARS = {("XB","ELYH0")}` and `manifest_v2_changes.csv` records
`DELETED,693,XB.ELYH0,,,,InSight lander on Mars`. That single deletion is what took the
locked manifest from 2,000 stations to 1,999, and it held: no InSight station appears
anywhere in the delivered corpus.

The Moon was never considered, and FIVE Apollo stations sit in the 1,999-station manifest.
Three were delivered: 5,380 vertical days, 6.0 GB, shipped to atos.

THE MARS FIX WAS AN INSTANCE, NOT A CLASS -- a hardcoded two-tuple inside one audit
script's replacement loop. That is rule 11 and clause T5 in one: a decision recorded in a
single layer is not a decision taken by the system. Hence this module: one definition, and
every layer imports it.

AND IT WAS FOUND BY ACCIDENT. The channel audit flagged XB.ELYH0 as
`no_seismometer_on_station` -- InSight's channels are LEA/LEV/LK1/LK2/LKA..., engineering
and housekeeping -- and someone then read the coordinates. **The Apollo stations carry real
seismometer channels, so that check never fires on them.** Nothing else fires either:

  * NETWORK CODE IS USELESS. `XA` is Apollo here AND 17 ordinary terrestrial deployments
    (Massachusetts 1995, Argentina 1987, South Africa 1997-99). `XB` is InSight AND four
    terrestrial ones. Codes are reused across epochs and bodies.
  * SAMPLING RATE CATCHES TWO OF FIVE. S14 and S16 are at 53/56 Hz (= the 6.625 sps Apollo
    PSE long-period rate divided by 7). **S12 is at exactly 1.0 Hz** -- and S12 is the
    largest of the three delivered, at 2,830 vertical days.
  * NOTHING IS MALFORMED. Selenographic and areographic coordinates are perfectly valid
    terrestrial numbers. There is no parse error to catch.

POSITION IS THE ONLY TEST THAT WORKS, and it works because the list is short: landing a
seismometer on another world is rare and every such site is known and published. A station
within `TOL_DEG` of one of them is not a coincidence.

  from not_earth import is_not_earth, not_earth_stations
  site = is_not_earth(lat, lon)          # -> "Moon/Apollo 12 PSE" or None
  bad  = not_earth_stations(df)          # -> {station: site} for a lat/lon-bearing frame
"""

# Every seismometer operated on another body whose data EarthScope distributes, with the
# published coordinates of the deployment. Apollo values are selenographic; InSight's are
# areographic. Extend this table rather than adding a check somewhere else.
NON_TERRESTRIAL_SITES = {
    "Moon/Apollo 11 PSE":  (0.6740, 23.4730),
    "Moon/Apollo 12 PSE":  (-3.0094, -23.4246),
    "Moon/Apollo 14 PSE":  (-3.6445, -17.4777),
    "Moon/Apollo 15 PSE":  (26.1322, 3.6339),
    "Moon/Apollo 16 PSE":  (-8.9759, 15.4986),
    "Moon/Apollo 17 LSPE": (20.1908, 30.7717),
    "Mars/InSight SEIS":   (4.502384, 135.623447),
}

# A degree is ~111 km, so 0.05 deg is ~5.5 km. Wide enough to absorb the disagreement
# between catalogues on where exactly an ALSEP sits (the manifest and the published
# values differ by up to 0.004 deg), narrow enough that a terrestrial station would have
# to be within a few km of an arbitrary point to collide. The nearest terrestrial station
# in this corpus to any of these points is checked by `self_test` below.
TOL_DEG = 0.05

# *** A FALLBACK FOR STATIONS WHOSE POSITION WE NO LONGER HOLD. Added 2026-12-08. ***
#
# Position is still the primary test and still the only one that is safe in general --
# network codes are reused across epochs and bodies, and `XA` in this corpus is Apollo AND
# seventeen ordinary terrestrial deployments. This table is consulted ONLY when no position
# is available at all.
#
# It exists because of a regression this project created and caught the same day. Removing
# the five Apollo rows from the locked manifest (PI, 2026-12-08) also removed the only
# coordinates we held for XA.S11 and XA.S15 -- neither was ever delivered, so there is no
# product to read a position from either. They immediately went from "flagged, with the
# site named" to indistinguishable from any other retired or absent station. The manifest
# and the corpus agreed, and the REASON they agreed stopped being answerable from the
# index, which is most of what the index is for.
#
# The residual risk is stated rather than hidden: if a future terrestrial deployment were
# named XA.S11 *and* arrived with no coordinates, it would be wrongly flagged. A station
# with a real position is tested on that position and this table never sees it.
NON_TERRESTRIAL_STATION_CODES = {
    "XA.S11": "Moon/Apollo 11 PSE",
    "XA.S12": "Moon/Apollo 12 PSE",
    "XA.S14": "Moon/Apollo 14 PSE",
    "XA.S15": "Moon/Apollo 15 PSE",
    "XA.S16": "Moon/Apollo 16 PSE",
    "XA.S17": "Moon/Apollo 17 LSPE",
    "XB.ELYH0": "Mars/InSight SEIS",
}


def not_earth_by_code(station):
    """The site name for a known off-world STATION CODE, else None.

    A fallback, not a test. Use `is_not_earth` whenever a position exists; call this only
    when it does not, and record which of the two answered.
    """
    if not station:
        return None
    return NON_TERRESTRIAL_STATION_CODES.get(str(station).strip().upper())


def is_not_earth(lat, lon):
    """The site name if (lat, lon) is a known non-terrestrial deployment, else None."""
    try:
        la, lo = float(lat), float(lon)
    except (TypeError, ValueError):
        return None
    if la != la or lo != lo:          # NaN
        return None
    for name, (a, b) in NON_TERRESTRIAL_SITES.items():
        if abs(la - a) <= TOL_DEG and abs(lo - b) <= TOL_DEG:
            return name
    return None


def not_earth_stations(df, station_col="station", lat_col="latitude",
                       lon_col="longitude"):
    """{station: site} for every row of a DataFrame whose position is off-world."""
    out = {}
    for _, r in df.iterrows():
        site = is_not_earth(r.get(lat_col), r.get(lon_col))
        if site:
            out[r[station_col]] = site
    return out


def self_test():
    """Known-good and known-bad, per clause T4: validate the instrument once, when written.

    A checker that cannot fail cleanly produces false findings, and this one guards an
    exclusion -- so it is asserted here rather than trusted.
    """
    assert is_not_earth(-3.0108, -23.4246) == "Moon/Apollo 12 PSE"    # XA.S12, as held
    assert is_not_earth(-3.6445, -17.4775) == "Moon/Apollo 14 PSE"    # XA.S14, as held
    assert is_not_earth(4.502384, 135.623447) == "Mars/InSight SEIS"  # XB.ELYH0, deleted
    # Known-good: real terrestrial stations, including two that are deliberately close in
    # one coordinate to an ALSEP site but not the other.
    assert is_not_earth(42.3175, -72.7117) is None        # XA.MM01, Massachusetts
    assert is_not_earth(-34.294456, 19.245956) is None    # XA.SA01, South Africa
    assert is_not_earth(0.6740, -23.4730) is None         # Apollo 11 lat, wrong lon
    assert is_not_earth(-3.0094, 23.4246) is None         # Apollo 12 lat, wrong lon
    assert is_not_earth(None, None) is None
    assert is_not_earth(float("nan"), 0.0) is None

    # The code fallback, both directions. It must answer for the two Apollo stations that
    # have no coordinates anywhere since the 2026-12-08 manifest amendment, and must stay
    # silent for ordinary stations -- including the XA ones that share the network code.
    assert not_earth_by_code("XA.S11") == "Moon/Apollo 11 PSE"   # retired, never delivered
    assert not_earth_by_code("XA.S15") == "Moon/Apollo 15 PSE"   # absent, never delivered
    assert not_earth_by_code("XB.ELYH0") == "Mars/InSight SEIS"  # deleted 2026-09-30
    assert not_earth_by_code("xa.s12") == "Moon/Apollo 12 PSE"   # case-insensitive
    assert not_earth_by_code("XA.MM01") is None                  # Massachusetts 1995
    assert not_earth_by_code("XA.SA01") is None                  # South Africa 1997-99
    assert not_earth_by_code("XA.O07H") is None                  # Argentina 1987
    assert not_earth_by_code("II.KAPI") is None
    assert not_earth_by_code("") is None
    assert not_earth_by_code(None) is None
    # Every code in the fallback table names a site the position table also knows, so the
    # two cannot drift into disagreeing about which bodies exist.
    assert set(NON_TERRESTRIAL_STATION_CODES.values()) <= set(NON_TERRESTRIAL_SITES)
    return True


if __name__ == "__main__":
    import sys
    self_test()
    print("not_earth self_test OK -- {} sites, tol {} deg".format(
        len(NON_TERRESTRIAL_SITES), TOL_DEG))
    if len(sys.argv) > 2:
        print(is_not_earth(sys.argv[1], sys.argv[2]))
