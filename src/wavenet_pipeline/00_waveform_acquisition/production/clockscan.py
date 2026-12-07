"""Is `patch_level = 3` on every product a fact about the DATA, or about the merge?

`consolidate.py:371` copies the group attrs from `handles[0]` -- the FIRST contributing
campaign only. So a product whose v1 contribution was pre-patch and whose v2 contribution
was patched would still read 3, and the index would show a clean corpus that is not clean.
`patch_level_mixed`, which `orchestrator.py` sets when a shard is appended to by a
different pipeline version, is not in the index at all.

So read the attrs from BOTH the products and EVERY source shard. Attributes only -- no
dataset is touched, so this is ~1,712 + ~2,800 opens and no decompression.
"""
import glob
import json
import os
import warnings

warnings.filterwarnings("ignore")
import h5py

ROOT = "/scratch/tolugboj_lab/wavenet_ncf_production_v2"
S6 = os.path.join(ROOT, "stage6")
OUT = "/scratch/tolugboj_lab/wavenet_ncf/run/stage7_fill"


def attrs_of(path):
    try:
        with h5py.File(path, "r", locking=False) as f:
            g = [k for k in f.keys() if not k.startswith("_")]
            if not g:
                return None
            a = f[g[0]].attrs
            return (int(a["patch_level"]) if "patch_level" in a else None,
                    str(a["patch_level_mixed"]) if "patch_level_mixed" in a else None)
    except Exception as e:
        return ("ERR", "{}: {}".format(type(e).__name__, e))


print("=" * 80)
print("A. THE CONSOLIDATED PRODUCTS")
print("=" * 80)
prod = {}
mixed_p = {}
for p in sorted(glob.glob(os.path.join(S6, "consolidated", "*.h5"))):
    k = os.path.basename(p)[:-3]
    r = attrs_of(p)
    if r is None:
        prod["no_group"] = prod.get("no_group", 0) + 1
        continue
    lv, mx = r
    prod[lv] = prod.get(lv, 0) + 1
    if mx:
        mixed_p[k] = mx
print("  products by patch_level:", prod)
print("  products carrying patch_level_mixed: {}".format(len(mixed_p)))
for k, v in sorted(mixed_p.items())[:25]:
    print("     {:<14} {}".format(k, v))

print()
print("=" * 80)
print("B. EVERY SOURCE SHARD THE MERGE CONSUMED")
print("=" * 80)
src = {}
mixed_s = {}
disagree = []
seen = 0
for line in open(os.path.join(S6, "worklist.txt")):
    line = line.strip()
    if not line:
        continue
    key, spec = line.split(None, 1)
    levels = {}
    for item in spec.split(","):
        camp, path = item.split(":", 1)
        if not os.path.exists(path):
            continue
        r = attrs_of(path)
        if r is None:
            continue
        lv, mx = r
        seen += 1
        src[lv] = src.get(lv, 0) + 1
        levels[camp] = lv
        if mx:
            mixed_s["{}:{}".format(key, camp)] = mx
    if len(set(levels.values())) > 1:
        disagree.append((key, levels))
print("  source shards read: {:,}".format(seen))
print("  sources by patch_level:", src)
print("  sources carrying patch_level_mixed: {}".format(len(mixed_s)))
for k, v in sorted(mixed_s.items())[:25]:
    print("     {:<22} {}".format(k, v))
print("  stations whose campaigns DISAGREE on patch_level: {}".format(len(disagree)))
for k, v in disagree[:25]:
    print("     {:<14} {}".format(k, v))

out = {"products_by_level": {str(k): v for k, v in prod.items()},
       "products_mixed": mixed_p,
       "sources_read": seen,
       "sources_by_level": {str(k): v for k, v in src.items()},
       "sources_mixed": mixed_s,
       "campaign_disagreements": [{"station": k, "levels": {a: str(b) for a, b in v.items()}}
                                  for k, v in disagree]}
with open(os.path.join(OUT, "patch_level_scan.json"), "w") as f:
    json.dump(out, f, indent=2, sort_keys=True, default=str)
print("\nwrote " + os.path.join(OUT, "patch_level_scan.json"))
