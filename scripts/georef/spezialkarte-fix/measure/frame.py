#!/usr/bin/env python3
"""Точна рамка аркуша Spezialkarte на скані повної роздільності — за смугою поділок хвилин.

Уздовж кожної сторони рамки зовні від лінії карти йде смуга поділок: заштриховані й білі відрізки по одній хвилині
(30 хвилин довготи вгорі й унизу, 15 хвилин широти ліворуч і праворуч). Сторону випростуємо за записаними в
прив'язці кутами (вони можуть помилятися на десятки пікселів) і шукаємо:
  1) де впоперек сторони є чергування з періодом у дві хвилини (це смуга поділок); її внутрішній край — лінія карти;
  2) саму лінію карти (тонка темна лінія біля цього краю) — у кожному вікні з чотирьох хвилин; далі парабола t(s);
  3) фазу чергування у вікнах — це положення меж хвилин уздовж сторони; далі s(j) для кожної хвилини j.
Кут рамки — перетин ліній двох сторін. Результат: піксель кожної позначки хвилини на всіх чотирьох сторонах.

Як модуль: detect(sheet) -> dict(sides=..., report=...). Запуск: python3 -I frame.py <вихідний json> [аркуші]
"""
import json, math, os, sys
import numpy as np, cv2
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import measure as M

SIDES = {'n': ('nw', 'ne', 30), 's': ('sw', 'se', 30), 'w': ('sw', 'nw', 15), 'e': ('se', 'ne', 15)}


def rectify(sh, a, b, cen, R, pad):
    """Смуга вздовж відрізка a->b: рядки — t від −R (зовні) до +R (всередину), стовпці — s від −pad до L+pad."""
    L = float(np.hypot(*(b - a))); d = (b - a) / L
    nin = np.array([-d[1], d[0]])
    if np.dot(nin, cen - a) < 0: nin = -nin
    s = np.arange(-pad, L + pad + 1e-6, 1.0); t = np.arange(-R, R + 1e-6, 0.5)
    P = a[None, None, :] + s[None, :, None] * d[None, None, :] + t[:, None, None] * nin[None, None, :]
    g = sh.sample(P.reshape(-1, 2)).reshape(len(t), len(s))
    return g, s, t, L, d, nin


def robust_poly(x, y, deg, tol, iters=6):
    w = np.ones(len(x), bool)
    co = np.zeros(deg + 1)
    for _ in range(iters):
        if w.sum() <= deg + 1: break
        co = np.polyfit(x[w], y[w], deg)
        r = y - np.polyval(co, x)
        s = 1.4826 * np.median(np.abs(r[w] - np.median(r[w])))
        w = np.abs(r) <= max(tol, 2.5 * s)
    return co, w


def _edge_line(seg, phw, t, scale, lo_t=None, hi_t=None):
    """У вікні вздовж сторони: внутрішній край смуги поділок (за чергуванням) і лінія карти біля нього.
    lo_t, hi_t — де шукати найсильніше чергування (якщо вже відомо, де приблизно смуга)."""
    C = (seg * phw[None, :]).sum(1) / seg.shape[1]
    # згладжуємо впоперек на ~9 м: на детальних сканах штрихи всередині смуги видно окремо
    Aamp = cv2.GaussianBlur(np.abs(C).astype(np.float32).reshape(1, -1), (0, 0), max(2.0, 2 * 9.0 / scale)).ravel()
    i0 = 0 if lo_t is None else int(np.searchsorted(t, lo_t)); i1 = len(t) if hi_t is None else int(np.searchsorted(t, hi_t))
    if i1 - i0 < 4: return None
    im = i0 + int(Aamp[i0:i1].argmax()); amax = float(Aamp[im])
    if amax < 5: return None
    thr = 0.5 * amax; j = im
    while j < len(t) - 1 and Aamp[j] >= thr: j += 1
    if j >= len(t) - 1: return None
    edge = t[j - 1] + (Aamp[j - 1] - thr) / (Aamp[j - 1] - Aamp[j] + 1e-9) * 0.5
    # лінія карти: перший виразний темний рядок (середнє вздовж вікна) від внутрішнього краю смуги всередину
    mprof = cv2.GaussianBlur(seg.mean(1).astype(np.float32).reshape(1, -1), (0, 0), 1.0).ravel()
    lo, hi = np.searchsorted(t, edge - 3.0 / scale), np.searchsorted(t, edge + 24.0 / scale)
    loc = [q for q in range(max(lo, 1), min(hi, len(t) - 1)) if mprof[q] >= mprof[q - 1] and mprof[q] > mprof[q + 1]]
    if not loc: return None
    top = max(mprof[q] for q in loc)
    jj = next(q for q in loc if mprof[q] >= 0.6 * top)
    den = mprof[jj - 1] - 2 * mprof[jj] + mprof[jj + 1]
    line = t[jj] + (0.5 * (mprof[jj - 1] - mprof[jj + 1]) / den * 0.5 if den < 0 else 0)
    return edge, line, t[im]


STEP8 = 8      # усереднення вздовж сторони перед простежуванням лінії, px


def side(sh, name, cen, R):
    """Лінія карти вздовж сторони рамки.
    1) Грубо — за чергуванням поділок у вікнах по чотири хвилини (парабола): де приблизно смуга.
    2) Точно — простежування: лінія карти й зовнішня лінія смуги — дві суцільні темні лінії на сталій відстані
       (ширина смуги); штрихи всередині смуги є лише в заштрихованих відрізках, а малюнок карти випадковий. Шукаємо
       плавну криву t(s), уздовж якої темні і сама лінія, і лінія на ширину смуги зовні (динамічне програмування).
       Так лінію видно й біля кутів, і на хвилястих сканах, де парабола не годиться."""
    A, B, minutes = SIDES[name]
    a, b = sh.c[A].astype(float), sh.c[B].astype(float)
    g, s, t, L, d, nin = rectify(sh, a, b, cen, R, 0)
    scale = sh.mpp * 0.674                               # метрів на місцевості на піксель скана
    Wb0 = 105.0 / scale                                  # ширина смуги поділок (≈ 1,4 мм на папері)
    paper = float(np.percentile(g, 92))
    D = np.clip(paper - g, 0, None)
    Lm = L / minutes; P = 2 * Lm
    ph = np.exp(-2j * np.pi * s / P)
    cs, ln = [], []
    for k in np.arange(2.0, minutes - 2 + 1e-6, 0.5):
        i0, i1 = int(round((k - 2) * Lm)), int(round((k + 2) * Lm))
        r = _edge_line(D[:, i0:i1], ph[i0:i1], t, scale)
        if r: cs.append(k * Lm); ln.append(r[1])
    if len(cs) < 8: return None
    cs, ln = np.array(cs), np.array(ln)
    # викиди: точка далеко від медіани сусідів (±1,5 хвилини)
    ok = np.ones(len(cs), bool)
    for i in range(len(cs)):
        nb = np.abs(cs - cs[i]) <= 1.5 * Lm
        ok[i] = abs(ln[i] - np.median(ln[nb])) <= max(2.0, 0.25 * Wb0)
    cs, ln = cs[ok], ln[ok]
    if len(cs) < 8: return None

    def coarse(sv):
        """Груба крива: місцева лінійна підгонка (±2,5 хвилини); за межами даних — продовження."""
        sv = np.atleast_1d(np.asarray(sv, float)); out = np.zeros(len(sv))
        for i, x in enumerate(sv):
            xr = float(np.clip(x, cs[0], cs[-1]))
            dist = np.abs(cs - xr) / (2.5 * Lm); wgt = np.where(dist < 1, (1 - dist ** 3) ** 3, 0.0)
            if (wgt > 0).sum() < 3: dist = np.abs(cs - xr) / (6 * Lm); wgt = np.where(dist < 1, (1 - dist ** 3) ** 3, 0.0)
            Amat = np.stack([np.ones_like(cs), cs - xr], 1) * wgt[:, None] ** 0.5
            sol, *_ = np.linalg.lstsq(Amat, ln * wgt ** 0.5, rcond=None)
            out[i] = sol[0] + sol[1] * (x - xr)
        return out
    # усереднення вздовж сторони по STEP8 px
    n8 = D.shape[1] // STEP8
    D8 = D[:, :n8 * STEP8].reshape(D.shape[0], n8, STEP8).mean(2)
    D8 = cv2.GaussianBlur(D8.astype(np.float32), (0, 0), sigmaX=2.0, sigmaY=1.0)     # уздовж ~16 px, впоперек 0,5 px
    s8 = (np.arange(n8) + 0.5) * STEP8
    tc = coarse(s8)
    # запобіжник: якщо місцева крива десь далеко відходить від загальної параболи (понад 0,6 ширини смуги), там їй
    # не віримо (біля кута у вікно міг потрапити малюнок карти з тим самим періодом) і беремо параболу
    co_g, _ = robust_poly(cs / L - 0.5, ln, 2, 2.0)
    tg = np.polyval(co_g, s8 / L - 0.5)
    tc = np.where(np.abs(tc - tg) > 0.6 * Wb0, tg, tc)
    half = 2.0                                           # відліків на піксель упоперек
    # ширина смуги: відстань, за якої пара «лінія + лінія зовні» найтемніша біля грубої кривої
    best = (-1, Wb0)
    for wv in np.arange(0.8 * Wb0, 1.2 * Wb0 + 1e-6, 0.5):
        k = int(round(wv * half)); sc = 0.0
        for j in range(0, n8, 4):
            i0 = int(np.searchsorted(t, tc[j] - 0.6 * Wb0)); i1 = int(np.searchsorted(t, tc[j] + 0.6 * Wb0))
            if i0 - k < 0 or i1 > len(t) or i1 - i0 < 3: continue
            sc += float(np.minimum(D8[i0:i1, j], D8[i0 - k:i1 - k, j]).max())
        if sc > best[0]: best = (sc, wv)
    Wb = best[1]; kW = int(round(Wb * half))
    # відгук пари й динамічне програмування вздовж сторони
    Pr = np.full_like(D8, -1e3)
    Pr[kW:, :] = np.minimum(D8[kW:, :], D8[:-kW, :])
    win = 0.42 * Wb0                                     # коридор довкола грубої кривої: вужчий за пів смуги, інакше
                                                         # замість пари «лінія карти + зовнішня лінія» знайшлась би пара
                                                         # «малюнок карти + лінія карти» на ширину смуги глибше
    for j in range(n8):
        Pr[(t < tc[j] - win) | (t > tc[j] + win), j] = -1e3
    lam = 0.6 * float(np.percentile(Pr[Pr > -1e2], 90)) / half        # штраф за злам, на піксель упоперек
    nt = len(t); score = Pr[:, 0].copy(); back = np.zeros((nt, n8), np.int16)
    for j in range(1, n8):
        cand = np.stack([np.roll(score, sh_) - lam * abs(sh_) / half for sh_ in (-2, -1, 0, 1, 2)])
        cand[0, -2:] = -1e9; cand[1, -1:] = -1e9; cand[3, :1] = -1e9; cand[4, :2] = -1e9
        arg = cand.argmax(0); score = cand.max(0) + Pr[:, j]; back[:, j] = arg - 2
    path = np.zeros(n8, np.int32); path[-1] = int(score.argmax())
    for j in range(n8 - 1, 0, -1):
        path[j - 1] = path[j] - back[path[j], j]         # np.roll(score, k)[i] = score[i − k]
    # субпіксельне уточнення в кожному стовпці й згладження вздовж
    tl = np.zeros(n8)
    for j in range(n8):
        i = int(np.clip(path[j], 1, nt - 2)); col = D8[:, j]
        den = col[i - 1] - 2 * col[i] + col[i + 1]
        off = 0.5 * (col[i - 1] - col[i + 1]) / den if den < -1e-3 else 0.0
        tl[j] = t[i] + float(np.clip(off, -1.0, 1.0)) * 0.5          # не далі сусіднього відліку (0,5 px)
    # згладження вздовж: спершу медіана (окремі стовпці з підписами чи плямами), потім середнє на ~0,4 хвилини
    km = 9
    pad = np.pad(tl, km // 2, mode='edge')
    tl_m = np.array([np.median(pad[j:j + km]) for j in range(n8)])
    kk = max(3, int(round(0.4 * Lm / STEP8)) | 1)
    tl_s = cv2.blur(np.pad(tl_m, kk, mode='edge').astype(np.float32).reshape(1, -1), (kk, 1)).ravel()[kk:-kk]
    js = np.arange(minutes + 1) * Lm
    tj = np.interp(js, s8, tl_s)
    # кінці: продовження найближчого відрізка (стійка пряма через першу й останню хвилини з половиною)
    m1 = max(6, int(round(1.5 * Lm / STEP8)))
    c0, _ = robust_poly(s8[:m1], tl_m[:m1], 1, 0.6); c1, _ = robust_poly(s8[-m1:], tl_m[-m1:], 1, 0.6)
    tj[0] = np.polyval(c0, 0.0); tj[-1] = np.polyval(c1, L)
    tl = tl_m
    pd = np.array([Pr[int(np.clip(path[j], 0, nt - 1)), j] for j in range(n8)])
    dark = float(np.median(pd)); weak = float(np.mean(pd < 0.35 * dark))      # частка стовпців, де пари ліній майже не видно
    rep = dict(windows=n8, line_inl=n8, line_rms=float(np.sqrt(np.mean((tl - tl_s) ** 2))),
               t0=float(tj[0]), tq1=float(np.interp(L / 4, js, tj)), tmid=float(np.interp(L / 2, js, tj)), tq3=float(np.interp(3 * L / 4, js, tj)), tL=float(tj[-1]),
               edge_minus_line=float(Wb), coarse_n=len(cs), dark=dark, weak=weak)
    return dict(a=a, d=d, nin=nin, js=js, tj=tj, L=L, minutes=minutes, rep=rep, s8=s8, tl=tl, t=t, D8=D8)


def t_of(S, s):
    """Лінія карти t(s): ламана через позначки хвилин; за межами — продовження крайнього відрізка."""
    s = np.asarray(s, float); js, tj = S['js'], S['tj']
    out = np.interp(s, js, tj)
    lo = s < js[0]; hi = s > js[-1]
    out = np.where(lo, tj[0] + (s - js[0]) * (tj[1] - tj[0]) / (js[1] - js[0]), out)
    out = np.where(hi, tj[-1] + (s - js[-1]) * (tj[-1] - tj[-2]) / (js[-1] - js[-2]), out)
    return out


def dt_of(S, s):
    js, tj = S['js'], S['tj']
    i = int(np.clip(np.searchsorted(js, float(s)) - 1, 0, len(js) - 2))
    return (tj[i + 1] - tj[i]) / (js[i + 1] - js[i])


def intersect(S1, S2, guess):
    """Перетин ліній карти двох сторін (кожна — крива t(s) у своїй системі): ітерації від записаного кута."""
    p = np.array(guess, float)
    for _ in range(30):
        out = []
        for S in (S1, S2):
            sv = float(np.dot(p - S['a'], S['d'])); tv = float(t_of(S, sv))
            q = S['a'] + sv * S['d'] + tv * S['nin']
            tang = S['d'] + float(dt_of(S, sv)) * S['nin']; tang /= np.hypot(*tang)
            out.append((q, tang))
        (q1, t1), (q2, t2) = out
        try: lam = np.linalg.solve(np.stack([t1, -t2], 1), q2 - q1)
        except np.linalg.LinAlgError: break
        pn = q1 + lam[0] * t1
        done = np.hypot(*(pn - p)) < 1e-4
        p = pn
        if done: break
    return p


def detect(sh):
    cen = (sh.c['nw'] + sh.c['ne'] + sh.c['sw'] + sh.c['se']) / 4
    R = max(30, int(round(270 / (sh.mpp * 0.674))))     # ≈ ±270 м на місцевості: кути можуть помилятись на ~100 м, смуга — ще 105 м
    S = {name: side(sh, name, cen, R) for name in SIDES}
    if any(v is None for v in S.values()): return None
    corners = {'nw': intersect(S['n'], S['w'], sh.c['nw']), 'ne': intersect(S['n'], S['e'], sh.c['ne']),
               'sw': intersect(S['s'], S['w'], sh.c['sw']), 'se': intersect(S['s'], S['e'], sh.c['se'])}
    # точки лінії карти вздовж кожної сторони: рівний поділ між знайденими кутами (за дугою вздовж випростаної осі)
    out = {}
    for name, (A, B, minutes) in SIDES.items():
        sd = S[name]
        sA = float(np.dot(corners[A] - sd['a'], sd['d'])); sB = float(np.dot(corners[B] - sd['a'], sd['d']))
        sj = sA + (sB - sA) * np.arange(minutes + 1) / minutes
        tj = t_of(sd, sj)
        pts = sd['a'][None, :] + sj[:, None] * sd['d'][None, :] + tj[:, None] * sd['nin'][None, :]
        pts[0] = corners[A]; pts[-1] = corners[B]
        out[name] = pts
        chord = corners[A][None, :] + (corners[B] - corners[A])[None, :] * (np.arange(minutes + 1) / minutes)[:, None]
        sd['rep']['bow'] = float(np.abs(((pts - chord) * sd['nin'][None, :]).sum(1)).max())
    shift = {k: (corners[k] - sh.c[k]).round(2).tolist() for k in corners}
    return dict(sides={k: v.round(3).tolist() for k, v in out.items()}, corners={k: v.round(3).tolist() for k, v in corners.items()},
                corner_shift_px=shift, report={k: S[k]['rep'] for k in S}, mpp=sh.mpp)


if __name__ == '__main__':
    out_path = sys.argv[1]
    want = sys.argv[2].split(',') if len(sys.argv) > 2 else M.BLOCK
    res = {}
    for sid in want:
        sh = M.load(sid)
        r = detect(sh)
        if r is None: print(sid, 'рамку не знайдено'); continue
        res[sid] = r
        print(sid, f'({sh.kind[:4]}, {sh.mpp * 0.674:.1f} м/px)', 'зсув кутів, px:', ' '.join(f"{k} {v[0]:+.1f},{v[1]:+.1f}" for k, v in r['corner_shift_px'].items()))
        for k, rep in r['report'].items():
            print(f"    {k}: шорсткість {rep['line_rms']:.2f} px; лінія відносно записаної хорди: {rep['t0']:+.1f} {rep['tq1']:+.1f} {rep['tmid']:+.1f} {rep['tq3']:+.1f} {rep['tL']:+.1f}; вигин {rep['bow']:.1f} px; ширина смуги {rep['edge_minus_line']:.1f} px; темність пари {rep['dark']:.0f}, слабких стовпців {rep['weak'] * 100:.0f} %")
    json.dump(res, open(out_path, 'w'))
