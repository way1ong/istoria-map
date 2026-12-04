#!/usr/bin/env python3
"""Було / стало: стара мапа за теперішньою прив'язкою (A) і за новою (G), поверх — сучасні колії (червоні) й дороги.
python3 -I beforeafter.py <файл> <ширина м> "<аркуш>;<назва>;<lon>;<lat>" ..."""
import json, math, os, sys
import numpy as np, cv2
from PIL import Image, ImageDraw, ImageFont
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import measure as M
out = sys.argv[1]; width = float(sys.argv[2]); specs = [a.split(';') for a in sys.argv[3:]]
idx = json.load(open(M.work('lines.json'))); raw = np.fromfile(M.work('lines.bin'), dtype=np.float64).reshape(-1, 2)
N = 560; rows = []
font = ImageFont.truetype('/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf', 17)
sheets = {}
for sid, name, lon, lat in specs:
    lon, lat = float(lon), float(lat)
    if sid not in sheets:
        sheets[sid] = M.load(sid, 'G')
    sh = sheets[sid]
    k = math.cos(math.radians(lat)); c = M.merc(lon, lat); half = width / 2 / k
    xs = c[0] + np.linspace(-half, half, N); ys = c[1] + np.linspace(half, -half, N)
    X, Y = np.meshgrid(xs, ys); P = np.stack([X.ravel(), Y.ravel()], 1)
    pair = []
    for mname, label in (('A', 'було'), ('G', 'стало')):
        g = sh.sample(getattr(sh, 'px_' + mname)(P)).reshape(N, N).astype(np.uint8)
        im = cv2.cvtColor(g, cv2.COLOR_GRAY2BGR)
        for r in idx:
            if r['k'] not in ('rail', 'major', 'minor'): continue
            l2 = raw[r['o']:r['o'] + r['n']]
            if l2[:, 0].max() < lon - 0.02 or l2[:, 0].min() > lon + 0.02 or l2[:, 1].max() < lat - 0.02 or l2[:, 1].min() > lat + 0.02: continue
            m = M.merc(l2[:, 0], l2[:, 1]); q = np.stack([(m[:, 0] - xs[0]) / (xs[-1] - xs[0]) * (N - 1), (ys[0] - m[:, 1]) / (ys[0] - ys[-1]) * (N - 1)], 1)
            col = (0, 0, 230) if r['k'] == 'rail' else ((0, 130, 255) if r['k'] == 'major' else (0, 170, 0))
            cv2.polylines(im, [np.round(q).astype(np.int32).reshape(-1, 1, 2)], False, col, 2 if r['k'] == 'rail' else 1, cv2.LINE_AA)
        L = int(100 / width * N); cv2.line(im, (10, N - 12), (10 + L, N - 12), (200, 0, 0), 3)
        pim = Image.fromarray(cv2.cvtColor(im, cv2.COLOR_BGR2RGB)); d = ImageDraw.Draw(pim)
        txt = f'{name}: {label}'; w = d.textlength(txt, font=font)
        d.rectangle([4, 4, 12 + w, 30], fill=(255, 255, 255)); d.text((8, 7), txt, fill=(180, 0, 0) if mname == 'A' else (0, 110, 0), font=font)
        d.text((16 + L, N - 24), '100 м', fill=(0, 0, 200), font=font)
        pair.append(np.asarray(pim))
    rows.append(np.hstack([pair[0], np.full((N, 6, 3), 255, np.uint8), pair[1]]))
Image.fromarray(np.vstack([np.vstack([r, np.full((6, r.shape[1], 3), 255, np.uint8)]) for r in rows])).save(out)
