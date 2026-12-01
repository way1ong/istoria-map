#!/usr/bin/env python3
"""Зсув аркуша старої мапи відносно сучасних доріг і колій: складання поперечних профілів.

Для кожного шматка сучасної лінії (≈250 м) рахуємо профіль старої мапи впоперек (±T м): середній тон уздовж шматка
на кожній відстані t від лінії. З профілю робимо «лінійність» (смуга завширшки 10–40 м, темна чи світла — дорога в
полі темна, вулиця в селі світла між темними кварталами). Якщо мапу показано зі зсувом E (схід, північ), слід лінії
лежить на відстані t = n·E, де n — нормаль до шматка. Тому профілі шматків з однаковою нормаллю можна просто додати,
а потім для кожного можливого E зібрати суму S(E) = Σ Q_n(n·E). Тисячі шматків різних напрямків дають гострий пік у
справжньому зсуві, а випадкові збіги (підписи, штриховка, нові вулиці) розмазуються.

Аркуш ділимо на клітинки (CU × CV): для кожної є своя поверхня S(E), тож видно, чи зсув однаковий по всьому аркушу.

Запуск: python3 -I stack.py <аркуш> <A|C|F|G> <вихідний .npz> [види через кому]   (CELLS=12,8 — дрібніші клітинки)
"""
import json, math, os, sys
import numpy as np, cv2
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import measure as M

T = 240.0; STEP_T = 2.0; STEP_S = 10.0; CHUNK = 250.0
TS = np.arange(-T, T + 1e-6, STEP_T)
NB = 90                      # кошиків напрямку нормалі (по 2°)
CU, CV = (int(v) for v in os.environ.get('CELLS', '6,4').split(','))    # клітинок по довготі й широті
EMAX = 200.0; ESTEP = 4.0    # сітка можливих зсувів
EG = np.arange(-EMAX, EMAX + 1e-6, ESTEP)


def load_chunks(kinds):
    idx = json.load(open(M.work('lines.json')))
    raw = np.fromfile(M.work('lines.bin'), dtype=np.float64).reshape(-1, 2)
    out = []
    for r in idx:
        if r['k'] not in kinds: continue
        ll = raw[r['o']:r['o'] + r['n']]
        m = M.merc(ll[:, 0], ll[:, 1]); k = math.cos(math.radians(ll[0, 1]))
        seg = np.hypot(*np.diff(m, axis=0).T) * k
        s = np.r_[0, np.cumsum(seg)]
        if s[-1] < CHUNK * 0.6: continue
        n = max(1, int(round(s[-1] / CHUNK)))
        for i in range(n):
            a, b = s[-1] * i / n, s[-1] * (i + 1) / n
            ss = np.arange(a, b + 1e-6, STEP_S)
            if len(ss) < 8: continue
            pts = np.stack([np.interp(ss, s, m[:, 0]), np.interp(ss, s, m[:, 1])], 1)
            d = np.gradient(pts, axis=0); d /= np.hypot(d[:, 0], d[:, 1])[:, None] + 1e-12
            out.append((r['k'], pts, d, k))
    return out


def main():
    sid, mname, out_path = sys.argv[1:4]
    kinds = tuple(sys.argv[4].split(',')) if len(sys.argv) > 4 else ('rail', 'major', 'minor')
    sh = M.load(sid, mname)
    sh.gray = np.ascontiguousarray(sh.gray)          # увесь аркуш у пам'ять
    model = getattr(sh, 'px_' + mname)
    chs = load_chunks(kinds)
    cen = np.array([c[1][len(c[1]) // 2] for c in chs])
    u, v = sh.uv(cen)
    keep = np.where((u > 0.01) & (u < 0.99) & (v > 0.01) & (v < 0.99))[0]
    Q = np.zeros((CU * CV, NB, len(TS)), np.float32); cnt = np.zeros((CU * CV, NB), np.int32)
    Qk = {k: np.zeros((NB, len(TS)), np.float32) for k in kinds}
    g = sh.gray; H, Wpx = g.shape
    for start in range(0, len(keep), 400):
        batch = keep[start:start + 400]
        P = []; shapes = []
        for i in batch:
            _, pts, tan, k = chs[i]
            nrm = np.stack([-tan[:, 1], tan[:, 0]], 1)
            P.append((pts[:, None, :] + nrm[:, None, :] * (TS[None, :, None] / k)).reshape(-1, 2)); shapes.append(len(pts))
        px = model(np.concatenate(P))
        n = len(px); cols = 8192; rows = -(-n // cols)
        mx = np.full(rows * cols, -10, np.float32); my = np.full(rows * cols, -10, np.float32)
        mx[:n] = px[:, 0] - 0.5; my[:n] = px[:, 1] - 0.5
        vals = cv2.remap(g, mx.reshape(rows, cols), my.reshape(rows, cols), cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT, borderValue=255).ravel()[:n].astype(np.float32)
        o = 0
        for i, npts in zip(batch, shapes):
            prof = vals[o:o + npts * len(TS)].reshape(npts, len(TS)).mean(0); o += npts * len(TS)
            p2 = prof.reshape(1, -1)
            r = np.abs(cv2.GaussianBlur(p2, (0, 0), 6.0 / STEP_T) - cv2.GaussianBlur(p2, (0, 0), 25.0 / STEP_T)).ravel()
            sd = r.std()
            if sd < 0.5: continue                                    # порожнє місце: нічого не намальовано
            q = np.clip((r - r.mean()) / sd, -1.0, 4.0)
            kind, pts, tan, k = chs[i]
            tn = tan[len(tan) // 2]; nx, ny = -tn[1], tn[0]
            ang = math.atan2(ny, nx)
            if ang < 0: ang += math.pi; q = q[::-1]                  # нормаль і −нормаль — те саме з t -> −t
            if ang >= math.pi: ang -= math.pi; q = q[::-1]
            b = min(NB - 1, int(ang / math.pi * NB))
            cell = min(CU - 1, int(u[i] * CU)) + CU * min(CV - 1, int(v[i] * CV))
            Q[cell, b] += q; cnt[cell, b] += 1; Qk[kind][b] += q
    np.savez_compressed(out_path, Q=Q, cnt=cnt, **{'Q_' + k: a for k, a in Qk.items()}, kinds=np.array(kinds), n=len(keep))
    print(sid, mname, 'шматків', len(keep), 'з профілем', int(cnt.sum()))


def surface(Qb):
    """S(E) на сітці EG × EG з профілів за кошиками напрямку: Qb (NB, len(TS))."""
    S = np.zeros((len(EG), len(EG)), np.float32)       # [iy (північ), ix (схід)]
    EX, EY = np.meshgrid(EG, EG)
    for b in range(NB):
        if not Qb[b].any(): continue
        ang = (b + 0.5) / NB * math.pi
        t = EX * math.cos(ang) + EY * math.sin(ang)
        S += np.interp(t.ravel(), TS, Qb[b]).reshape(S.shape)
    return S


def peak(S):
    iy, ix = np.unravel_index(int(S.argmax()), S.shape)
    def sub(a, b, c):
        d = a - 2 * b + c
        return 0.0 if d == 0 else 0.5 * (a - c) / d
    e = EG[ix] + (sub(S[iy, ix - 1], S[iy, ix], S[iy, ix + 1]) * ESTEP if 0 < ix < S.shape[1] - 1 else 0)
    n = EG[iy] + (sub(S[iy - 1, ix], S[iy, ix], S[iy + 1, ix]) * ESTEP if 0 < iy < S.shape[0] - 1 else 0)
    z = (S[iy, ix] - S.mean()) / (S.std() + 1e-9)
    yy, xx = np.mgrid[:S.shape[0], :S.shape[1]]
    far = np.hypot((yy - iy) * ESTEP, (xx - ix) * ESTEP) > 40
    ratio = float((S[far].max() - S.mean()) / (S[iy, ix] - S.mean() + 1e-9))
    return float(e), float(n), float(z), ratio


if __name__ == '__main__':
    main()
