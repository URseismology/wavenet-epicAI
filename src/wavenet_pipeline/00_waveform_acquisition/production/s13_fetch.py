"""Stage 13 step 1: fetch the EarthScope station inventory, channel level.

Metadata only -- no waveform bytes.  ONE connection, well inside the 5-concurrent
provider limit (PROVIDER_LIMITS.md).  Text format, not StationXML: it is an order
of magnitude smaller and already carries the per-channel epochs C2 needs.
"""
import sys, time, urllib.request, urllib.error

URL = ("https://service.earthscope.org/fdsnws/station/1/query"
       "?level=channel&channel=BHZ,LHZ,HHZ&format=text&nodata=404")
OUT = sys.argv[1]
# Generic client name on purpose: no user, host or project identity goes to the provider.
REQ = urllib.request.Request(URL, headers={"User-Agent": "wavenet-ncf-metadata/1.0"})

t0 = time.time()
try:
    with urllib.request.urlopen(REQ, timeout=600) as r:
        body = r.read()
        code = r.status
except urllib.error.HTTPError as e:
    print("HTTP", e.code, e.reason); sys.exit(2)
except Exception as e:
    print("UNREACHABLE from this node:", type(e).__name__, e); sys.exit(3)

open(OUT, "wb").write(body)
lines = body.decode("utf-8", "replace").splitlines()
rows = [l for l in lines if l and not l.startswith("#")]
print("HTTP {}  {:,} bytes  {:,} channel rows  {:.1f}s".format(
    code, len(body), len(rows), time.time() - t0))
print("header:", next((l for l in lines if l.startswith("#")), "(none)"))
for l in rows[:3]:
    print("  ", l[:150])
nets = sorted({r.split("|")[0] for r in rows})
stas = {(r.split("|")[0], r.split("|")[1]) for r in rows}
print("networks: {}  distinct stations: {:,}".format(len(nets), len(stas)))
