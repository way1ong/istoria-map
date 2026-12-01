#!/usr/bin/env python3
"""Поле поправки для кожного аркуша: спільна підгонка за дорогами, значками церков і стиками сусідніх аркушів.

Поле аркуша s: D_s(u, v) = a_s + gu_s·(u − ½) + gv_s·(v − ½) — «показано мінус насправді» в метрах (схід, північ),
u і v — частки ширини й висоти аркуша (0 — захід/південь). Дані:
  R — клітинки складання профілів доріг і колій (stack.py): пік поверхні зсувів у клітинці;
  C — значки церков (churchring.py): зсув кільця від місця храму в OpenStreetMap;
  S — стики (seamoff.py): на скільки малюнок сусіда лежить далі вздовж спільної сторони (порівняння двох сканів,
      без OSM) — різниця полів двох аркушів уздовж сторони;
  P — стримування нахилів поля (щоб шум не робив великих перекосів).
Розв'язок — найменші квадрати з повторним зважуванням (вага Коші: далекі точки майже не впливають).

Запуск: python3 -I fields.py F <вихідний json> [use=RCM] [sg=40]
(use: R — дороги, C — церкви, M — виміряні розбіжності стиків seams_k.json, K — «стики мають збігатися», S — сирі виміри seamoff)
"""
import json, math, os, sys
import numpy as np
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import stack as S, churchring as C, measure as M
GAP_SIG = float(os.environ.get('GAP_SIG', 15.0))      # наскільки суворо не допускати щілин між сусідами, м
COLS = ['XIX', 'XX', 'XXI']; ZONES = [13, 14, 15, 16]
SHEETS = [f'{z}-{c}' for z in ZONES for c in COLS]


def road_points(sid, m, d='st', min_n=150):
    p = M.work(d, f'{sid}_{m}.npz')
    if not os.path.exists(p): return []
    z = np.load(p); Q = z['Q']; cnt = z['cnt'].sum(1); nc = Q.shape[0]
    cu = 6 if nc == 24 else 12; cv = nc // cu
    out = []
    for c in range(nc):
        if cnt[c] < min_n: continue
        e, n, zz, r = S.peak(S.surface(Q[c]))
        if abs(e) > 190 or abs(n) > 190: continue
        out.append(((c % cu + 0.5) / cu, (c // cu + 0.5) / cv, e, n, int(cnt[c])))
    return out


def church_points(sid, m):
    p = M.work('ch', f'{sid}_{m}.npz')
    if not os.path.exists(p): return []
    rows = np.load(p)[sid]; seen = set(); out = []
    for r in rows:
        k = (r[6], r[7])
        if k in seen: continue
        seen.add(k); out.append((r[0], r[1], r[2], r[3], r[4]))
    return out


def solve(m, use='RCS', sg=40.0, seam_file='seamoff3.json', sig=dict(R=30.0, C=30.0, S=20.0, K=15.0, W=60.0), cauchy=dict(R=35.0, C=40.0, S=30.0, K=25.0, W=60.0), iters=40, verbose=False):
    idx = {s: i for i, s in enumerate(SHEETS)}; nu = 6 * len(SHEETS)
    obs = []   # (тип, рядки [(стовпець, коеф.)...] для сх. і пн. або одного рівняння, значення, сигма, мітка)
    def field_coefs(s, u, v, comp):
        b = 6 * idx[s]
        return [(b + comp, 1.0), (b + 2 + comp, u - 0.5), (b + 4 + comp, v - 0.5)]
    if 'R' in use:
        for s in SHEETS:
            for u, v, e, n, cnt in road_points(s, m):
                obs.append(('R', [field_coefs(s, u, v, 0), field_coefs(s, u, v, 1)], [e, n], sig['R'], (s, u, v)))
    if 'R' in use:
        # аркуш, де сучасних ліній замало для клітинок (за кордоном дані мапи з пристрою не йдуть): один слабший
        # вимір з усіх шматків разом, у центрі мас цих шматків
        for s in SHEETS:
            if road_points(s, m): continue
            p12 = M.work('st12', f'{s}_{m}.npz')
            if not os.path.exists(p12): continue
            z = np.load(p12); cnt = z['cnt'].sum(1)
            if cnt.sum() < 120: continue
            e, n, zz, r = S.peak(S.surface(z['Q'].sum(0)))
            cu = (np.arange(len(cnt)) % 12 + 0.5) / 12; cv = (np.arange(len(cnt)) // 12 + 0.5) / (len(cnt) // 12)
            obs.append(('R', [field_coefs(s, float((cu * cnt).sum() / cnt.sum()), float((cv * cnt).sum() / cnt.sum()), 0), field_coefs(s, float((cu * cnt).sum() / cnt.sum()), float((cv * cnt).sum() / cnt.sum()), 1)], [e, n], 45.0, (s, 0.9, 0.2)))
    if 'C' in use:
        for s in SHEETS:
            for u, v, e, n, val in church_points(s, m):
                obs.append(('C', [field_coefs(s, u, v, 0), field_coefs(s, u, v, 1)], [e, n], sig['C'], (s, u, v)))
    if 'S' in use:
        seams = json.load(open(M.work(seam_file)))
        for key, r in seams.items():
            p, q = key.split('|')
            for sg_ in r['segs']:
                if sg_['corr'] < 0.12 or sg_['agree'] < 0.6: continue
                t = sg_['pos']
                if r['kind'] == 'we': cq, cp = field_coefs(q, 0.0, t, 1), field_coefs(p, 1.0, t, 1)
                else: cq, cp = field_coefs(q, t, 1.0, 0), field_coefs(p, t, 0.0, 0)
                obs.append(('S', [cq + [(c, -w) for c, w in cp]], [sg_['k']], sig['S'], (key, t)))
    SK = {k: v for k, v in json.load(open(os.path.join(M.FIX, 'seams_k.json'), encoding='utf-8')).items() if not k.startswith('_')} if 'M' in use else {}
    if 'K' in use or 'M' in use:
        # стики. K: уздовж спільної сторони малюнок сусідів має продовжуватись (0 ± sig['K']);
        # M: уздовж сторони — виміряна розбіжність двох сканів (seams_k.json: k ± sigma);
        # упоперек (накладання чи щілина) — слабке стримування (0 ± sig['W']), щілини — суворіше (GAP_SIG)
        for z in ZONES:
            for i in range(2):
                p, q = f'{z}-{COLS[i]}', f'{z}-{COLS[i + 1]}'
                kk = SK.get(f'{p}|{q}', {'k': 0.0, 'sigma': sig['K']})
                for t in (0.1, 0.5, 0.9):
                    obs.append(('K', [field_coefs(q, 0.0, t, 1) + [(c, -w_) for c, w_ in field_coefs(p, 1.0, t, 1)]], [float(kk['k'])], float(kk['sigma']), (f'{p}|{q}', t)))
                    obs.append(('W', [field_coefs(q, 0.0, t, 0) + [(c, -w_) for c, w_ in field_coefs(p, 1.0, t, 0)]], [0.0], sig['W'], (f'{p}|{q}', t, 'we')))
        for c_ in COLS:
            for i in range(3):
                p, q = f'{ZONES[i]}-{c_}', f'{ZONES[i + 1]}-{c_}'
                kk = SK.get(f'{p}|{q}', {'k': 0.0, 'sigma': sig['K']})
                for t in (0.1, 0.5, 0.9):
                    obs.append(('K', [field_coefs(q, t, 1.0, 0) + [(c, -w_) for c, w_ in field_coefs(p, t, 0.0, 0)]], [float(kk['k'])], float(kk['sigma']), (f'{p}|{q}', t)))
                    obs.append(('W', [field_coefs(q, t, 1.0, 1) + [(c, -w_) for c, w_ in field_coefs(p, t, 0.0, 1)]], [0.0], sig['W'], (f'{p}|{q}', t, 'ns')))
    w = [1.0] * len(obs); x = np.zeros(nu)
    for it in range(iters):
        rows = []; rhs = []
        for o, wi in zip(obs, w):
            for coefs, val in zip(o[1], o[2]):
                r = np.zeros(nu)
                for c, k in coefs: r[c] += k
                sw = math.sqrt(wi) / o[3]; rows.append(r * sw); rhs.append(val * sw)
        for i in range(len(SHEETS)):                     # стримування нахилів
            for j in range(2, 6):
                r = np.zeros(nu); r[6 * i + j] = 1.0 / sg; rows.append(r); rhs.append(0.0)
        for i in range(len(SHEETS)):                     # дуже слабке стримування самого зсуву (аркуш без даних не «вилітає»)
            for j in range(2):
                r = np.zeros(nu); r[6 * i + j] = 1.0 / 2000.0; rows.append(r); rhs.append(0.0)
        A = np.array(rows); b = np.array(rhs)
        x, *_ = np.linalg.lstsq(A, b, rcond=None)
        for k, o in enumerate(obs):
            res = [val - sum(x[c] * kk for c, kk in coefs) for coefs, val in zip(o[1], o[2])]
            rr = math.hypot(*res) if len(res) == 2 else abs(res[0])
            w[k] = 1.0 / (1.0 + (rr / cauchy[o[0]]) ** 2)
            if o[0] == 'W':
                jump = -res[0]                                   # D_другий − D_перший упоперек стику
                gap = -jump if o[4][2] == 'we' else jump         # щілина: для стику захід–схід стрибок від'ємний, для північ–південь — додатний
                w[k] = (sig['W'] / GAP_SIG) ** 2 if gap > 0 else w[k]
    cov = np.linalg.inv(A.T @ A)
    out = {}
    for s in SHEETS:
        b = 6 * idx[s]
        out[s] = dict(a=x[b:b + 2].tolist(), gu=x[b + 2:b + 4].tolist(), gv=x[b + 4:b + 6].tolist(), se=np.sqrt(np.diag(cov)[b:b + 6]).tolist())
    resid = []
    for k, o in enumerate(obs):
        res = [val - sum(x[c] * kk for c, kk in coefs) for coefs, val in zip(o[1], o[2])]
        resid.append((o[0], o[4], res, w[k]))
    return out, resid


def field(f, u, v):
    return np.array(f['a']) + np.array(f['gu']) * (u - 0.5) + np.array(f['gv']) * (v - 0.5)


def report(out, resid):
    for s in SHEETS:
        f = out[s]
        rr = [r for r in resid if r[0] in 'RC' and r[1][0] == s]
        def stat(kind):
            v = np.array([r[2] for r in rr if r[0] == kind and r[3] > 0.5])
            tot = sum(1 for r in rr if r[0] == kind)
            return '—' if len(v) < 3 else '%2d/%2d: %3.0f' % (len(v), tot, np.sqrt((v ** 2).sum(1).mean()))
        print(f"{s:7s} центр {f['a'][0]:+4.0f},{f['a'][1]:+4.0f} (±{f['se'][0]:.0f},{f['se'][1]:.0f}) | схід−захід {f['gu'][0]:+4.0f},{f['gu'][1]:+4.0f} | північ−південь {f['gv'][0]:+4.0f},{f['gv'][1]:+4.0f} | кути: пд-зх {fmt(field(f,0,0))} пд-сх {fmt(field(f,1,0))} пн-зх {fmt(field(f,0,1))} пн-сх {fmt(field(f,1,1))} | дороги {stat('R')} | церкви {stat('C')}")
    for kk, nm in (('K', 'уздовж стиків'), ('W', 'впоперек стиків')):
        v = [r[2][0] for r in resid if r[0] == kk]
        if v: print('  %s: сер. кв. %.0f м, найбільше %.0f м (n=%d)' % (nm, np.sqrt(np.mean(np.square(v))), np.abs(v).max(), len(v)))
    sr = [r for r in resid if r[0] == 'S']
    if sr:
        print('стики (залишок, м): ' + '; '.join('%s@%.2f %+.0f' % (r[1][0], r[1][1], r[2][0]) for r in sr))
        print('  сер. кв. залишок стиків: %.0f м (n=%d)' % (np.sqrt(np.mean([r[2][0] ** 2 for r in sr])), len(sr)))


def fmt(v): return '%+4.0f,%+4.0f' % (v[0], v[1])


if __name__ == '__main__':
    m = sys.argv[1]; outp = sys.argv[2]
    use = sys.argv[3] if len(sys.argv) > 3 else 'RCM'; sg = float(sys.argv[4]) if len(sys.argv) > 4 else 40.0
    out, resid = solve(m, use, sg)
    report(out, resid)
    json.dump(out, open(outp, 'w'), indent=1)
