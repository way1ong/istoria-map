#!/usr/bin/env python3
"""Зсув аркуша за значками церков: кільце значка на старій мапі проти місця храму в OpenStreetMap.

Значок церкви на Spezialkarte — кільце (близько 0,9 мм на папері, ≈ 70 м на місцевості) з хрестом угорі. Довкола
кожного храму з OSM викладаємо стару мапу в координатах місцевості (за моделлю прив'язки) і шукаємо повне темне
кільце зі світлою серединою: відгук = друга знизу з восьми дуг кільця мінус темність середини. Зсув центра кільця від
місця храму — це «показано мінус насправді» в цьому місці. Храм міг з'явитись пізніше, у селі може бути кілька
церков, кільцем може здатися цифра в підписі — тому беремо не середнє, а найгустіше скупчення зсувів.

Як модуль: offsets(sheet, model) -> масив рядків (u, v, схід, північ, відгук, радіус).
Запуск: python3 -I churchring.py <аркуш|усі> <модель> [файл .npz для зсувів]
"""
import json, math, os, sys
import numpy as np, cv2
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import measure as M

RES = 1.5            # м на піксель вікна
HALF = 250.0         # пів вікна, м
SEARCH = 180.0       # шукаємо кільце в цих межах від місця храму, м
RADII = np.arange(26.0, 46.1, 1.0)     # середній радіус кільця, м
THICK = 8.0          # товщина лінії кільця з запасом, м
_K = {}


def kernels(r):
    if r in _K: return _K[r]
    n = int(math.ceil((r + THICK) / RES)); yy, xx = np.mgrid[-n:n + 1, -n:n + 1] * RES
    rho = np.hypot(xx, yy); ang = np.arctan2(yy, xx)
    ring = np.abs(rho - r) <= THICK / 2
    sect = []
    for k in range(8):
        a0 = -math.pi + k * math.pi / 4
        m = ring & (ang >= a0) & (ang < a0 + math.pi / 4)
        sect.append((m / m.sum()).astype(np.float32))
    inner = rho <= r - THICK / 2 - 3.0
    _K[r] = (sect, (inner / inner.sum()).astype(np.float32))
    return _K[r]


def ring_response(D):
    """Найкращий відгук кільця в кожній точці вікна й радіус, за якого він найбільший."""
    best = np.full(D.shape, -1e9, np.float32); rad = np.zeros(D.shape, np.float32)
    for r in RADII:
        sect, inner = kernels(float(r))
        S = np.stack([cv2.filter2D(D, cv2.CV_32F, k, borderType=cv2.BORDER_REFLECT) for k in sect])
        S.sort(axis=0)
        resp = S[1] - cv2.filter2D(D, cv2.CV_32F, inner, borderType=cv2.BORDER_REFLECT)
        up = resp > best; best[up] = resp[up]; rad[up] = r
    return best, rad


def load_churches():
    return json.load(open(M.work('churches.json')))


def offsets(sh, model, churches=None, top=2, thr=0.30):
    churches = churches or load_churches()
    n = int(round(HALF / RES)); ax = (np.arange(-n, n + 1)) * RES
    rows = []
    for c in churches:
        cm = M.merc(c['lon'], c['lat']); u, v = sh.uv(cm[None, :])
        if not (0.012 < u[0] < 0.988 and 0.012 < v[0] < 0.988): continue
        k = math.cos(math.radians(c['lat']))
        X, Y = np.meshgrid(cm[0] + ax / k, cm[1] - ax / k)
        g = sh.sample(model(np.stack([X.ravel(), Y.ravel()], 1)))
        if g is None: continue
        g = g.reshape(len(ax), len(ax))
        paper = float(np.percentile(g, 92)); ink = float(np.percentile(g, 3))
        if paper - ink < 40: continue
        D = np.clip((paper - g) / (paper - ink), 0, 1).astype(np.float32)
        resp, rad = ring_response(D)
        dist = np.hypot(*np.meshgrid(ax, ax))
        resp[dist > SEARCH] = -1e9
        for _ in range(top):
            iy, ix = np.unravel_index(int(resp.argmax()), resp.shape)
            val = float(resp[iy, ix])
            if val < thr: break
            # субпіксельно: центр мас відгуку поруч
            y0, y1, x0, x1 = max(iy - 2, 0), iy + 3, max(ix - 2, 0), ix + 3
            w = np.clip(resp[y0:y1, x0:x1] - 0.6 * val, 0, None)
            ex = float((w * ax[None, x0:x1]).sum() / w.sum()); ny = float((w * ax[y0:y1, None]).sum() / w.sum())
            rows.append((u[0], v[0], ex, -ny, val, float(rad[iy, ix]), c['lon'], c['lat']))
            resp[np.hypot(ax[None, :] - ax[ix], ax[:, None] - ax[iy]) < 45] = -1e9      # наступний кандидат — інше кільце
    return np.array(rows, float).reshape(-1, 8)


def mode2d(e, n, w=None, sigma=14.0, lim=180.0, step=2.0):
    """Найгустіше місце хмари зсувів (ядрова оцінка густини) -> (схід, північ, частка точок у межах 35 м)."""
    g = np.arange(-lim, lim + 1e-6, step); H = np.zeros((len(g), len(g)))
    w = np.ones(len(e)) if w is None else w
    for ei, ni, wi in zip(e, n, w):
        H += wi * np.exp(-((g[None, :] - ei) ** 2 + (g[:, None] - ni) ** 2) / (2 * sigma ** 2))
    iy, ix = np.unravel_index(int(H.argmax()), H.shape)
    return float(g[ix]), float(g[iy])


def summary(rows, r_in=40.0):
    """Скупчення зсувів: мода, далі медіана точок у межах r_in від неї і похибка медіани."""
    if len(rows) < 4: return None
    e, n = rows[:, 2], rows[:, 3]
    me, mn = mode2d(e, n, rows[:, 4])
    for _ in range(3):
        ok = np.hypot(e - me, n - mn) <= r_in
        if ok.sum() < 3: break
        me, mn = float(np.median(e[ok])), float(np.median(n[ok]))
    ok = np.hypot(e - me, n - mn) <= r_in
    k = int(ok.sum())
    se = (1.2533 * e[ok].std(ddof=1) / math.sqrt(k), 1.2533 * n[ok].std(ddof=1) / math.sqrt(k)) if k > 2 else (float('nan'),) * 2
    return dict(e=me, n=mn, k=k, total=len(rows), se=se, ok=ok)


if __name__ == '__main__':
    want = M.BLOCK if sys.argv[1] == 'усі' else sys.argv[1].split(',')
    mname = sys.argv[2]
    allrows = {}
    for sid in want:
        sh = M.load(sid, mname)
        rows = offsets(sh, getattr(sh, 'px_' + mname))
        allrows[sid] = rows
        s = summary(rows)
        if s is None: print(sid, mname, 'замало кілець:', len(rows)); continue
        print(f"{sid:7s} {mname} кілець {s['total']:3d}, у скупченні {s['k']:3d} | зсув {s['e']:+5.0f},{s['n']:+5.0f} м ± {s['se'][0]:.0f},{s['se'][1]:.0f} | радіус кільця {np.median(rows[s['ok'], 5]):.0f} м", flush=True)
    if len(sys.argv) > 3: np.savez(sys.argv[3], **{k: v for k, v in allrows.items()})
