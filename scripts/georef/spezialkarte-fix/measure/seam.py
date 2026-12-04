#!/usr/bin/env python3
"""Стик двох сусідніх аркушів: ліворуч/вище — один аркуш, праворуч/нижче — другий, поверх — сучасні колії й дороги.
python3 -I seam.py <аркуш1> <аркуш2> <модель> <файл> [кількість вікон] [ширина вікна, м]
Вікна вибираються там, де стик перетинають залізниці або головні дороги."""
import json, math, os, sys
import numpy as np, cv2
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import measure as M
s1, s2, mname, out = sys.argv[1:5]; nwin = int(sys.argv[5]) if len(sys.argv) > 5 else 6; width = float(sys.argv[6]) if len(sys.argv) > 6 else 1200.0
A = M.load(s1, mname); B = M.load(s2, mname)
mA, mB = getattr(A, 'px_' + mname), getattr(B, 'px_' + mname)
vertical = abs(A.E - B.W) < 1e-3           # стик уздовж меридіана (аркуші поруч) чи вздовж паралелі (один над одним)
idx = json.load(open(M.work('lines.json'))); raw = np.fromfile(M.work('lines.bin'), dtype=np.float64).reshape(-1, 2)
cross = []
for r in idx:
    if r['k'] not in ('rail', 'major'): continue
    ll = raw[r['o']:r['o'] + r['n']]
    if vertical:
        x = ll[:, 0] - A.E; j = np.where(x[:-1] * x[1:] < 0)[0]
        for i in j:
            lat = ll[i, 1] + (ll[i + 1, 1] - ll[i, 1]) * (-x[i]) / (x[i + 1] - x[i])
            if max(A.S, B.S) + 0.01 < lat < min(A.N, B.N) - 0.01: cross.append((r['k'], A.E, lat))
    else:
        edge = A.S if abs(A.S - B.N) < 1e-3 else A.N
        y = ll[:, 1] - edge; j = np.where(y[:-1] * y[1:] < 0)[0]
        for i in j:
            lon = ll[i, 0] + (ll[i + 1, 0] - ll[i, 0]) * (-y[i]) / (y[i + 1] - y[i])
            if max(A.W, B.W) + 0.01 < lon < min(A.E, B.E) - 0.01: cross.append((r['k'], lon, edge))
cross.sort(key=lambda c: (c[0] != 'rail', c[2] if vertical else c[1]))
# розрідити: не ближче 1,5 км одне від одного
sel = []
for c in cross:
    if all(math.hypot((c[1] - d[1]) * 75000, (c[2] - d[2]) * 111000) > 1500 for d in sel): sel.append(c)
sel = sel[:nwin]
print('перетинів', len(cross), 'вибрано', len(sel))
N = 480; tiles = []
for kind, lon, lat in sel:
    k = math.cos(math.radians(lat)); c = M.merc(lon, lat); half = width / 2 / k
    xs = c[0] + np.linspace(-half, half, N); ys = c[1] + np.linspace(half, -half, N)
    X, Y = np.meshgrid(xs, ys); P = np.stack([X.ravel(), Y.ravel()], 1)
    ga = A.sample(mA(P)).reshape(N, N); gb = B.sample(mB(P)).reshape(N, N)
    ll = M.unmerc(P).reshape(N, N, 2)
    inA = (ll[..., 0] <= A.E) if vertical else ((ll[..., 1] >= A.S) if abs(A.S - B.N) < 1e-3 else (ll[..., 1] <= A.N))
    g = np.where(inA, ga, gb).astype(np.uint8)
    im = cv2.cvtColor(g, cv2.COLOR_GRAY2BGR)
    # сучасні лінії у вікні
    for r in idx:
        if r['k'] not in ('rail', 'major'): continue
        l2 = raw[r['o']:r['o'] + r['n']]
        if l2[:, 0].max() < lon - 0.02 or l2[:, 0].min() > lon + 0.02 or l2[:, 1].max() < lat - 0.02 or l2[:, 1].min() > lat + 0.02: continue
        m = M.merc(l2[:, 0], l2[:, 1]); q = np.stack([(m[:, 0] - xs[0]) / (xs[-1] - xs[0]) * (N - 1), (ys[0] - m[:, 1]) / (ys[0] - ys[-1]) * (N - 1)], 1)
        cv2.polylines(im, [np.round(q).astype(np.int32).reshape(-1, 1, 2)], False, (0, 0, 255) if r['k'] == 'rail' else (0, 140, 255), 1, cv2.LINE_AA)
    L = int(100 / width * N); cv2.line(im, (8, N - 10), (8 + L, N - 10), (255, 0, 0), 2)
    cv2.putText(im, '%s %.4f,%.4f' % (kind, lon, lat), (6, 16), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (255, 0, 0), 1, cv2.LINE_AA)
    tiles.append(im)
cols = 3
while len(tiles) % cols: tiles.append(np.full((N, N, 3), 255, np.uint8))
cv2.imwrite(out, np.vstack([np.hstack(tiles[r * cols:(r + 1) * cols]) for r in range(len(tiles) // cols)]))
