#!/usr/bin/env python3
"""Нова прив'язка аркушів Spezialkarte довкола Göd, Vác і Dunakeszi → public/georef/spezialkarte-75000.json.

Що робить:
1. Дванадцять аркушів блоку (зони 13–16 × колони XIX–XXI). Рамка — з frames.json (лінія карти на скані, точка на
   кожну хвилину). Усередині рамки довгота й широта змінюються лінійно (поверхня Кунса через сторони рамки).
   Від цього положення віднімається поле поправки аркуша з fields.json: D(u, v) = a + gu·(u − ½) + gv·(v − ½),
   метри «показано мінус насправді» (схід, північ), u і v — частки ширини й висоти аркуша. Точок прив'язки багато
   (усі точки рамки й сітка всередині), перетворення thinPlateSpline: сітка трикутників, якою Allmaps малює аркуш,
   тоді йде за цією моделлю з точністю до піксела.
2. Сусідні аркуші довкола блоку (кільце). Їх ніхто не вимірював, але якби їх лишити як є, на межі блоку малюнок
   розірвався б на 50–100 м. Тому їхня поправка плавно сходить нанівець: на спільній з блоком стороні вона така
   сама, як у сусіда з блоку, на протилежній — нуль (білінійно за чотирма кутами аркуша).
Скрипт можна запускати повторно: положення рахується щоразу від номінальної сітки, а не від попереднього запису.

Запуск: python3 -I apply.py [--check]      (--check: нічого не писати, лише показати, що змінилося б)
"""
import json, math, os, re, sys
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
GEOREF = os.path.join(HERE, '..', '..', '..', 'public', 'georef', 'spezialkarte-75000.json')
R = 6378137.0
SHIFT = (-0.000965, -0.00074)       # спільна поправка старої геодезичної основи для всієї серії (довгота, широта), як і досі
COLS = ['XVIII', 'XIX', 'XX', 'XXI', 'XXII']; ROMAN = {'XVIII': 18, 'XIX': 19, 'XX': 20, 'XXI': 21, 'XXII': 22}
BLOCK = [f'{z}-{c}' for z in (13, 14, 15, 16) for c in ('XIX', 'XX', 'XXI')]
NU, NV = (int(v) for v in os.environ.get('GRID', '15,6').split(','))
GRID_U = [i / NU for i in range(1, NU)]       # сітка точок усередині аркуша: кожні 2 хвилини довготи
GRID_V = [i / NV for i in range(1, NV)]       # і кожні 2,5 хвилини широти


def merc(lon, lat): return np.array([R * math.radians(lon), R * math.log(math.tan(math.pi / 4 + math.radians(lat) / 2))])
def unmerc(m): return math.degrees(m[0] / R), math.degrees(2 * math.atan(math.exp(m[1] / R)) - math.pi / 2)


def nominal(sid):
    """Межі аркуша за сіткою серії: зона — 15 хвилин широти, колона — 30 хвилин довготи від Ферро (−17°40′)."""
    z, c = sid.split('-'); z = int(z); c = ROMAN[c]
    w = 27 + 0.5 * (c - 1) - (17 + 40 / 60) + SHIFT[0]; n = 51.5 - 0.25 * z + SHIFT[1]
    return w, w + 0.5, n - 0.25, n        # W, E, S, N


def shift_geo(lon, lat, d):
    """Точку (lon, lat) зсунути на d метрів (схід, північ) — у тих самих одиницях, у яких поле міряли (Web Mercator)."""
    m = merc(lon, lat) + np.array(d) / math.cos(math.radians(lat))
    return unmerc(m)


def field(f, u, v): return np.array(f['a']) + np.array(f['gu']) * (u - 0.5) + np.array(f['gv']) * (v - 0.5)


def curve(pts, t):
    n = len(pts) - 1; x = min(max(t, 0.0), 1.0) * n; i = min(int(math.floor(x)), n - 1); f = x - i
    return pts[i] * (1 - f) + pts[i + 1] * f


def coons(fr, u, v):
    s, n, w, e = fr['s'], fr['n'], fr['w'], fr['e']
    return ((1 - v) * curve(s, u) + v * curve(n, u) + (1 - u) * curve(w, v) + u * curve(e, v)
            - ((1 - u) * (1 - v) * s[0] + u * (1 - v) * s[-1] + (1 - u) * v * n[0] + u * v * n[-1]))


def block_item(it, sid, fr, f):
    W, E, S, N = nominal(sid)
    fr = {k: np.array(v, float) for k, v in fr['sides'].items()}
    pts = []                                             # (u, v, піксель)
    for j in range(31): pts.append((j / 30, 1.0, fr['n'][j]))
    for j in range(14, 0, -1): pts.append((1.0, j / 15, fr['e'][j]))
    for j in range(30, -1, -1): pts.append((j / 30, 0.0, fr['s'][j]))
    for j in range(1, 15): pts.append((0.0, j / 15, fr['w'][j]))
    ring = [p[2] for p in pts]                            # рамка за годинниковою стрілкою від північно-західного кута
    for v in GRID_V:
        for u in GRID_U: pts.append((u, v, coons(fr, u, v)))
    feats = []
    for u, v, px in pts:
        lon, lat = shift_geo(W + u * (E - W), S + v * (N - S), -field(f, u, v))
        feats.append({'type': 'Feature', 'properties': {'resourceCoords': [round(float(px[0]), 1), round(float(px[1]), 1)]},
                      'geometry': {'type': 'Point', 'coordinates': [round(lon, 6), round(lat, 6)]}})
    src = it['target']['source']
    poly = ' '.join('%s,%s' % (('%.1f' % p[0]).rstrip('0').rstrip('.'), ('%.1f' % p[1]).rstrip('0').rstrip('.')) for p in ring)
    it = json.loads(json.dumps(it))
    it['target']['selector'] = {'type': 'SvgSelector', 'value': f'<svg width="{src["width"]}" height="{src["height"]}"><polygon points="{poly}" /></svg>'}
    it['body'] = {'type': 'FeatureCollection', 'transformation': {'type': 'thinPlateSpline'}, 'features': feats}
    return it


def ring_corners(sid, fields, have):
    """Поправка (схід, північ; метри) у чотирьох кутах аркуша кільця: як у сусіда з блоку там, де кут спільний."""
    z, c = sid.split('-'); z = int(z); ci = COLS.index(c)
    def blk(dz, dc):
        j = ci + dc
        s = f'{z + dz}-{COLS[j]}' if 0 <= j < len(COLS) else None
        return s if s in fields else None
    north, south, west, east = blk(-1, 0), blk(1, 0), blk(0, -1), blk(0, 1)
    out = {}
    for name, (u, v) in {'sw': (0, 0), 'se': (1, 0), 'nw': (0, 1), 'ne': (1, 1)}.items():
        cand = []
        if north and v == 1: cand.append((north, u, 0))          # наш північний край = південний край сусіда
        if south and v == 0: cand.append((south, u, 1))
        if west and u == 0: cand.append((west, 1, v))
        if east and u == 1: cand.append((east, 0, v))
        if not cand:                                             # аркуш торкається блоку лише кутом
            d = blk(-1 if v == 1 else 1, -1 if u == 0 else 1)
            if d: cand.append((d, 1 - u, 1 - v))
        out[name] = -field(fields[cand[0][0]], cand[0][1], cand[0][2]) if cand else np.zeros(2)
    return out


def ring_item(it, sid, corr):
    W, E, S, N = nominal(sid)
    it = json.loads(json.dumps(it)); moved = 0.0
    for ft in it['body']['features']:
        lon, lat = ft['geometry']['coordinates']
        u = round((lon - W) / (E - W) * 2) / 2; v = round((lat - S) / (N - S) * 2) / 2
        if abs(W + u * (E - W) - lon) > 0.004 or abs(S + v * (N - S) - lat) > 0.003: raise SystemExit(f'{sid}: точка прив\'язки не на сітці аркуша: {lon}, {lat}')
        c = (1 - u) * (1 - v) * corr['sw'] + u * (1 - v) * corr['se'] + (1 - u) * v * corr['nw'] + u * v * corr['ne']
        lon2, lat2 = shift_geo(W + u * (E - W), S + v * (N - S), c)
        moved = max(moved, float(np.hypot(*c)))
        ft['geometry']['coordinates'] = [round(lon2, 6), round(lat2, 6)]
    return it, moved


def main():
    check = '--check' in sys.argv
    frames = json.load(open(os.path.join(HERE, 'frames.json'), encoding='utf-8'))
    fields = {k: v for k, v in json.load(open(os.path.join(HERE, 'fields.json'), encoding='utf-8')).items() if not k.startswith('_')}
    text = open(GEOREF, encoding='utf-8').read()
    doc = json.loads(text)
    ids = {it['id'].rsplit('#', 1)[-1] for it in doc['items']}
    ring = [f'{z}-{c}' for z in range(12, 18) for c in COLS if f'{z}-{c}' not in BLOCK and f'{z}-{c}' in ids]
    items = []
    for it in doc['items']:
        sid = it['id'].rsplit('#', 1)[-1]
        if sid in BLOCK:
            new = block_item(it, sid, frames[sid], fields[sid])
            print(f"{sid}: блок, точок прив'язки {len(new['body']['features'])}; поправка в центрі {-np.array(fields[sid]['a'])[0]:+.0f}, {-np.array(fields[sid]['a'])[1]:+.0f} м")
            items.append(new)
        elif sid in ring:
            corr = ring_corners(sid, fields, ids)
            new, moved = ring_item(it, sid, corr)
            print(f'{sid}: кільце, найбільший зсув {moved:.0f} м; кути ' + ' '.join('%s %+.0f,%+.0f' % (k, v[0], v[1]) for k, v in corr.items()))
            items.append(new)
        else:
            items.append(it)
    doc['items'] = items
    out = json.dumps(doc, ensure_ascii=False, separators=(',', ':'))      # формат файла — як був: один рядок без пробілів
    if check: print('змінилося б байтів:', len(out) - len(text)); return
    open(GEOREF, 'w', encoding='utf-8').write(out)
    print('записано', os.path.relpath(GEOREF), len(out), 'байтів')


if __name__ == '__main__':
    main()
