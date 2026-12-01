#!/usr/bin/env python3
"""Мітки й контури, які свого часу знімалися з аркушів Spezialkarte, переїжджають разом з мапою.

Після уточнення прив'язки (apply.py) малюнок аркушів зсунувся на 40–110 м. Координати, зняті колись із цих самих
аркушів, були «приклеєні» до малюнка за старою прив'язкою: мітка хутора стояла на значку хутора. Щоб вона на ньому
й лишилася (і водночас стала ближче до справжнього місця), для кожної точки знаходимо місце скана, яке було під нею
за старою прив'язкою (before.json), і беремо його нове положення (нова сітка Allmaps, ../spezialkarte-tiles/mesh.json).

Що перераховується:
- картки місць зі списку CARDS (хутори, корчми, цегельні, млин: координати знято з аркушів 14:XX і 15:XX);
- контури забудови 1885 і 1904 років (data/routes/beepites-1885-1904.geojson);
- 63 опорні пункти 1914 року (k1914/dots_ll.json, шар укріплень, картка harmas-tampont): їх рахували точним
  перетворенням старої прив'язки (thinPlateSpline чи projective), тому місце скана шукаємо ним, а не сіткою.

Запускати ОДИН раз, одразу після apply.py й mesh.mjs: повторний запуск зсунув би все вдруге. Скрипт перевіряє це за
позначкою в moved.json (там само лишається перелік: що, звідки й куди переїхало).

Запуск (з кореня репозиторію): python3 -I scripts/georef/spezialkarte-fix/move_data.py [--check]
"""
import json, math, os, sys
import numpy as np, cv2
from scipy.interpolate import RBFInterpolator

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(HERE, '..', '..', '..')
R = 6378137.0
CARDS = ['alsogod-teglaegeto', 'arpadmajor-csorog', 'csorogpuszta-szodliget', 'god-templomhegy', 'halaszhaz-felsogod', 'horanyi-csarda',
         'ilka-major', 'karolymajor-csomad', 'nevelek-csarda', 'oregpuszta-csorog', 'pendelhajto-csarda', 'szodrakos-puszta',
         'szodrakos-teglahaz', 'usztatomajor',                                     # аркуш 15:XX
         'meixner-puszta', 'vac-buki-csarda', 'vac-kaptalan-teglahaz', 'vac-keleti-csarda', 'vac-kohid-csarda', 'vac-teufelsmuhle',
         'vac-ziegelhaus', 'vaci-rev-csarda']                                      # аркуш 14:XX
CONTOURS = {'vac-1885': '14-XX', 'dk-1904': '15-XX', 'alag-1904': '15-XX', 'god-1904': '15-XX'}
NOTE = ' 1.12.2026 координати зсунуто разом з уточненою прив\'язкою аркушів (scripts/georef/spezialkarte-fix).'


def merc(lon, lat): return np.array([R * math.radians(lon), R * math.log(math.tan(math.pi / 4 + math.radians(lat) / 2))])
def unmerc(m): return math.degrees(m[0] / R), math.degrees(2 * math.atan(math.exp(m[1] / R)) - math.pi / 2)


class Mesh:
    """Сітка трикутників Allmaps: вершина = [x, y скана, X, Y Web Mercator]."""
    def __init__(self, triangles):
        t = np.array(triangles, float); self.px = t[:, :, :2]; self.m = t[:, :, 2:]
        self.c = self.m.reshape(-1, 2).mean(0); self.cp = self.px.reshape(-1, 2).mean(0)
        self.Bm = np.stack([np.linalg.inv(np.vstack([(x - self.c).T, np.ones(3)])) for x in self.m])      # Mercator → λ
        self.Bp = np.stack([np.linalg.inv(np.vstack([(x - self.cp).T, np.ones(3)])) for x in self.px])    # скан → λ

    def to_px(self, m):
        lam = self.Bm @ np.r_[np.array(m) - self.c, 1.0]; k = int(lam.min(1).argmax())
        return lam[k] @ self.px[k]

    def to_merc(self, p):
        lam = self.Bp @ np.r_[np.array(p) - self.cp, 1.0]; k = int(lam.min(1).argmax())
        return lam[k] @ self.m[k]


def exact_old(o):
    """Точне перетворення старої прив'язки скан → (довгота, широта), як його рахував k1914/geo1914.py."""
    g = np.array(o['gcps'], float); px, geo = g[:, :2], g[:, 2:]
    if o['transformation'] == 'projective':
        H = cv2.getPerspectiveTransform(px[:4].astype(np.float32), geo[:4].astype(np.float32))
        return lambda q: cv2.perspectiveTransform(np.float32(q).reshape(-1, 1, 2), H).reshape(-1, 2).astype(float)[0]
    tps = RBFInterpolator(px, geo, kernel='thin_plate_spline')
    return lambda q: tps(np.array([q], float))[0]


def invert(F, target, p0):
    """Місце скана p, для якого F(p) = target (метод Ньютона з числовою похідною)."""
    p = np.array(p0, float); target = np.array(target, float)
    for _ in range(30):
        f0 = F(p); h = 2.0
        J = np.stack([(F(p + [h, 0]) - f0) / h, (F(p + [0, h]) - f0) / h], 1)
        step = np.linalg.solve(J, target - f0); p = p + step
        if np.hypot(*step) < 1e-3: break
    return p


def dist_m(a, b):
    k = math.cos(math.radians((a[1] + b[1]) / 2))
    return math.hypot((a[0] - b[0]) * 111320 * k, (a[1] - b[1]) * 110574)


def main():
    check = '--check' in sys.argv
    done = os.path.join(HERE, 'moved.json')
    if os.path.exists(done) and not check: raise SystemExit('moved.json уже є: дані вже зсунуто (повторний запуск зсунув би їх удруге)')
    before = {k: v for k, v in json.load(open(os.path.join(HERE, 'before.json'), encoding='utf-8')).items() if not k.startswith('_')}
    new = json.load(open(os.path.join(HERE, '..', 'spezialkarte-tiles', 'mesh.json'), encoding='utf-8'))['sheets']
    old_mesh = {s: Mesh(o['triangles']) for s, o in before.items()}; new_mesh = {s: Mesh(new[s]['triangles']) for s in before}
    exact = {s: exact_old(before[s]) for s in ('15-XX', '16-XX')}
    bounds = {s: (np.array(o['gcps'])[:, 2].min(), np.array(o['gcps'])[:, 2].max(), np.array(o['gcps'])[:, 3].min(), np.array(o['gcps'])[:, 3].max()) for s, o in before.items()}

    def sheet_of(lon, lat):
        for s, (w, e, so, n) in bounds.items():
            if w <= lon <= e and so <= lat <= n: return s
        raise SystemExit(f'точка {lon}, {lat} поза блоком аркушів')

    def glue(lon, lat, sid=None):
        sid = sid or sheet_of(lon, lat)
        p = old_mesh[sid].to_px(merc(lon, lat))
        return unmerc(new_mesh[sid].to_merc(p)), sid

    log = {'_comment': 'Що переїхало разом з уточненою прив\'язкою Spezialkarte (move_data.py, 1.12.2026): було → стало, зсув у метрах (схід, північ).', 'cards': {}, 'contours': {}, 'strongpoints': []}

    def shift(a, b):
        k = math.cos(math.radians(a[1])); return [round((b[0] - a[0]) * 111320 * k), round((b[1] - a[1]) * 110574)]

    # 1. картки місць
    for pid in CARDS:
        path = os.path.join(ROOT, 'data', 'places', f'{pid}.json'); text = open(path, encoding='utf-8').read(); d = json.loads(text)
        lon, lat = d['coords']; (lon2, lat2), sid = glue(lon, lat)
        nd = max(len(str(lon).split('.')[-1]), len(str(lat).split('.')[-1]), 4)
        newc = [round(lon2, nd), round(lat2, nd)]
        log['cards'][pid] = {'sheet': sid, 'from': [lon, lat], 'to': newc, 'move': shift((lon, lat), newc)}
        old_txt = json.dumps(d['coords']); i = text.find('"coords"')
        j = text.find('[', i); e = text.find(']', j) + 1
        assert json.loads(text[j:e]) == d['coords'], pid
        if not check: open(path, "w", encoding="utf-8").write(text[:j] + "[\n    %s,\n    %s\n  ]" % (newc[0], newc[1]) + text[e:])
    # 2. контури забудови
    path = os.path.join(ROOT, 'data', 'routes', 'beepites-1885-1904.geojson'); doc = json.load(open(path, encoding='utf-8'))
    for ft in doc['features']:
        sid = CONTOURS[ft['properties']['id']]; moves = []
        for ring in ft['geometry']['coordinates']:
            for pt in ring:
                (lon2, lat2), _ = glue(pt[0], pt[1], sid); moves.append(shift(pt, (lon2, lat2))); pt[0], pt[1] = round(lon2, 5), round(lat2, 5)
        for s in ft['properties'].get('sources', []):
            if 'note' in s and NOTE not in s['note']: s['note'] += NOTE
        log['contours'][ft['properties']['id']] = {'sheet': sid, 'points': len(moves), 'move_mean': [round(float(np.mean([m[0] for m in moves]))), round(float(np.mean([m[1] for m in moves])))]}
    if not check: open(path, 'w', encoding='utf-8').write(json.dumps(doc, ensure_ascii=False, indent=1) + '\n')
    # 3. опорні пункти 1914 року
    dpath = os.path.join(HERE, '..', 'fortifications', 'k1914', 'dots_ll.json'); dots = json.load(open(dpath, encoding='utf-8'))
    fpath = os.path.join(ROOT, 'data', 'fortifications', 'fortifications-1914-1944.geojson'); ftext = open(fpath, encoding='utf-8').read(); fdoc = json.loads(ftext)
    pts = {(f['geometry']['coordinates'][0], f['geometry']['coordinates'][1]): f for f in fdoc['features'] if f['properties'].get('kind') == 'strongpoint_1914'}
    cellars = {'szilas1': (19.147068, 47.556757), 'szilas2': (19.144857, 47.558275)}
    near = {k: [min(dist_m((d['lon'], d['lat']), c) for d in dots)] for k, c in cellars.items()}
    hpath = os.path.join(ROOT, 'data', 'places', 'harmas-tampont.json'); htext = open(hpath, encoding='utf-8').read(); hd = json.loads(htext)
    for d in dots:
        sid = d['sheet']; ll = (d['lon'], d['lat'])
        p = invert(exact[sid], ll, old_mesh[sid].to_px(merc(*ll)))
        lon2, lat2 = unmerc(new_mesh[sid].to_merc(p)); newc = [round(lon2, 5), round(lat2, 5)]
        ft = pts.get(ll)
        if ft is None: raise SystemExit(f'опорного пункту {ll} немає в шарі укріплень')
        log['strongpoints'].append({'n': d['n'], 'sheet': sid, 'from': list(ll), 'to': newc, 'move': shift(ll, newc)})
        ft['geometry']['coordinates'] = newc
        if hd['coords'] == [ll[0], ll[1]]:
            log['cards']['harmas-tampont'] = {'sheet': sid, 'from': hd['coords'], 'to': newc, 'move': shift(ll, newc)}
            j = htext.find('[', htext.find('"coords"')); e = htext.find(']', j) + 1
            if not check: open(hpath, "w", encoding="utf-8").write(htext[:j] + "[\n    %s,\n    %s\n  ]" % (newc[0], newc[1]) + htext[e:])
        d['lon'], d['lat'] = newc
    if 'harmas-tampont' not in log['cards']: raise SystemExit('картку harmas-tampont не знайдено серед опорних пунктів')
    for k, c in cellars.items(): near[k].append(min(dist_m((d['lon'], d['lat']), c) for d in dots))
    log['cellars_nearest_m'] = {k: [round(v[0]), round(v[1])] for k, v in near.items()}
    if not check:
        open(dpath, 'w', encoding='utf-8').write(json.dumps(dots, indent=1) + '\n')
        # шар укріплень — у тому самому вигляді, що й був: міняємо лише пари координат опорних пунктів
        out = ftext
        for s in log['strongpoints']:
            a = json.dumps(s['from']); b = json.dumps(s['to'])
            for sep in (', ', ','):
                a2 = a.replace(', ', sep); b2 = b.replace(', ', sep)
                if out.count(a2) == 1: out = out.replace(a2, b2); break
            else: raise SystemExit(f'не знайшов у шарі рівно один запис {a}')
        json.loads(out); open(fpath, 'w', encoding='utf-8').write(out)
        open(done, 'w', encoding='utf-8').write(json.dumps(log, ensure_ascii=False, indent=1) + '\n')
    mv = np.array([v['move'] for v in log['cards'].values()]); sp = np.array([s['move'] for s in log['strongpoints']])
    print('картки:'); [print(f"  {k:26s} {v['sheet']} {v['from']} → {v['to']}  ({v['move'][0]:+d}, {v['move'][1]:+d} м)") for k, v in log['cards'].items()]
    print('контури:', log['contours'])
    for sid in ('15-XX', '16-XX'):
        m = np.array([s['move'] for s in log['strongpoints'] if s['sheet'] == sid])
        print(f'опорні пункти 1914 на {sid}: {len(m)}, зсув у середньому {m[:, 0].mean():+.0f}, {m[:, 1].mean():+.0f} м (від {m[:, 0].min():+d},{m[:, 1].min():+d} до {m[:, 0].max():+d},{m[:, 1].max():+d})')
    print('найближчий опорний пункт до двох погребів біля Szilas-patak, м (було → стало):', log['cellars_nearest_m'])
    print('перевірка без запису' if check else 'записано; перелік — moved.json')


if __name__ == '__main__':
    main()
