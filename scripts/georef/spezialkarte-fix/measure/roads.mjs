// Дороги й колії OpenStreetMap у межах блоку аркушів (мапа з пристрою, зум 14) -> lines.bin + lines.json (покажчик).
// Формат: для кожної лінії запис у lines.json {k: вид, o: зсув у lines.bin, n: кількість точок}; lines.bin — float64 lon, lat.
import fs from 'node:fs';
import { PMTiles } from 'pmtiles';
import { PbfReader } from 'pbf';
import { VectorTile } from '@mapbox/vector-tile';
const fd = fs.openSync('hungary.pmtiles', 'r');
const source = { getKey: () => 'hungary', getBytes: async (offset, length) => { const b = Buffer.alloc(length); fs.readSync(fd, b, 0, length, offset); return { data: b.buffer.slice(b.byteOffset, b.byteOffset + length) }; } };
const pm = new PMTiles(source);
const z = 14, n = 2 ** z;
const W = 18.30, E = 19.87, S = 47.22, N = 48.28;
const lx = (lon) => Math.floor((lon + 180) / 360 * n);
const ly = (lat) => Math.floor((1 - Math.log(Math.tan(Math.PI / 4 + lat * Math.PI / 360)) / Math.PI) / 2 * n);
const index = []; const chunks = []; let off = 0; const kinds = {};
for (let x = lx(W); x <= lx(E); x++) for (let y = ly(N); y <= ly(S); y++) {
  const t = await pm.getZxy(z, x, y);
  if (!t || !t.data) continue;
  const vt = new VectorTile(new PbfReader(new Uint8Array(t.data)));
  const roads = vt.layers.roads; if (!roads) continue;
  for (let i = 0; i < roads.length; i++) {
    const f = roads.feature(i); const p = f.properties;
    let k = null;
    if (p.kind === 'rail' && p.kind_detail === 'rail' && !p.service) k = 'rail';
    else if (p.kind === 'major_road' || p.kind === 'highway') k = /_link$/.test(p.kind_detail ?? '') ? null : 'major';
    else if (p.kind === 'minor_road' && p.kind_detail !== 'service') k = 'minor';
    else if (p.kind === 'path' && p.kind_detail === 'track') k = 'track';
    if (!k || p.is_tunnel) continue;
    kinds[k] = (kinds[k] || 0) + 1;
    for (const ring of f.loadGeometry()) {
      if (ring.length < 2) continue;
      const a = new Float64Array(ring.length * 2);
      ring.forEach((pt, j) => { const X = (x + pt.x / roads.extent) / n, Y = (y + pt.y / roads.extent) / n; a[2 * j] = X * 360 - 180; a[2 * j + 1] = Math.atan(Math.sinh(Math.PI * (1 - 2 * Y))) * 180 / Math.PI; });
      index.push({ k, o: off, n: ring.length }); chunks.push(Buffer.from(a.buffer)); off += ring.length;
    }
  }
}
fs.writeFileSync('lines.bin', Buffer.concat(chunks));
fs.writeFileSync('lines.json', JSON.stringify(index));
console.log('ліній', index.length, 'точок', off, JSON.stringify(kinds));
