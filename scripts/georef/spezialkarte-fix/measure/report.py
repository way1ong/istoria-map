#!/usr/bin/env python3
"""Зведення вимірів stack.py: зсув кожного аркуша (усі лінії й окремо за видами) і зсуви за клітинками."""
import os, sys, numpy as np
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import stack as S, measure as M
D = M.work('st') + '/'
sheets = sys.argv[1].split(',') if len(sys.argv) > 1 else ['13-XIX', '13-XX', '13-XXI', '14-XIX', '14-XX', '14-XXI', '15-XIX', '15-XX', '15-XXI', '16-XIX', '16-XX', '16-XXI']
models = sys.argv[2].split(',') if len(sys.argv) > 2 else ['A', 'C']
cells = len(sys.argv) > 3
for sid in sheets:
    for m in models:
        d = np.load(f'{D}{sid}_{m}.npz'); Q = d['Q']; cnt = d['cnt']
        e, n, z, r = S.peak(S.surface(Q.sum(0)))
        parts = []
        for k in d['kinds']:
            qk = d['Q_' + str(k)]
            if not qk.any(): continue
            ek, nk, zk, rk = S.peak(S.surface(qk)); parts.append(f'{k} {ek:+4.0f},{nk:+4.0f}')
        # розкид за клітинками
        ce = []
        for c in range(S.CU * S.CV):
            if cnt[c].sum() < 150: continue
            ce.append(S.peak(S.surface(Q[c]))[:2])
        ce = np.array(ce) if ce else np.zeros((0, 2))
        sp = f'клітинок {len(ce):2d}: медіана {np.median(ce[:,0]):+4.0f},{np.median(ce[:,1]):+4.0f}, розкид {1.4826*np.median(np.abs(ce[:,0]-np.median(ce[:,0]))):3.0f},{1.4826*np.median(np.abs(ce[:,1]-np.median(ce[:,1]))):3.0f}' if len(ce) else ''
        print(f'{sid:7s} {m} шматків {int(cnt.sum()):5d} | зсув {e:+5.0f},{n:+5.0f} м | z {z:4.1f} другий {r:.2f} | ' + '; '.join(parts) + ' | ' + sp)
        if cells:
            for cv in range(S.CV - 1, -1, -1):
                row = []
                for cu in range(S.CU):
                    c = cu + S.CU * cv
                    if cnt[c].sum() < 150: row.append('      —      '); continue
                    ee, nn, zz, rr = S.peak(S.surface(Q[c])); row.append('%+4.0f,%+4.0f z%2.0f' % (ee, nn, zz))
                print('      ' + ' | '.join(row))
