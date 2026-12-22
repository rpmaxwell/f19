# Extract the CShapes 2.0 polygons in force on 1 Jan 1988 that touch a theater box; write a compact own-format file.
import json, sys, os
src, out = sys.argv[1], sys.argv[2]
d = json.load(open(src)); T = (1988, 1, 1)
bbox = {"CE": (44, 58, 5, 26), "NC": (62, 74, 17, 45), "LB": (25, 39, 9, 25), "PG": (21, 35, 43, 60)}
def key(p, pre): return (p[pre+"year"], p[pre+"month"], p[pre+"day"])
def rings(g):
    c = g["coordinates"]
    if g["type"] == "Polygon": c = [c]
    for poly in c:
        for ring in poly: yield ring
res = []
for f in d["features"]:
    p = f["properties"]
    if not (key(p, "gws") <= T <= key(p, "gwe")): continue
    keep = [r for r in rings(f["geometry"]) if any(la0 <= y <= la1 and lo0 <= x <= lo1 for x, y in r for la0, la1, lo0, lo1 in bbox.values())]
    if not keep: continue
    simp = []
    for r in keep:
        s = []
        for x, y in r:
            q = [round(y, 3), round(x, 3)]            # [lat, lon]
            if not s or s[-1] != q: s.append(q)
        simp.append(s)
    res.append({"name": p["cntry_name"], "gwcode": p["gwcode"], "rings": simp})
json.dump({"source": "CShapes 2.0 (Schvitz et al. 2022), https://icr.ethz.ch/data/cshapes/, CC BY-NC-SA 4.0",
           "date": "1988-01-01", "countries": res}, open(out, "w"))
print(len(res), "countries,", sum(len(c["rings"]) for c in res), "rings,", os.path.getsize(out) // 1024, "KB")
