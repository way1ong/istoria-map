#!/usr/bin/env python3
"""Розбіжність сусідніх аркушів уздовж спільної сторони, з поправкою на навскісні лінії.

Профілі знімаються на відстані a від рамки в одному аркуші й b в другому; між ними s = a + b метрів місцевості. Лінія,
що перетинає рамку навскіс, на цій відстані встигає зсунутись уздовж рамки на s·tg(кута). Якщо в місцевості лінії
переважно одного напрямку, пік кореляції зсувається разом з ними. Тому зсув піку міряємо для кількох s і продовжуємо
пряму до s = 0: там лишається справжня розбіжність аркушів.

Запуск: python3 -I seamoff2.py [вихідний json]     (NSEG — на скільки частин ділити сторону, типово 3)
"""
import json, math, os, sys
import numpy as np
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import seamcorr as SC
NSEG = int(os.environ.get('NSEG', 3)); LAG = 120.0
SUMS = [24, 36, 48, 60, 72, 84]


def corr_fn(PA, PB, i, j, i0, i1, L):
    c = np.zeros(2 * L + 1)
    for li, lag in enumerate(range(-L, L + 1)):
        y0, y1 = max(i0, i0 - lag), min(i1, i1 - lag)
        c[li] = float(np.mean(PA[i, y0 + lag:y1 + lag] * PB[j, y0:y1]))
    return c


def seam(p, q):
    A, B = SC.sheet(p), SC.sheet(q)
    if abs(A.E - B.W) < 1e-3: sp, sq, length, kind = 'e', 'w', (A.N - A.S) * 111200.0, 'we'
    else: sp, sq, length, kind = 's', 'n', (A.E - A.W) * 111320.0 * math.cos(math.radians(A.S)), 'ns'
    PA, PB = SC.norm(SC.profiles(p, sp, length)), SC.norm(SC.profiles(q, sq, length))
    n = PA.shape[1]; L = int(LAG / SC.STEP); lags = np.arange(-L, L + 1) * SC.STEP; out = []
    offs = list(SC.OFFS)
    for s in range(NSEG):
        i0, i1 = n * s // NSEG, n * (s + 1) // NSEG
        pk = []; prev = None
        for sm in SUMS:
            prs = [(i, j) for i in range(len(offs)) for j in range(len(offs)) if abs(offs[i] + offs[j] - sm) < 1e-6]
            tot = sum(corr_fn(PA, PB, i, j, i0, i1, L) for i, j in prs) / len(prs)
            # пік шукаємо поблизу попереднього (лінія зсуву неперервна), перший — будь-де в межах ±80 м
            m = np.abs(lags) <= 80 if prev is None else np.abs(lags - prev) <= 24
            k = int(np.where(m)[0][tot[m].argmax()])
            sub = 0.0
            if 0 < k < 2 * L:
                d = tot[k - 1] - 2 * tot[k] + tot[k + 1]; sub = float(np.clip(0.5 * (tot[k - 1] - tot[k + 1]) / d, -1, 1)) if d < 0 else 0.0
            lag = (k - L + sub) * SC.STEP; prev = lag
            pk.append((sm, lag, float(tot[k])))
        pk = np.array(pk)
        w = np.clip(pk[:, 2], 0.02, None)
        co = np.polyfit(pk[:, 0], pk[:, 1], 1, w=w)
        res = pk[:, 1] - np.polyval(co, pk[:, 0])
        out.append(dict(pos=(s + 0.5) / NSEG, k=float(-co[1]), slope=float(-co[0]), rms=float(np.sqrt(np.mean(res ** 2))), corr=float(pk[0, 2]), raw=[round(float(-x), 1) for x in pk[:, 1]]))
    return kind, out


if __name__ == '__main__':
    cols = ['XIX', 'XX', 'XXI']; zones = [13, 14, 15, 16]
    pairs = [(f'{z}-{cols[i]}', f'{z}-{cols[i + 1]}') for z in zones for i in range(2)] + [(f'{zones[i]}-{c}', f'{zones[i + 1]}-{c}') for c in cols for i in range(3)]
    res = {}
    for p, q in pairs:
        kind, segs = seam(p, q)
        res[f'{p}|{q}'] = dict(kind=kind, segs=segs)
        print(f"{p:7s}|{q:7s} {'зх–сх (північ +)' if kind == 'we' else 'пн–пд (схід +) '}: " + '  '.join(f"{s['k']:+4.0f} м (нахил {s['slope']:+.2f}, розкид {s['rms']:.0f}, кор. {s['corr']:.2f})" for s in segs), flush=True)
    if len(sys.argv) > 1: json.dump(res, open(sys.argv[1], 'w'), indent=1)
