#!/usr/bin/env node
// Сітка трикутників, якою Allmaps малює аркуші Spezialkarte, → mesh.json (поруч із цим файлом).
//
// Навіщо. Allmaps не рахує перетворення прив'язки для кожної точки аркуша: він ділить аркуш на трикутники,
// у вершинах рахує перетворення точно (projective чи thinPlateSpline, між пікселями скана й координатами
// Web Mercator), а всередині трикутника кладе зображення лінійно. Сітку згущує, лише коли перетворення помітно
// відхиляється від лінійного (понад 1 % довжини відрізка); у наших аркушів відхилення в десятки разів менше,
// тож вершинами лишаються тільки точки прив'язки й рамки (4 або 8 на аркуш), а трикутників у рамці — від двох
// до восьми. Через це всередині аркуша картинка Allmaps лежить на 5–75 м інакше, ніж за точним перетворенням.
// Власні тайли (sptiles.py) мають лягати точно так, як ці аркуші досі малював Allmaps: інакше після появи тайлів
// мапа зсунулася б під мітками людини, а на межі блоку — відносно сусідніх аркушів, які й далі малює Allmaps.
// Тому тайли рахуються за цією самою сіткою, а дає її сама бібліотека: ті самі виклики, що в
// @allmaps/render (TriangulatedWarpedMap.updateTriangulation, WarpedMap.getProjectedTransformer).
//
// Запуск (з кореня репозиторію, після npm install):
//   node scripts/georef/spezialkarte-tiles/mesh.mjs [аркуші через кому]
// Пакети @allmaps/annotation, project, triangulate і stdlib приходять разом із @allmaps/maplibre.
// Перевірено з @allmaps/render 1.0.0-beta.84; після оновлення Allmaps сітку варто перерахувати й порівняти.
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { parseAnnotation } from '@allmaps/annotation';
import { ProjectedGcpTransformer, webMercatorProjection } from '@allmaps/project';
import { triangulateToUnique } from '@allmaps/triangulate';
import { bboxToPolygon, bufferBbox, combineBboxes, computeBbox } from '@allmaps/stdlib';

const HERE = path.dirname(fileURLToPath(import.meta.url));
const GEOREF = path.join(HERE, '..', '..', '..', 'public', 'georef', 'spezialkarte-75000.json');
const BLOCK = ['13', '14', '15', '16'].flatMap((z) => ['XIX', 'XX', 'XXI'].map((c) => `${z}-${c}`));
const want = process.argv[2] ? process.argv[2].split(',') : BLOCK;

// Параметри перетворення — як у WarpedMap (DEFAULT_SPECIFIC_PROJECTED_GCP_TRANSFORMER_OPTIONS).
const TRANSFORMER = { internalProjection: webMercatorProjection, projection: webMercatorProjection, minOffsetRatio: 0.01, maxDepth: 5, differentHandedness: true };

const annotation = JSON.parse(fs.readFileSync(GEOREF, 'utf8'));
const sheetOf = new Map(annotation.items.map((it) => [it.target.source.id, String(it.id).split('#').pop()]));
const maps = new Map(parseAnnotation(annotation).map((m) => [sheetOf.get(m.resource.id), m]));

// розв'язувач проєктивного перетворення пише в консоль попередження про SVD (нешкідливе, як і в застосунку)
const warn = console.warn; const log = console.log;
console.warn = () => {}; console.log = () => {};

const out = {};
const report = [];
for (const sheet of want) {
  const m = maps.get(sheet);
  if (!m) throw new Error(`Аркуша ${sheet} немає в прив'язці`);
  const type = m.transformation?.type ?? 'polynomial';
  const transformer = new ProjectedGcpTransformer(m.gcps, type, TRANSFORMER);
  const mask = m.resourceMask;
  const fullMask = [[0, 0], [m.resource.width, 0], [m.resource.width, m.resource.height], [0, m.resource.height]];
  const resolution = transformer.getToProjectedGeoTransformationResolution(computeBbox(mask));
  const t = triangulateToUnique(bboxToPolygon(combineBboxes(computeBbox(fullMask), bufferBbox(computeBbox(mask), 1))), resolution, {
    steinerPoints: m.gcps.map((g) => g.resource),
    steinerPolygons: [[mask]],
    computeInsideSteinerPolygons: true,
  });
  const geo = t.uniquePoints.map((p) => transformer.transformToProjectedGeo(p));
  const round = (v) => Math.round(v * 1000) / 1000;
  // лише трикутники всередині рамки: решту Allmaps обрізає маскою
  const triangles = t.uniquePointIndexTriangles
    .filter((_, i) => t.insideSteinerPolygonsTriangles[i])
    .map((tri) => tri.map((i) => [...t.uniquePoints[i].map(round), ...geo[i].map(round)]));
  out[sheet] = { transformation: type, width: m.resource.width, height: m.resource.height, triangles };
  report.push(`${sheet}: ${type}, точок прив'язки ${m.gcps.length}, вершин рамки ${mask.length}, крок згущення ${resolution ? resolution.toFixed(0) + ' px' : 'немає'}, трикутників у рамці ${triangles.length}`);
}
console.warn = warn; console.log = log;

const file = path.join(HERE, 'mesh.json');
// один трикутник на рядок: так файл читається очима й зміни видно в порівнянні версій
const lines = Object.entries(out).map(([sheet, s]) => `  ${JSON.stringify(sheet)}: {"transformation": ${JSON.stringify(s.transformation)}, "width": ${s.width}, "height": ${s.height}, "triangles": [\n`
  + s.triangles.map((t) => `   ${JSON.stringify(t)}`).join(',\n') + '\n  ]}');
fs.writeFileSync(file, `{\n "_comment": "Сітка трикутників Allmaps для аркушів Spezialkarte з власними тайлами: вершина = [x скана, y скана, X Web Mercator, Y Web Mercator]. Створює mesh.mjs, читає sptiles.py.",\n "sheets": {\n${lines.join(',\n')}\n }\n}\n`);
console.log(report.join('\n'));
console.log('записано', path.relative(process.cwd(), file));
