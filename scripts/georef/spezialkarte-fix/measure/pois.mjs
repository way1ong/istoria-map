// Храми з OpenStreetMap (мапа з пристрою, зум 14) у межах блоку -> churches.json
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
const out = []; let sample = null;
for (let x = lx(W); x <= lx(E); x++) for (let y = ly(N); y <= ly(S); y++) {
  const t = await pm.getZxy(z, x, y);
  if (!t || !t.data) continue;
  const vt = new VectorTile(new PbfReader(new Uint8Array(t.data)));
  const pois = vt.layers.pois; if (!pois) continue;
  for (let i = 0; i < pois.length; i++) {
    const f = pois.feature(i); const p = f.properties;
    if (p.kind !== 'place_of_worship') continue;
    if (!sample) sample = p;
    const pt = f.loadGeometry()[0][0];
    const X = (x + pt.x / pois.extent) / n, Y = (y + pt.y / pois.extent) / n;
    out.push({ name: p.name ?? null, detail: p.kind_detail ?? null, lon: +(X * 360 - 180).toFixed(6), lat: +(Math.atan(Math.sinh(Math.PI * (1 - 2 * Y))) * 180 / Math.PI).toFixed(6) });
  }
}
fs.writeFileSync('churches.json', JSON.stringify(out));
console.log('храмів', out.length, 'приклад властивостей', JSON.stringify(sample));
