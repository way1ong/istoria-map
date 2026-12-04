#!/usr/bin/env python3
"""Spezialkarte 1:75 000 → власні тайли XYZ 512 px (Web Mercator), зуми ZMIN–ZMAX, AVIF у відтінках сірого.

Навіщо: оригінали аркушів у повній якості застосунок показує з серверів IIIF бібліотек через Allmaps; без
мережі вони доступні лише на збережених ділянках, а шматок сервера IOS важить ~450 КБ (з них 411 КБ — вбудований
профіль сканера). Власні тайли того самого зображення важать у десятки разів менше, тож аркуші довкола Göd, Vác
і Dunakeszi лежать у репозиторії готовим пакетом (public/tiles/spezialkarte, поле tiles серії в
data/map-series.json): застосунок показує їх замість Allmaps і з мережею, і без неї.

Тайли мають лягати точно так, як ці аркуші намалював би Allmaps за прив'язкою з public/georef: він і далі малює
сусідні аркуші, а без пакета — й ці (зі збережених ділянок). Тому:
- Allmaps не рахує перетворення прив'язки для кожної точки: він ділить аркуш на трикутники з вершинами в точках
  прив'язки й рамки, у вершинах рахує перетворення точно, а всередині трикутника кладе зображення лінійно. Тайли
  рахуються за тією самою сіткою: її дає сама бібліотека (mesh.mjs → mesh.json: вершини в пікселях скана й у метрах
  Web Mercator). З 1.12.2026 точок прив'язки в аркушах блоку по 160 (рамка на кожну хвилину й сітка всередині, див.
  ../spezialkarte-fix), трикутників у рамці — по 228, і сітка відходить від моделі прив'язки щонайбільше на 15 м
  (раніше точок було 4–8, трикутників 2–14, а відхилення сягало 75 м);
- де сусідні аркуші показують спільну смужку місцевості (рамки сусідів після уточнення місцями накладаються, до
  95 м), зверху лишається детальніший скан;
- координати скана неперервні: піксель (0, 0) займає квадрат від 0 до 1 (див. примітку в render);
- сірий тон — та сама формула, що в шейдері Allmaps (рахується в fetch.py разом із профілем сканера).

Перерахунок — фільтр Ланцоша; різкість — нерізке маскування, як у тайлах генеральної мапи (сигма 1 px, сила 1,
поріг 5 рівнів): лише підсилює наявні краї ліній і літер, зерно паперу не чіпає, нічого не домальовує.
Нижчі зуми — зменшення чотирьох дочірніх тайлів. Тайли покривають увесь прямокутник блоку аркушів (як їх
рахує MapLibre за bounds), порожні — прозорі, тож сервер ніколи не відповідає 404.

Розмір тайла в пікселях різний: тайл зберігається з тією роздільністю, яку справді має скан під ним (із запасом
10 %), кроком 64 px, але не більше 512 px. На зумі 14 клітинка тайла — 1650 м; скани IOS мають 4,8 м на піксель
(тайл 384 px) або 3,1 м (512 px), скани NYPL — 9,7 м (вистачило б 192 px; на зумі 13 — 384 px). MapLibre розтягує
зображення тайла на його клітинку незалежно від розміру, тож на вигляд різниці немає, а обсяг пакета й пам'ять
графіки майже вдвічі менші, ніж якби дрібніші скани штучно збільшувати до 512 px. Виняток — найбільший зум:
там тайл не менший за 384 px (--floor), бо на екрані його розтягують у рази, і на грубій сітці після підвищення
різкості видно «східчасті» краї (а збільшення фільтром Ланцоша дає чистіші лінії, ніж розтягування на екрані);
різкість на такій сітці — половинної сили. Нижчі зуми зменшуються з цих тайлів до розміру за сканом.

Запуск (скани спершу завантажує fetch.py у ту саму робочу теку):
  python3 -I sptiles.py <робоча тека> <тека тайлів> [--zmax 14] [--zmin 9] [--q 55] [--qlow 45] [--jobs 4] [--sheets 15-XX,14-XX]
  python3 -I sptiles.py <робоча тека> <тека> --one z/x/y     (один тайл у PNG, для перевірки)
Перед цим, якщо змінилась прив'язка чи версія Allmaps: node mesh.mjs (оновлює mesh.json).
Наприкінці друкує bounds, minzoom, maxzoom, tileSize і перелік аркушів — для поля tiles у data/map-series.json.
"""
import argparse, json, math, os, sys
from multiprocessing import Pool
import numpy as np, cv2
from PIL import Image

Image.MAX_IMAGE_PIXELS = None
HERE = os.path.dirname(os.path.abspath(__file__))
GEOREF = os.path.join(HERE, '..', '..', '..', 'public', 'georef', 'spezialkarte-75000.json')
MESH = os.path.join(HERE, 'mesh.json')
BLOCK = [f'{z}-{c}' for z in (13, 14, 15, 16) for c in ('XIX', 'XX', 'XXI')]
T = 512  # клітинка тайла (поле tileSize серії) і найбільший розмір зображення тайла в пікселях
R = 6378137.0
C = 2 * math.pi * R
PAPER = 222  # тон під прозорими пікселями, щоб стиснення не давало темної облямівки
MARGIN = 4   # запас довкола тайла в його пікселях: різкість біля країв рахується за справжніми сусідами

ap = argparse.ArgumentParser()
ap.add_argument('work'); ap.add_argument('out')
ap.add_argument('--zmax', type=int, default=14); ap.add_argument('--zmin', type=int, default=9)
ap.add_argument('--split', type=int, default=11); ap.add_argument('--q', type=int, default=55)
ap.add_argument('--qlow', type=int, default=45, help='якість AVIF для зумів, менших за zmax')
ap.add_argument('--speed', type=int, default=6); ap.add_argument('--jobs', type=int, default=4)
ap.add_argument('--one'); ap.add_argument('--fmt', default='avif')
ap.add_argument('--sheets', default=','.join(BLOCK))
ap.add_argument('--floor', type=int, default=384, help='найменший розмір зображення тайла найбільшого зуму, px')
ap.add_argument('--usm', default='1.0,1.0,5', help='підвищення різкості «сигма,сила,поріг», 0 — без нього')
A = ap.parse_args()
USM = tuple(float(v) for v in A.usm.split(',')) if A.usm != '0' else None
WANT = [s for s in A.sheets.split(',') if s]


def merc(lon, lat):
    lon, lat = np.asarray(lon, float), np.asarray(lat, float)
    return np.stack([R * np.radians(lon), R * np.log(np.tan(np.pi / 4 + np.radians(lat) / 2))], -1)


class Sheet:
    """Аркуш: сітка трикутників Allmaps (скан ↔ Web Mercator), сірий скан (читається з диска частинами)."""

    def __init__(self, sid, it, mesh):
        self.id = sid
        src = it['target']['source']
        self.W, self.H = int(src['width']), int(src['height'])
        if (mesh['width'], mesh['height']) != (self.W, self.H): raise SystemExit(f'{sid}: mesh.json застарів (розмір скана), запустіть mesh.mjs')
        geo = np.array([g['geometry']['coordinates'] for g in it['body']['features']], float)
        self.lonlat = (geo[:, 0].min(), geo[:, 1].min(), geo[:, 0].max(), geo[:, 1].max())
        tri = np.array(mesh['triangles'], float)          # (n, 3, 4): x, y скана; X, Y Web Mercator
        self.tp = tri[:, :, :2]                           # вершини в пікселях скана
        m = tri[:, :, 2:]
        self.c = m.reshape(-1, 2).mean(0)                 # зсув, щоб числа були невеликі (на результат не впливає)
        m = m - self.c
        self.bbox = tuple((m.reshape(-1, 2).min(0) + self.c).tolist() + (m.reshape(-1, 2).max(0) + self.c).tolist())
        # барицентричні координати точки мапи в кожному трикутнику: λ = B · (X, Y, 1)
        self.B = np.stack([np.linalg.inv(np.vstack([t.T, np.ones(3)])) for t in m])
        self.tmin, self.tmax, self.tcen = m.min(1), m.max(1), m.mean(1)   # рамки й центри трикутників (для відбору)
        area_m = sum(abs(np.linalg.det(np.vstack([t.T, np.ones(3)]))) for t in m)
        area_p = sum(abs(np.linalg.det(np.vstack([t.T, np.ones(3)]))) for t in self.tp)
        self.mpp = float(math.sqrt(area_m / area_p))      # метрів Web Mercator на піксель скана
        self._gray = None

    def locate(self, m):
        """Web Mercator (N×2, метри) → (пікселі скана N×2, чи точка в рамці аркуша N).
        У трикутнику перетворення лінійне; точку поза всіма трикутниками (за рамкою — поля аркуша) рахуємо
        продовженням трикутника, у якому вона лежить «найглибше»: поля потрібні лише як сусідні пікселі для
        підвищення різкості. Трикутників в аркуші сотні (точки прив'язки стоять густо), тому беремо лише ті, що
        зачіпають прямокутник запитаних точок."""
        p = m - self.c
        lo, hi = p.min(0), p.max(0); pad = 0.05 * float((hi - lo).max()) + 50.0
        lo, hi = lo - pad, hi + pad
        sel = np.where((self.tmax[:, 0] >= lo[0]) & (self.tmin[:, 0] <= hi[0]) & (self.tmax[:, 1] >= lo[1]) & (self.tmin[:, 1] <= hi[1]))[0]
        if len(sel) > 4:
            # довгі вузькі трикутники біля рамки мають великі рамки: лишаємо ті, що справді перетинають прямокутник
            # (розділяльна вісь: якщо всі кути прямокутника лежать по зовнішній бік якоїсь сторони трикутника — не перетинає)
            cor = np.array([[lo[0], lo[1]], [hi[0], lo[1]], [hi[0], hi[1]], [lo[0], hi[1]]])
            lam = np.einsum('tij,cj->tci', self.B[sel], np.c_[cor, np.ones(4)])       # (трикутники, 4 кути, 3 координати)
            sel = sel[~(lam.max(1) < 0).any(1)]
        if len(sel) == 0: sel = np.array([int(np.hypot(*(self.tcen - (lo + hi) / 2).T).argmin())])
        q = np.c_[p, np.ones(len(p))]
        deep = np.full(len(p), -np.inf); px = np.zeros((len(p), 2))
        for t in sel:
            lam = q @ self.B[t].T                          # (точки, 3)
            d = lam.min(1); up = d > deep
            if up.any(): px[up] = lam[up] @ self.tp[t]; deep[up] = d[up]
        return px, deep >= -1e-9

    @property
    def gray(self):
        if self._gray is None:
            self._gray = np.load(os.path.join(A.work, 'gray', f'{self.id}.npy'), mmap_mode='r')
            if self._gray.shape != (self.H, self.W): raise SystemExit(f'{self.id}: скан {self._gray.shape[::-1]}, у прив\'язці {(self.W, self.H)}')
        return self._gray


def load_sheets():
    items = {it['id'].rsplit('#', 1)[-1]: it for it in json.load(open(GEOREF, encoding='utf-8'))['items']}
    mesh = json.load(open(MESH, encoding='utf-8'))['sheets']
    miss = [s for s in WANT if s not in mesh]
    if miss: raise SystemExit(f'У mesh.json немає аркушів {miss}: запустіть node mesh.mjs {",".join(WANT)}')
    return [Sheet(s, items[s], mesh[s]) for s in WANT]


SHEETS = load_sheets()
BOUNDS = [float(min(s.lonlat[0] for s in SHEETS)), float(min(s.lonlat[1] for s in SHEETS)), float(max(s.lonlat[2] for s in SHEETS)), float(max(s.lonlat[3] for s in SHEETS))]  # w, s, e, n


def mx(lon, z): return (lon + 180) / 360 * 2 ** z
def my(lat, z): return (1 - math.log(math.tan(math.pi / 4 + math.radians(lat) / 2)) / math.pi) / 2 * 2 ** z
def cover(z):
    w, s, e, n = BOUNDS
    return (math.floor(mx(w, z)), math.ceil(mx(e, z)), math.floor(my(n, z)), math.ceil(my(s, z)))  # x0, x1 (не включно), y0, y1


def sharpen(g, k=1.0):
    """Нерізке маскування: підсилює наявні краї; поріг гасить підсилення дрібного зерна паперу.
    k — частка звичайної сили (для тайлів, які рахуються на дрібнішій сітці, ніж дає скан)."""
    sigma, amount, thr = USM
    Y = g.astype(np.float32)
    d = Y - cv2.GaussianBlur(Y, (0, 0), sigma)
    if thr > 0: d *= np.clip((np.abs(d) - thr) / thr, 0, 1)
    return np.clip(np.rint(Y + amount * k * d), 0, 255).astype(np.uint8)


def tile_px(z, mpp):
    """Розмір тайла в пікселях для скана з роздільністю mpp (метри Web Mercator на піксель): із запасом 10 %, крок 64."""
    need = (C / 2 ** z) / mpp * 1.1
    return int(min(T, max(192, math.ceil(need / 64) * 64)))


def render(z, x, y):
    """Тайл найбільшого зуму: ((S, S, 2) uint8 — сірий тон і прозорість; розмір, якого вистачило б за роздільністю
    скана) або None, якщо жоден аркуш його не зачіпає."""
    pad = 300.0  # метрів: аркуш, що ледь зачіпає тайл, теж перевіряємо
    x0m, x1m = (x / 2 ** z - 0.5) * C, ((x + 1) / 2 ** z - 0.5) * C
    y1m, y0m = (0.5 - y / 2 ** z) * C, (0.5 - (y + 1) / 2 ** z) * C
    near = [s for s in SHEETS if not (x1m < s.bbox[0] - pad or x0m > s.bbox[2] + pad or y1m < s.bbox[1] - pad or y0m > s.bbox[3] + pad)]
    # які аркуші справді зачіпають тайл (груба сітка) — за найдетальнішим з них вибираємо розмір тайла
    cu = (np.arange(33) / 32)
    CX, CY = np.meshgrid(x0m + cu * (x1m - x0m), y1m - cu * (y1m - y0m))
    cpts = np.stack([CX.ravel(), CY.ravel()], 1)
    hit = [s for s in near if s.locate(cpts)[1].any()]
    if not hit: hit = near  # краєчок аркуша міг проскочити між вузлами грубої сітки — тоді перевіримо точно
    if not hit: return None
    need = tile_px(z, min(s.mpp for s in hit))
    # Тайл найбільшого зуму на екрані розтягується в рази (ближче за нього тайлів немає). Якщо скан грубий
    # (NYPL: 192 px на тайл), підвищення різкості на такій сітці дає «східчасті» краї, які після розтягування добре
    # видно. Тому такий тайл рахуємо на дрібнішій сітці (--floor, 384 px): Ланцош згладжує краї, різкість тонша.
    S = max(need, A.floor)
    M = MARGIN
    P = S + 2 * M
    idx = np.arange(-M, S + M) + 0.5
    u = (x + idx / S) / 2 ** z
    v = (y + idx / S) / 2 ** z
    MX, MY = np.meshgrid((u - 0.5) * C, (0.5 - v) * C)
    pts = np.stack([MX.ravel(), MY.ravel()], 1)
    out = np.zeros((S, S, 2), np.uint8)
    # де сусідні аркуші показують спільну смужку місцевості, зверху лишається детальніший скан
    for s in sorted(hit, key=lambda s: -s.mpp):
        px, ins = s.locate(pts)
        sel = ins.reshape(P, P)[M:-M, M:-M]
        if not sel.any(): continue
        # вікно скана під тайлом (із запасом на фільтр), щоб не читати весь аркуш
        wx0 = int(max(0, math.floor(px[:, 0].min()) - 8)); wx1 = int(min(s.W, math.ceil(px[:, 0].max()) + 9))
        wy0 = int(max(0, math.floor(px[:, 1].min()) - 8)); wy1 = int(min(s.H, math.ceil(px[:, 1].max()) + 9))
        if wx1 <= wx0 or wy1 <= wy0: continue
        win = np.ascontiguousarray(s.gray[wy0:wy1, wx0:wx1])
        # увесь тайл із цього аркуша (за рамкою — поля аркуша), щоб різкість біля рамки рахувалась за сусідніми
        # пікселями скана, а не за прозорими; далі беремо лише пікселі всередині рамки
        # Координати прив'язки неперервні: піксель скана (0, 0) займає квадрат від 0 до 1, його центр — у точці
        # (0,5; 0,5) (так їх розуміє й Allmaps). cv2.remap рахує від центрів пікселів, тому віднімаємо пів пікселя;
        # без цього тайли лягали б на пів пікселя скана (2–5 м) убік від того, що малює Allmaps.
        mapx = (px[:, 0] - wx0 - 0.5).reshape(P, P).astype(np.float32); mapy = (px[:, 1] - wy0 - 0.5).reshape(P, P).astype(np.float32)
        # скан детальніший за тайл (зум менший за потрібний цьому скану) — спершу усереднюємо, щоб не було муару
        k = (C / 2 ** z / S) / s.mpp
        if k > 1.25:
            f = 1 / k
            win = cv2.resize(win, None, fx=f, fy=f, interpolation=cv2.INTER_AREA)
            mapx = (mapx + 0.5) * f - 0.5; mapy = (mapy + 0.5) * f - 0.5
        samp = cv2.remap(win, mapx, mapy, cv2.INTER_LANCZOS4, borderMode=cv2.BORDER_REPLICATE)
        # на сітці, дрібнішій за скан, справжніх дрібних деталей немає: повна сила різкості лише підкреслила б
        # сліди збільшення («дзвін» по краях), тому беремо її частку
        if USM: samp = sharpen(samp, need / S)
        samp = samp[M:-M, M:-M]  # запас потрібен був лише фільтрові різкості: без нього на стиках тайлів видно лінію
        out[sel, 0] = samp[sel]; out[sel, 1] = 255
    return (out, need) if out[..., 1].any() else None


EMPTY = np.zeros((64, 64, 2), np.uint8)  # порожній тайл: маленьке прозоре зображення


def save(arr, z, x, y):
    d = f'{A.out}/{z}/{x}'; os.makedirs(d, exist_ok=True)
    if arr is None: arr = EMPTY
    a = arr[..., 1]
    if a.min() == 255:
        im = Image.fromarray(arr[..., 0], 'L')
    else:
        g = arr[..., 0].copy(); g[a == 0] = PAPER
        im = Image.fromarray(np.dstack([g, g, g, a]), 'RGBA')
    if A.fmt == 'avif': im.save(f'{d}/{y}.avif', 'AVIF', quality=A.q if z == A.zmax else A.qlow, speed=A.speed)
    else: im.save(f'{d}/{y}.png', 'PNG')


def inside(z, x, y):
    x0, x1, y0, y1 = cover(z)
    return x0 <= x < x1 and y0 <= y < y1


def down(children):
    """4 дочірні тайли (зображення, розмір за сканом) або None → батьківський, зменшення з урахуванням прозорості.
    Розмір батьківського — удвічі більший за найбільший «розмір за сканом» серед дочірніх, але не більше 512 px
    (його піксель удвічі грубіший)."""
    have = [c for c in children.values() if c is not None]
    if not have: return None
    S = min(T, 2 * max(need for _, need in have))
    h = S // 2
    can = np.zeros((S, S, 2), np.uint8)
    for (dx, dy), c in children.items():
        if c is None: continue
        im = Image.fromarray(c[0], 'LA')
        if c[0].shape[0] != h: im = im.resize((h, h), Image.LANCZOS)  # Pillow змінює розмір LA з урахуванням прозорості
        can[dy * h:(dy + 1) * h, dx * h:(dx + 1) * h] = np.asarray(im)
    return can, S


def tree(zxy):
    z, x, y = zxy
    if not inside(z, x, y): return None
    res = render(z, x, y) if z == A.zmax else down({(dx, dy): tree((z + 1, 2 * x + dx, 2 * y + dy)) for dx in (0, 1) for dy in (0, 1)})
    save(res[0] if res else None, z, x, y)
    return res


if __name__ == '__main__':
    if A.one:
        z, x, y = map(int, A.one.split('/'))
        os.makedirs(A.out, exist_ok=True)
        one = render(z, x, y)
        Image.fromarray(EMPTY if one is None else one[0], 'LA').save(f'{A.out}/{z}-{x}-{y}.png')
        sys.exit()
    split = min(A.split, A.zmax)
    x0, x1, y0, y1 = cover(split)
    jobs = [(split, x, y) for y in range(y0, y1) for x in range(x0, x1)]
    print('bounds', [round(v, 6) for v in BOUNDS], '| тайлів зуму', split, ':', len(jobs), flush=True)
    res = {}
    with Pool(A.jobs) as pool:
        for i, arr in enumerate(pool.imap(tree, jobs)):
            res[jobs[i][1:]] = arr
            if i % 10 == 0: print('зум', split, ':', i, '/', len(jobs), flush=True)
    for z in range(split - 1, A.zmin - 1, -1):
        nxt = {}
        x0, x1, y0, y1 = cover(z)
        for x in range(x0, x1):
            for y in range(y0, y1):
                got = down({(dx, dy): res.get((2 * x + dx, 2 * y + dy)) for dx in (0, 1) for dy in (0, 1)})
                save(got[0] if got else None, z, x, y); nxt[(x, y)] = got
        res = nxt
        print('зум', z, ': тайлів', len(nxt), flush=True)
    print(json.dumps({'bounds': [round(v, 6) for v in BOUNDS], 'minzoom': A.zmin, 'maxzoom': A.zmax, 'tileSize': T, 'sheets': WANT}))
