#!/usr/bin/env python3
"""Зсув біля країв аркушів (смуги завширшки в одну-дві дрібні клітинки) — чи сходиться він на стиках сусідів."""
import os, sys, numpy as np
os.environ['CELLS'] = '12,8'
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import stack as S, measure as M
D = M.work('st12')
m = sys.argv[1] if len(sys.argv) > 1 else 'F'
W = int(sys.argv[2]) if len(sys.argv) > 2 else 2           # ширина смуги в клітинках
cols = ['XIX', 'XX', 'XXI']; zones = [13, 14, 15, 16]
def load(sid):
    d = np.load(f'{D}/{sid}_{m}.npz'); return d['Q'].reshape(S.CV, S.CU, S.NB, -1), d['cnt'].reshape(S.CV, S.CU, S.NB)
def est(Q, cnt):
    n = int(cnt.sum())
    if n < 120: return None
    e, nn, z, r = S.peak(S.surface(Q)); return e, nn, z, n
def fmt(r): return '      —        ' if r is None else '%+4.0f,%+4.0f (%4d)' % (r[0], r[1], r[3])
print('стик захід–схід: східна смуга західного аркуша | західна смуга східного')
for z in zones:
    for i in range(2):
        p, q = f'{z}-{cols[i]}', f'{z}-{cols[i + 1]}'
        Qp, cp = load(p); Qq, cq = load(q)
        a = est(Qp[:, -W:].sum((0, 1)), cp[:, -W:]); b = est(Qq[:, :W].sum((0, 1)), cq[:, :W])
        d = '' if a is None or b is None else '  різниця %+4.0f,%+4.0f' % (b[0] - a[0], b[1] - a[1])
        print(f'  {p:7s}|{q:7s} {fmt(a)} | {fmt(b)}{d}')
print('стик північ–південь: південна смуга північного аркуша | північна смуга південного')
for c in cols:
    for i in range(3):
        p, q = f'{zones[i]}-{c}', f'{zones[i + 1]}-{c}'
        Qp, cp = load(p); Qq, cq = load(q)
        a = est(Qp[:W].sum((0, 1)), cp[:W]); b = est(Qq[-W:].sum((0, 1)), cq[-W:])
        d = '' if a is None or b is None else '  різниця %+4.0f,%+4.0f' % (b[0] - a[0], b[1] - a[1])
        print(f'  {p:7s}|{q:7s} {fmt(a)} | {fmt(b)}{d}')
