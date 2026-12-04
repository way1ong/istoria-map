#!/usr/bin/env python3
"""Чи сходяться сусідні аркуші по краях: порівняння малюнка вздовж спільної сторони, без моделі прив'язки.

Беремо лінію карти (рамку) на спільній стороні двох аркушів (точки на кожній хвилині з frames*.json). Уздовж неї,
на відстані a всередину першого аркуша й b всередину другого, знімаємо профілі тону. Якщо аркуші продовжують один
одного, профілі біля самої рамки (a + b -> 0) майже однакові: лінії доріг і меж перетинають рамку. Якщо аркуші
показують спільну смугу місцевості завширшки w (малюнок одного заходить на другий), найкраще збігаються профілі з
a + b = w. Зсув уздовж рамки, за якого профілі збігаються, — розбіжність рамок уздовж сторони.

Запуск: python3 -I seamcorr.py [пари аркушів «P:Q» через кому]   (P — західний або північний)
"""
import json, math, os, sys
import numpy as np, cv2
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import measure as M
FR = M.frames()
STEP = 4.0                                  # крок уздовж сторони, м
OFFS = np.arange(12.0, 150.1, 6.0)          # відстані від рамки всередину, м
_sh = {}


def sheet(sid):
    if sid not in _sh: _sh[sid] = M.load(sid)
    return _sh[sid]


def profiles(sid, side, length_m):
    """Профілі вздовж сторони на відстанях OFFS усередину аркуша: масив (len(OFFS), n)."""
    sh = sheet(sid); pts = np.array(FR[sid]['sides'][side], float)
    scale = sh.mpp * 0.674
    n = int(round(length_m / STEP)); f = (np.arange(n) + 0.5) / n * (len(pts) - 1)
    i = np.clip(np.floor(f).astype(int), 0, len(pts) - 2); t = (f - i)[:, None]
    p = pts[i] * (1 - t) + pts[i + 1] * t
    tan = pts[i + 1] - pts[i]; tan /= np.hypot(tan[:, 0], tan[:, 1])[:, None]
    nrm = np.stack([-tan[:, 1], tan[:, 0]], 1)
    cen = np.array([sh.Wpx / 2, sh.H / 2])
    if np.dot(nrm[len(nrm) // 2], cen - p[len(p) // 2]) < 0: nrm = -nrm
    out = []
    for a in OFFS:
        g = sh.sample(p + nrm * (a / scale))
        out.append(g)
    return np.array(out)


def norm(P):
    """Прибрати повільний фон (≈300 м) і звести до одиничного розкиду."""
    k = int(300 / STEP) | 1
    bg = cv2.blur(P.astype(np.float32), (k, 1), borderType=cv2.BORDER_REFLECT)
    Q = P - bg
    Q = cv2.GaussianBlur(Q, (0, 0), sigmaX=1.0, sigmaY=0.01)
    return (Q - Q.mean(1, keepdims=True)) / (Q.std(1, keepdims=True) + 1e-6)


def seam(p, q):
    A, B = sheet(p), sheet(q)
    if abs(A.E - B.W) < 1e-3: sp, sq, length = 'e', 'w', (A.N - A.S) * 111200.0
    elif abs(A.S - B.N) < 1e-3: sp, sq, length = 's', 'n', (A.E - A.W) * 111320.0 * math.cos(math.radians(A.S))
    else: raise SystemExit('не сусіди: %s %s' % (p, q))
    PA, PB = norm(profiles(p, sp, length)), norm(profiles(q, sq, length))
    n = PA.shape[1]; L = int(120 / STEP)
    best = np.zeros((len(OFFS), len(OFFS))); arg = np.zeros((len(OFFS), len(OFFS)))
    for i in range(len(OFFS)):
        fa = np.fft.rfft(PA[i])
        for j in range(len(OFFS)):
            c = np.fft.irfft(fa * np.conj(np.fft.rfft(PB[j])), n) / n       # c[k] = sum A[y] B[y - k]
            c = np.r_[c[-L:], c[:L + 1]]
            k = int(c.argmax()); best[i, j] = c[k]; arg[i, j] = (k - L) * STEP
    # зведення за сумою відстаней s = a + b
    res = {}
    for i in range(len(OFFS)):
        for j in range(len(OFFS)):
            res.setdefault(round(OFFS[i] + OFFS[j]), []).append((best[i, j], arg[i, j]))
    ss = sorted(res); cm = np.array([np.mean([v[0] for v in res[s]]) for s in ss]); dm = np.array([np.median([v[1] for v in res[s]]) for s in ss])
    k = int(cm.argmax())
    return dict(side=sp, s=ss, corr=cm, shift=dm, best_s=ss[k], best_corr=float(cm[k]), best_shift=float(dm[k]), corr0=float(cm[0]), shift0=float(dm[0]))


if __name__ == '__main__':
    cols = ['XIX', 'XX', 'XXI']; zones = [13, 14, 15, 16]
    pairs = [(f'{z}-{cols[i]}', f'{z}-{cols[i + 1]}') for z in zones for i in range(2)] + [(f'{zones[i]}-{c}', f'{zones[i + 1]}-{c}') for c in cols for i in range(3)]
    if len(sys.argv) > 1: pairs = [tuple(x.split(':')) for x in sys.argv[1].split(',')]
    for p, q in pairs:
        r = seam(p, q)
        prof = ' '.join('%d:%.2f' % (s, c) for s, c in list(zip(r['s'], r['corr']))[::3][:12])
        print(f"{p:7s}|{q:7s} {'захід–схід' if r['side'] == 'e' else 'північ–південь'}: найкраще a+b = {r['best_s']:3d} м (кор. {r['best_corr']:.2f}, зсув уздовж {r['best_shift']:+.0f} м); біля рамки кор. {r['corr0']:.2f}, зсув уздовж {r['shift0']:+.0f} м | {prof}", flush=True)
