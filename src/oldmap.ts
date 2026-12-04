import { Popup } from 'maplibre-gl';
import type { CustomLayerInterface, ExpressionSpecification, FilterSpecification, GeoJSONSource, MapLayerMouseEvent, Map as MLMap } from 'maplibre-gl';
import { loadVectorOverlay, seriesById, seriesSheets } from './data';
import { installed, type PackId } from './offline';
import { onAreasChange, savedAreas } from './offlineareas';
import { lt, t } from './i18n';
import type { HistMap, LText } from './types';

const esc = (s: string) => s.replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' })[c] as string);

export interface OldMapHandle {
  setOpacity(v: number): void;
  /** Закрити підказку об'єкта векторної накладки (наприклад, коли вибрано інше місце). */
  closePopup(): void;
  remove(): void;
}

type Corners = [[number, number], [number, number], [number, number], [number, number]];

/** Allmaps малює через WebGL2; без нього лишаються звичайні зображення. */
let webgl2: boolean | null = null;
function hasWebGL2(): boolean {
  if (webgl2 === null) {
    try { webgl2 = !!document.createElement('canvas').getContext('webgl2'); } catch { webgl2 = false; }
  }
  return webgl2;
}

/** Події Allmaps (напр. 'imageinfofetcherror') MapLibre не знає в типах, тому підписуємося через цей інтерфейс. */
type Evented = { on(type: string, fn: (e: { layerId?: string }) => void): unknown; off(type: string, fn: (e: { layerId?: string }) => void): unknown };

/** Мінімальний інтерфейс шару Allmaps, яким ми користуємося. */
interface WarpedLayer extends CustomLayerInterface {
  setOpacity(v: number): void;
  addGeoreferenceAnnotationByUrl(url: string): Promise<unknown>;
  addGeoreferenceAnnotation(annotation: unknown): Promise<unknown>;
}

/**
 * Запас плиток Allmaps. Типово бібліотека наперед вантажить огляди (плитки низької роздільності) аркушів
 * у межах 8 екранів довкола видимого, тримає їх у межах 16 екранів, разом до 50 площ екрана; для серії
 * зі 122 аркушів це зайві десятки МБ пам'яті й відеопам'яті, а коли телефону бракує пам'яті, браузер
 * забирає в сторінки графіку і мапа стає білою (src/glloss.ts). Тримаємо менший запас.
 */
const ALLMAPS_BUFFER = {
  pruneViewportBufferRatio: 2,
  overviewRequestViewportBufferRatio: 2,
  overviewPruneViewportBufferRatio: 4,
  maxTotalOverviewResolutionRatio: 10,
};

/**
 * Розмір тайла на екрані (у точках CSS) з урахуванням щільності екрана. Для растрових тайлів MapLibre бере зум,
 * найближчий до потрібного, тож тайл займає на екрані від 0,71 до 1,41 свого tileSize. Якщо tileSize дорівнює
 * розмірові тайла в пікселях, то на телефоні зі щільністю 3 кожна точка тайла розтягується на 2–4 точки екрана;
 * з розміром px/щільність точка тайла займає 0,7–1,4 точки екрана — як шматки оригіналів в Allmaps.
 * Дрібніше, ніж чотири точки тайла на точку CSS, не показуємо (такі екрани трапляються рідко, а кількість
 * тайлів на екрані росте з квадратом щільності).
 */
const retinaTileSize = (px: number): number => Math.min(px, Math.max(Math.round(px / (window.devicePixelRatio || 1)), Math.round(px / 4)));

/** Скільки тайлів старої мапи тримати про запас поза екраном. */
const OVERLAY_TILE_CACHE = 6;
/** Скільки звільнених текстур кожного розміру MapLibre лишає для повторного використання. */
const TEXTURE_POOL = 2;

/**
 * Обмежує пам'ять графіки, яку займають растрові тайли старої мапи. Кожен завантажений тайл — це текстура
 * (512 × 512 точок зі зменшеними копіями — 1,4 МБ). MapLibre типово тримає про запас уп'ятеро більше тайлів, ніж
 * уміщається на екрані (для тайлів, які показуються дрібно, — понад сто), а текстури звільнених тайлів не
 * видаляє, а складає до 50 штук кожного розміру для повторного використання (тайли Spezialkarte мають три
 * розміри). Коли пам'яті графіки бракує, браузер забирає в сторінки графіку зовсім — біла мапа (src/glloss.ts).
 * Виміряно на екрані 360 × 740 зі щільністю 3 (гортання й зміна масштабу): без обмежень — до 105 МБ, з ними —
 * 8–44 МБ і найбільше 57 МБ (одразу після віддалення до огляду); ті самі аркуші через Allmaps — до 47 МБ.
 * Загального параметра мапи maxTileCacheSize не чіпаємо: він зменшив би запас і для векторної підкладки.
 * Обидва поля — внутрішні для MapLibre (перевірено у версії 6.18); якщо вони зникнуть, збірка не пройде
 * перевірку типів або обмеження просто не подіє — мапа працюватиме, як без нього.
 */
function limitTileMemory(map: MLMap, sourceId: string): void {
  const manager = map.style?.tileManagers?.[sourceId];
  if (manager) manager._maxTileCacheSize = OVERLAY_TILE_CACHE;
  const painter = map.painter?.constructor as { MAX_TEXTURE_POOL_SIZE_PER_BUCKET?: number } | undefined;
  if (painter && typeof painter.MAX_TEXTURE_POOL_SIZE_PER_BUCKET === 'number') painter.MAX_TEXTURE_POOL_SIZE_PER_BUCKET = TEXTURE_POOL;
}

/**
 * Додає стару мапу на мапу MapLibre.
 * - Окрема мапа — одним шаром: зображення або тайли.
 * - Аркуш серії (поле series) — уся серія разом: зведена мозаїка всіх аркушів і власні тайли тих аркушів,
 *   для яких вони є (поле tiles серії).
 * - Якщо мапа чи серія має georef, оригінали в повній якості показуються з серверів IIIF бібліотек (бібліотека
 *   Allmaps вантажить лише видимі шматки потрібної роздільності; аркуші з власними тайлами вона пропускає);
 *   мозаїка чи зображення під ними лишаються запасним шаром.
 */
export function addOldMap(map: MLMap, m: HistMap, opts: { prefix: string; beforeId?: string | string[]; opacity: number }): OldMapHandle {
  const ids: string[] = [];
  let opacity = opts.opacity;
  let removed = false;
  let warped: WarpedLayer | null = null;
  let onImageError: ((e: { layerId?: string }) => void) | null = null;
  // шар, під яким лягає стара мапа: перший наявний з переліку (межі збережених ділянок, інакше мітки місць)
  const before = () => [opts.beforeId ?? []].flat().find((id) => map.getLayer(id));
  const setPointer = () => { map.getCanvas().style.cursor = 'pointer'; };
  const unsetPointer = () => { map.getCanvas().style.cursor = ''; };
  // Шар оригіналів (Allmaps). Зображення й тайли завжди лягають під нього, навіть якщо додаються пізніше за
  // нього: запасна копія над оригіналами закривала б різкі збережені ділянки (так було до п. 38 нотаток).
  const warpedId = `${opts.prefix}-warped`;
  const under = () => (map.getLayer(warpedId) ? warpedId : before());
  const addImage = (id: string, url: string, coordinates: [number, number][]) => {
    map.addSource(id, { type: 'image', url, coordinates: coordinates as Corners });
    map.addLayer({ id, type: 'raster', source: id, paint: { 'raster-opacity': opacity } }, under());
    ids.push(id);
  };
  // Тайли {z}/{x}/{y}. retina — показувати тайл дрібніше, ніж його розмір у пікселях, на стільки, щоб на густому
  // екрані телефона точка тайла не розтягувалась на кілька точок екрана (MapLibre сам щільності екрана для
  // растрових тайлів не враховує, а Allmaps враховує — без цього власні тайли були б помітно м'якші за оригінали).
  const addTiles = (
    id: string,
    t: { url: string; tileSize?: number; minzoom?: number; maxzoom?: number; bounds?: [number, number, number, number] },
    o: { attribution?: string; layerMinzoom?: number; retina?: boolean } = {},
  ) => {
    // Шлях у public/ -> повна адреса. Не через new URL(url, …): він закодував би дужки {z}/{x}/{y}.
    const url = /^https?:\/\//.test(t.url) ? t.url : new URL('.', document.baseURI).href + t.url;
    const size = t.tileSize ?? 256;
    map.addSource(id, {
      type: 'raster', tiles: [url], tileSize: o.retina ? retinaTileSize(size) : size,
      ...(o.attribution ? { attribution: o.attribution } : {}),
      ...(t.minzoom !== undefined ? { minzoom: t.minzoom } : {}),
      ...(t.maxzoom !== undefined ? { maxzoom: t.maxzoom } : {}),
      // поза межами тайлів немає: без bounds MapLibre запитував би їх і отримував 404
      ...(t.bounds ? { bounds: t.bounds } : {}),
    });
    limitTileMemory(map, id);
    map.addLayer({ id, type: 'raster', source: id, paint: { 'raster-opacity': opacity }, ...(o.layerMinzoom !== undefined ? { minzoom: o.layerMinzoom } : {}) }, under());
    ids.push(id);
  };

  const series = seriesById(m.series);
  const offline = navigator.onLine === false;
  // Власні тайли частини аркушів серії в повній якості: ці аркуші показуються з них і з мережею, і без неї.
  // Без мережі — лише коли їхній пакет завантажено; інакше все лишається, як без тайлів: ці аркуші малює Allmaps
  // зі збережених ділянок (так ділянки, збережені до появи пакета, працюють і далі).
  const tiles = series?.tiles && (!offline || !series.tiles.pack || installed(series.tiles.pack as PackId)) ? series.tiles : undefined;
  // Без мережі оригінали IIIF є лише на збережених ділянках (src/offlineareas.ts): запасні зображення лишаються
  // на всіх масштабах під ними. Якщо жодної ділянки не збережено, шар оригіналів без мережі не потрібен зовсім.
  const georef = hasWebGL2() && (!offline || savedAreas().length > 0) ? (series ? series.georef : m.georef) : undefined;
  const members = series ? seriesSheets(m) : [m];
  const ovId = `${opts.prefix}-ov`, imgId = `${opts.prefix}-0`, tilesId = `${opts.prefix}-t`;

  // Підпис джерел у кнопці «i» мапи: невидимий шар з атрибуцією, поки стара мапа показана.
  const credits = series?.attribution ?? [...new Set(members.map((x) => x.attribution))].join('; ');
  const attrId = `${opts.prefix}-attr`;
  map.addSource(attrId, { type: 'geojson', data: { type: 'FeatureCollection', features: [] }, attribution: credits });
  map.addLayer({ id: attrId, type: 'circle', source: attrId, paint: { 'circle-radius': 0 } });
  ids.push(attrId);

  let syncFallback: (() => void) | null = null;
  let offAreas: (() => void) | null = null;
  let onRestored: (() => void) | null = null;
  const vectorIds: { id: string; prop: 'fill-opacity' | 'line-opacity' | 'circle-opacity' | 'circle-stroke-opacity'; k: number }[] = [];
  const clickLayers: string[] = [];
  let onClick: ((e: MapLayerMouseEvent) => void) | null = null;
  let popup: Popup | null = null;
  if (!series && m.type === 'geojson' && m.legend?.length) {
    // Векторна накладка з умовними знаками: кожен вид об'єктів (properties.kind) малюється своїм стилем,
    // натискання показує підказку з назвою, поясненням точності й джерелом.
    const id = `${opts.prefix}-v`;
    map.addSource(id, { type: 'geojson', data: { type: 'FeatureCollection', features: [] } });
    ids.push(id);
    const width: ExpressionSpecification = ['interpolate', ['linear'], ['zoom'], 8, 1.2, 12, 2.4, 15, 3.6];
    // площі знизу, далі лінії, кружки зверху
    const order = { fill: 0, line: 1, dash: 1, longdash: 1, point: 2 } as const;
    for (const it of [...m.legend].sort((a, b) => order[a.style] - order[b.style])) {
      const lid = `${id}-${it.kind}`;
      const filter: FilterSpecification = ['==', ['get', 'kind'], it.kind];
      if (it.style === 'fill') {
        map.addLayer({ id: lid, type: 'fill', source: id, filter, paint: { 'fill-color': it.color, 'fill-opacity': 0.55 * opacity, 'fill-outline-color': it.color } }, before());
        vectorIds.push({ id: lid, prop: 'fill-opacity', k: 0.55 });
      } else if (it.style === 'point') {
        map.addLayer({ id: lid, type: 'circle', source: id, filter, paint: {
          'circle-radius': ['interpolate', ['linear'], ['zoom'], 8, 3, 12, 5, 15, 7],
          'circle-color': it.color, 'circle-stroke-color': '#ffffff', 'circle-stroke-width': 1.5,
          'circle-opacity': opacity, 'circle-stroke-opacity': opacity,
        } }, before());
        vectorIds.push({ id: lid, prop: 'circle-opacity', k: 1 }, { id: lid, prop: 'circle-stroke-opacity', k: 1 });
      } else {
        const dash = it.style === 'dash' ? [2, 1.5] : it.style === 'longdash' ? [4, 2.5] : undefined;
        map.addLayer({ id: lid, type: 'line', source: id, filter, layout: { 'line-cap': dash ? 'butt' : 'round', 'line-join': 'round' },
          paint: { 'line-color': it.color, 'line-width': width, 'line-opacity': opacity, ...(dash ? { 'line-dasharray': dash } : {}) } }, before());
        vectorIds.push({ id: lid, prop: 'line-opacity', k: 1 });
      }
      ids.unshift(lid);
      clickLayers.push(lid);
    }
    const legend = m.legend;
    onClick = (e: MapLayerMouseEvent) => {
      const f = e.features?.[0];
      const it = legend.find((x) => x.kind === f?.properties?.kind);
      if (!f || !it) return;
      // натиснули на мітку місця поверх накладки — відкривається картка місця, підказка не потрібна
      const placeLayers = ['places-dot', 'places-halo'].filter((l) => map.getLayer(l));
      if (placeLayers.length && map.queryRenderedFeatures(e.point, { layers: placeLayers }).length) return;
      // MapLibre віддає вкладені об'єкти властивостей рядком JSON
      const ltext = (v: unknown): string => {
        if (!v) return '';
        try { return lt((typeof v === 'string' ? JSON.parse(v) : v) as LText); } catch { return ''; }
      };
      const name = ltext(f.properties?.name);
      const fnote = ltext(f.properties?.note);
      const url = f.properties?.url && /^https:\/\//.test(String(f.properties.url)) ? String(f.properties.url) : '';
      const host = url ? new URL(url).hostname.replace(/^www\./, '') : '';
      const src = it.source;
      const html = `<div class="ov-pop"><strong>${esc(lt(it.label))}</strong>${name ? `<div class="ov-name">${esc(name)}</div>` : ''}`
        + (fnote ? `<p>${esc(fnote)}</p>` : '')
        + (it.note ? `<p>${esc(lt(it.note))}</p>` : '')
        + (src ? `<p class="ov-src">${t('sources')}: ${src.url ? `<a href="${esc(src.url)}" target="_blank" rel="noopener">${esc(src.title)}</a>` : esc(src.title)}</p>` : '')
        + (url ? `<p class="ov-src"><a href="${esc(url)}" target="_blank" rel="noopener">${esc(host)}</a></p>` : '')
        + '</div>';
      popup?.remove();
      popup = new Popup({ maxWidth: '280px', closeButton: true }).setLngLat(e.lngLat).setHTML(html).addTo(map);
    };
    for (const lid of clickLayers) {
      map.on('click', lid, onClick);
      map.on('mouseenter', lid, setPointer);
      map.on('mouseleave', lid, unsetPointer);
    }
    void loadVectorOverlay(m.url ?? '').then((data) => {
      if (removed) return;
      (map.getSource(id) as GeoJSONSource | undefined)?.setData(data);
    }).catch((e) => console.warn('Векторна накладка:', e));
  } else if (!series && m.type === 'geojson') {
    // Векторна накладка: заливка й контур; дані вантажаться ліниво.
    const id = `${opts.prefix}-v`;
    map.addSource(id, { type: 'geojson', data: { type: 'FeatureCollection', features: [] } });
    map.addLayer({ id: `${id}-fill`, type: 'fill', source: id, paint: { 'fill-color': '#2f7fd8', 'fill-opacity': 0.45 * opacity } }, before());
    map.addLayer({ id: `${id}-line`, type: 'line', source: id, paint: { 'line-color': '#1b4f8f', 'line-width': ['interpolate', ['linear'], ['zoom'], 6, 0.6, 12, 1.6], 'line-opacity': opacity } }, before());
    ids.push(`${id}-fill`, `${id}-line`, id);
    vectorIds.push({ id: `${id}-fill`, prop: 'fill-opacity', k: 0.45 }, { id: `${id}-line`, prop: 'line-opacity', k: 1 });
    void loadVectorOverlay(m.url ?? '').then((data) => {
      if (removed) return;
      (map.getSource(id) as GeoJSONSource | undefined)?.setData(data);
    }).catch((e) => console.warn('Векторна накладка:', e));
  } else if (!series) {
    if (m.type === 'image' && m.url && m.coordinates) addImage(imgId, m.url, m.coordinates);
    else if (m.type === 'xyz' && m.url) addTiles(imgId, { ...m, url: m.url }, { attribution: m.attribution });
  } else {
    // Серія: мозаїка всіх аркушів (дрібні масштаби й запасний шар там, де немає нічого кращого) і власні тайли
    // частини аркушів у повній якості. Оригінали решти аркушів — нижче, шаром Allmaps.
    if (series.overview) addImage(ovId, series.overview.url, series.overview.coordinates);
    if (tiles) addTiles(tilesId, tiles, { layerMinzoom: tiles.minzoom, retina: true });
  }

  // Запасні зображення (мозаїка серії чи єдине зображення мапи) лишаються на всіх масштабах, коли оригінали з IIIF
  // покривають не все: без мережі (Allmaps малює лише збережені ділянки, на місці решти service worker віддає
  // прозорі шматки — public/sw-extra.js) і без шару оригіналів зовсім (немає WebGL2 чи збережених ділянок).
  // При повній непрозорості вони просто закриті різкими шарами. При неповній під різкими шарами просвічувала б
  // друга, грубша копія («подвійне» зображення), а вирізати її лише там MapLibre не вміє — тому ховаємо запасні,
  // коли різке (власні тайли серії й збережені ділянки) займає щонайменше половину екрана: тоді поза ним старої
  // мапи не видно; коли менше — показуємо.
  const sharpFrom = Math.min(series?.allmapsMinzoom ?? (georef ? 0 : 99), tiles?.minzoom ?? 99);
  if ((georef && offline) || (tiles && !georef)) {
    let areas = georef ? savedAreas() : [];
    // яка частка видимої частини мапи різка: сітка 5×5 точок екрана (тож і поворот мапи враховано)
    const sharpShare = () => {
      const c = map.getCanvas();
      const b = tiles?.bounds;
      let n = 0;
      for (let i = 0; i <= 4; i++) for (let j = 0; j <= 4; j++) {
        const p = map.unproject([c.clientWidth * (0.01 + 0.245 * i), c.clientHeight * (0.01 + 0.245 * j)]);
        const x = p.lng, y = p.lat;
        if ((b && x >= b[0] && x <= b[2] && y >= b[1] && y <= b[3]) || areas.some((a) => x >= a.bbox[0] && x <= a.bbox[2] && y >= a.bbox[1] && y <= a.bbox[3])) n++;
      }
      return n / 25;
    };
    syncFallback = () => {
      const hide = opacity < 1 && map.getZoom() >= sharpFrom && sharpShare() >= 0.5;
      for (const id of [ovId, imgId]) if (map.getLayer(id)) map.setLayoutProperty(id, 'visibility', hide ? 'none' : 'visible');
    };
    map.on('move', syncFallback);
    // ділянку можна видалити й без мережі
    if (georef) offAreas = onAreasChange(() => { areas = savedAreas(); syncFallback?.(); });
    syncFallback();
  }

  if (georef) {
    const layerId = warpedId;
    // Бібліотеку вантажимо лише тоді, коли справді показуємо стару мапу. Після втрати графіки шар додається
    // знову (див. onRestored нижче); запасні шари й обробники налаштовуються лише раз (setupDone).
    let setupDone = false;
    const addWarped = () => import('@allmaps/maplibre').then(({ WarpedMapLayer }) => {
      if (removed || map.getLayer(layerId)) return;
      const layer = new WarpedMapLayer({
        layerId, ...ALLMAPS_BUFFER, ...(series?.grayscale ? { saturation: 0 } : {}),
        // Без мережі оглядові плитки (найгрубіший рівень на весь аркуш) не потрібні: під оригіналами лежать запасні
        // зображення, а оглядова плитка аркуша зі збереженою ділянкою закривала б їх розмитою копією.
        ...(offline ? { overviewTilesMaxResolution: 0 } : {}),
      }) as unknown as WarpedLayer;
      // Allmaps рахує масштаб з розміру полотна: на схованій мапі (відкрито інший розділ) розмір нульовий,
      // проєкція дає NaN і кидає помилку — тоді не малюємо
      const draw = layer.render.bind(layer);
      layer.render = (...args) => {
        const c = map.getCanvas();
        if (c.offsetWidth > 0 && c.offsetHeight > 0) draw(...args);
      };
      map.addLayer(layer, before());
      // дрібніше за allmapsMinzoom шар прихований: MapLibre не викликає render, тож Allmaps нічого не вантажить
      if (series?.allmapsMinzoom) map.setLayerZoomRange(layerId, series.allmapsMinzoom, 24);
      warped = layer;
      layer.setOpacity(opacity);
      const georefUrl = new URL(georef, document.baseURI).href;
      // Аркуші, які показуються власними тайлами, Allmaps пропускає: з прив'язки серії беремо решту.
      const skip = new Set(tiles?.sheets ?? []);
      const loaded = skip.size
        ? fetch(georefUrl).then((r) => {
            if (!r.ok) throw new Error(`${r.status}: ${georefUrl}`);
            return r.json() as Promise<{ items?: { id?: string }[] }>;
          }).then((a) => layer.addGeoreferenceAnnotation({ ...a, items: (a.items ?? []).filter((it) => !skip.has(String(it.id ?? '').split('#').pop() ?? '')) }))
        : layer.addGeoreferenceAnnotationByUrl(georefUrl);
      return loaded.then(() => {
        if (removed || setupDone) return;
        setupDone = true;
        // З мережею запасне зображення під оригіналами ховаємо там, де малює Allmaps: інакше при неповній
        // прозорості дві копії накладаються (трохи різна прив'язка дає «подвійне» зображення).
        // Без мережі воно лишається (див. syncFallback вище).
        if (offline) {
          syncFallback?.();
        } else if (series && map.getLayer(ovId)) {
          if (series.allmapsMinzoom) map.setLayerZoomRange(ovId, 0, series.allmapsMinzoom);
          else map.setLayoutProperty(ovId, 'visibility', 'none');
        } else if (!series && map.getLayer(imgId)) map.setLayoutProperty(imgId, 'visibility', 'none');
        // Allmaps не повторює невдалий запит info.json аркуша (збій сервера бібліотеки): тоді повертаємо
        // запасне зображення на всі масштаби, щоб на місці аркуша не лишилося дірки.
        onImageError = (e: { layerId?: string }) => {
          if (removed || e.layerId !== layerId) return;
          if (map.getLayer(ovId)) { map.setLayerZoomRange(ovId, 0, 24); map.setLayoutProperty(ovId, 'visibility', 'visible'); }
          if (map.getLayer(imgId)) map.setLayoutProperty(imgId, 'visibility', 'visible');
        };
        (map as unknown as Evented).on('imageinfofetcherror', onImageError);
      });
    }).catch((e) => console.warn('Allmaps:', e));
    void addWarped();
    // Після втрати графіки MapLibre знімає шар Allmaps (onRemove) і перебудовує стиль зі знімка вже без нього
    // (власні шари WebGL відновити не може): коли стиль перечитано, додаємо шар знову.
    onRestored = () => {
      map.once('style.load', () => {
        if (removed) return;
        if (warped && !map.getLayer(warped.id)) warped = null;
        void addWarped();
      });
    };
    map.on('webglcontextrestored', onRestored);
  }

  return {
    closePopup() {
      popup?.remove();
      popup = null;
    },
    setOpacity(v) {
      opacity = v;
      for (const id of ids) if (map.getLayer(id) && map.getLayer(id)!.type === 'raster') map.setPaintProperty(id, 'raster-opacity', v);
      for (const x of vectorIds) if (map.getLayer(x.id)) map.setPaintProperty(x.id, x.prop, x.k * v);
      warped?.setOpacity(v);
      syncFallback?.();
    },
    remove() {
      removed = true;
      if (syncFallback) map.off('move', syncFallback);
      offAreas?.();
      if (onImageError) (map as unknown as Evented).off('imageinfofetcherror', onImageError);
      if (onRestored) map.off('webglcontextrestored', onRestored);
      if (warped && map.getLayer(warped.id)) map.removeLayer(warped.id);
      warped = null;
      if (onClick) for (const lid of clickLayers) {
        map.off('click', lid, onClick);
        map.off('mouseenter', lid, setPointer);
        map.off('mouseleave', lid, unsetPointer);
      }
      unsetPointer();
      popup?.remove();
      popup = null;
      for (const id of ids) {
        if (map.getLayer(id)) map.removeLayer(id);
        if (map.getSource(id)) map.removeSource(id);
      }
      ids.length = 0;
    },
  };
}

/** Пункти списку старих мап: аркуші однієї серії — одним пунктом (значення — вибраний аркуш або перший). */
export function mapChoices(list: HistMap[], selectedId?: string | null): { value: string; label: string }[] {
  const out: { value: string; label: string }[] = [];
  const seen = new Set<string>();
  for (const m of list) {
    const s = seriesById(m.series);
    if (!s) { out.push({ value: m.id, label: `${lt(m.title)} (${typeof m.year === 'object' ? lt(m.year) : m.year})` }); continue; }
    if (seen.has(s.id)) continue;
    seen.add(s.id);
    const members = list.filter((x) => x.series === s.id);
    // типово — аркуш з Göd, щоб «Порівняти» відкривалося на околицях Göd
    const value = members.some((x) => x.id === selectedId) ? selectedId! : (members.find((x) => sheetCovers(x, GOD)) ?? members[0]).id;
    out.push({ value, label: lt(s.title) });
  }
  return out;
}

const GOD: [number, number] = [19.14, 47.7];
function sheetCovers(s: HistMap, p: [number, number]): boolean {
  const b = mapBox(s);
  return !!b && p[0] > b[0] && p[0] < b[2] && p[1] > b[1] && p[1] < b[3];
}

/** Межі мапи [захід, південь, схід, північ]: з кутів зображення або з bounds тайлів. */
export function mapBox(m: HistMap): [number, number, number, number] | null {
  const c = m.coordinates;
  if (c && c.length === 4) return [Math.min(c[0][0], c[3][0]), Math.min(c[2][1], c[3][1]), Math.max(c[1][0], c[2][0]), Math.max(c[0][1], c[1][1])];
  return m.bounds ?? null;
}

/** Чи покриває мапа (або будь-який аркуш її серії) точку. */
export function mapCovers(m: HistMap, p: [number, number]): boolean {
  return seriesSheets(m).some((s) => sheetCovers(s, p));
}
