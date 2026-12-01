#!/usr/bin/env python3
"""Спільне для вимірів: аркуш Spezialkarte і моделі «довгота, широта → піксель скана».

  A — сітка трикутників Allmaps за старою прив'язкою (так аркуші показувались до виправлення; before.json);
  C — стара рамка (кути й середини сторін з before.json) з лінійним поділом довготи й широти всередині;
  F — нова рамка (frames.json: точка лінії карти на кожну хвилину) з лінійним поділом усередині (поверхня Кунса);
  G — F плюс поле поправки аркуша (fields.json) — те, що записує apply.py.
Відстані скрізь у метрах на місцевості; «зсув» — показано мінус насправді (схід, північ).
"""
import json, math, os, sys
import numpy as np, cv2

HERE = os.path.dirname(os.path.abspath(__file__))
FIX = os.path.dirname(HERE)                                   # scripts/georef/spezialkarte-fix
WORK = os.environ.get('SPFIX_WORK') or os.getcwd()            # робоча тека поза репозиторієм: дані OSM, проміжні виміри
GRAY = os.environ.get('SPFIX_GRAY') or os.path.join(WORK, 'gray')   # сірі скани аркушів (<аркуш>.npy, їх робить ../../spezialkarte-tiles/fetch.py)
FRAMES = os.environ.get('FRAMES') or os.path.join(FIX, 'frames.json')
FIELDS = os.environ.get('FIELDS') or os.path.join(FIX, 'fields.json')
BEFORE = os.path.join(FIX, 'before.json')                     # прив'язка й сітка Allmaps ДО виправлення (модель A, межі аркушів)
_cache = {}


def _json(path):
    if path not in _cache:
        _cache[path] = {k: v for k, v in json.load(open(path, encoding='utf-8')).items() if not k.startswith('_')}
    return _cache[path]


def before(): return _json(BEFORE)
def frames(): return _json(FRAMES)
def fields(): return _json(FIELDS)
def work(*parts): return os.path.join(WORK, *parts)


def load(sid, model=None):
    """Аркуш із потрібною моделлю: A — як було до виправлення, F — нова рамка, G — нова рамка плюс поле поправки."""
    sh = Sheet(sid, before()[sid], GRAY)
    if model in ('F', 'G'): sh.set_frame(frames()[sid])
    if model == 'G': sh.set_field(fields()[sid])
    return sh


R = 6378137.0
BLOCK = [f'{z}-{c}' for z in (13, 14, 15, 16) for c in ('XIX', 'XX', 'XXI')]


def merc(lon, lat):
    lon, lat = np.asarray(lon, float), np.asarray(lat, float)
    return np.stack([R * np.radians(lon), R * np.log(np.tan(np.pi / 4 + np.radians(lat) / 2))], -1)


def unmerc(m):
    return np.stack([np.degrees(m[..., 0] / R), np.degrees(2 * np.arctan(np.exp(m[..., 1] / R)) - np.pi / 2)], -1)


class Sheet:
    def __init__(self, sid, b, gray_dir):
        """b — запис аркуша з before.json: точки прив'язки [x, y, довгота, широта] і трикутники сітки Allmaps."""
        self.id = sid
        g = np.array(b['gcps'], float)
        self.px, self.geo = g[:, :2], g[:, 2:]
        self.kind = b.get('transformation') or 'polynomial'
        self.W, self.E = self.geo[:, 0].min(), self.geo[:, 0].max()
        self.S, self.N = self.geo[:, 1].min(), self.geo[:, 1].max()
        def at(lon, lat):
            d = np.hypot(self.geo[:, 0] - lon, self.geo[:, 1] - lat)
            i = int(d.argmin())
            return self.px[i] if d[i] < 1e-4 else None
        ml, mt = (self.W + self.E) / 2, (self.S + self.N) / 2
        self.c = dict(sw=at(self.W, self.S), se=at(self.E, self.S), nw=at(self.W, self.N), ne=at(self.E, self.N),
                      s=at(ml, self.S), n=at(ml, self.N), w=at(self.W, mt), e=at(self.E, mt))
        tri = np.array(b['triangles'], float)
        self.tp = tri[:, :, :2]
        m = tri[:, :, 2:]
        self.mc = m.reshape(-1, 2).mean(0)
        self.B = np.stack([np.linalg.inv(np.vstack([(t - self.mc).T, np.ones(3)])) for t in m])
        self.gray = np.load(os.path.join(gray_dir, f'{sid}.npy'), mmap_mode='r')
        self.H, self.Wpx = self.gray.shape
        self.mpp = math.sqrt(sum(abs(np.linalg.det(np.vstack([(t - self.mc).T, np.ones(3)]))) for t in m) / sum(abs(np.linalg.det(np.vstack([t.T, np.ones(3)]))) for t in self.tp))

    # A: сітка Allmaps
    def px_A(self, m):
        q = np.c_[m - self.mc, np.ones(len(m))]
        lam = np.einsum('tij,nj->tni', self.B, q)
        k = lam.min(2).argmax(0)
        best = lam[k, np.arange(len(m))]
        return np.einsum('ni,nij->nj', best, self.tp[k])

    # C: лінійно за довготою й широтою всередині рамки (поверхня Кунса; сторони — параболи через 3 точки або відрізки)
    @staticmethod
    def _side(p0, pm, p1, t):
        t = t[:, None]
        if pm is None: return p0 + (p1 - p0) * t
        return 2 * (t - 0.5) * (t - 1) * p0 - 4 * t * (t - 1) * pm + 2 * t * (t - 0.5) * p1

    def px_C(self, m):
        ll = unmerc(m)
        u = (ll[:, 0] - self.W) / (self.E - self.W); v = (ll[:, 1] - self.S) / (self.N - self.S)
        c = self.c
        Bm, Tp = self._side(c['sw'], c['s'], c['se'], u), self._side(c['nw'], c['n'], c['ne'], u)
        Lf, Rt = self._side(c['sw'], c['w'], c['nw'], v), self._side(c['se'], c['e'], c['ne'], v)
        U, V = u[:, None], v[:, None]
        return (1 - V) * Bm + V * Tp + (1 - U) * Lf + U * Rt - ((1 - U) * (1 - V) * c['sw'] + U * (1 - V) * c['se'] + (1 - U) * V * c['nw'] + U * V * c['ne'])

    # F: нова рамка (точки лінії карти на кожній хвилині, frame.py) з лінійним поділом довготи й широти всередині
    def set_frame(self, fr, shift=(0.0, 0.0)):
        """fr — запис аркуша з frames*.json; shift — на скільки градусів зсунути рамку (довгота, широта)."""
        self.fr = {k: np.array(v, float) for k, v in fr['sides'].items()}
        self.fshift = shift

    @staticmethod
    def _curve(pts, t):
        n = len(pts) - 1
        x = np.clip(t, -0.05, 1.05) * n
        i = np.clip(np.floor(x).astype(int), 0, n - 1)
        f = (x - i)[:, None]
        return pts[i] * (1 - f) + pts[i + 1] * f

    def px_F(self, m):
        ll = unmerc(m)
        u = (ll[:, 0] - self.fshift[0] - self.W) / (self.E - self.W); v = (ll[:, 1] - self.fshift[1] - self.S) / (self.N - self.S)
        f = self.fr
        Bm, Tp, Lf, Rt = self._curve(f['s'], u), self._curve(f['n'], u), self._curve(f['w'], v), self._curve(f['e'], v)
        U, V = u[:, None], v[:, None]
        sw, se, nw, ne = f['s'][0], f['s'][-1], f['n'][0], f['n'][-1]
        return (1 - V) * Bm + V * Tp + (1 - U) * Lf + U * Rt - ((1 - U) * (1 - V) * sw + U * (1 - V) * se + (1 - U) * V * nw + U * V * ne)

    # G: нова рамка плюс поле поправки аркуша (fields.py): D(u, v) = a + gu·(u − ½) + gv·(v − ½), метри (схід, північ)
    def set_field(self, f):
        self.field = (np.array(f['a'], float), np.array(f['gu'], float), np.array(f['gv'], float))

    def px_G(self, m):
        ll = unmerc(m)
        u = (ll[:, 0] - self.W) / (self.E - self.W); v = (ll[:, 1] - self.S) / (self.N - self.S)
        a, gu, gv = self.field
        D = a[None, :] + gu[None, :] * (u[:, None] - 0.5) + gv[None, :] * (v[:, None] - 0.5)
        k = np.cos(np.radians(ll[:, 1]))[:, None]
        return self.px_F(m + D / k)          # вміст, що насправді лежить у точці m, намальовано там, куди рамка кладе m + D

    def uv(self, m):
        ll = unmerc(m)
        return (ll[:, 0] - self.W) / (self.E - self.W), (ll[:, 1] - self.S) / (self.N - self.S)

    def sample(self, px):
        """Сірий тон у точках px (N×2, неперервні координати скана) — білінійно."""
        x0 = int(max(0, math.floor(px[:, 0].min()) - 2)); x1 = int(min(self.Wpx, math.ceil(px[:, 0].max()) + 3))
        y0 = int(max(0, math.floor(px[:, 1].min()) - 2)); y1 = int(min(self.H, math.ceil(px[:, 1].max()) + 3))
        if x1 - x0 < 3 or y1 - y0 < 3: return None
        win = np.ascontiguousarray(self.gray[y0:y1, x0:x1])
        n = len(px); cols = 8192; rows = -(-n // cols)       # cv2.remap не бере мапи, ширші за 32767
        mx = np.full(rows * cols, -10, np.float32); my = np.full(rows * cols, -10, np.float32)
        mx[:n] = px[:, 0] - x0 - 0.5; my[:n] = px[:, 1] - y0 - 0.5
        out = cv2.remap(win, mx.reshape(rows, cols), my.reshape(rows, cols), cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT, borderValue=255)
        return out.ravel()[:n].astype(np.float32)
