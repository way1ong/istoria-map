export type Lang = 'uk' | 'hu';

/** Локалізований текст: українська обов'язкова, угорська необов'язкова. */
export interface LText {
  uk: string;
  hu?: string;
}

export interface Source {
  title: string;
  url?: string;
  /** Уточнення: сторінка, дата доступу, що саме підтверджує. */
  note?: string;
}

export interface Period {
  id: string;
  name: LText;
  /** Рік від (від'ємні значення = до н. е.). */
  from: number;
  /** Рік до; null = до сьогодні. */
  to: number | null;
  color: string;
  summary: LText;
  sources: Source[];
}

export type CoordsPrecision = 'exact' | 'approximate' | 'settlement';
export type PlaceType =
  | 'settlement'
  | 'archaeological'
  | 'church'
  | 'castle'
  | 'monument'
  | 'nature'
  | 'farmstead'
  | 'inn'
  | 'mill'
  /** Укріплення світових війн: окопи, рови, бункери, опорні пункти. */
  | 'military'
  /** Знахідка (data/finds/*.json): скарб, поховання, окрема річ; на мапі — місце, де її знайдено. */
  | 'find'
  | 'other';

/** Ілюстрація в тексті (data/illustrations.json): як фото, але автора можна дати двома мовами («невідомий автор»). */
export interface Illustration extends Omit<Photo, 'author'> {
  author: string | LText;
}

export interface Photo {
  /** URL зображення або шлях у public/photos/. */
  url: string;
  author: string;
  license: string;
  licenseUrl?: string;
  /** Сторінка, звідки взято зображення. */
  source: string;
  caption?: LText;
}

export interface Place {
  id: string;
  name: LText;
  type: PlaceType;
  /** [довгота, широта] */
  coords: [number, number];
  coordsPrecision: CoordsPrecision;
  periods: string[];
  /** true, якщо об'єкта вже немає на місцевості (хутір, корчма, млин зі старої мапи). */
  vanished?: boolean;
  summary: LText;
  /** Markdown */
  description?: LText;
  photos?: Photo[];
  sources: Source[];
  /** Лише для знахідок (type: 'find', файли data/finds/*.json). */
  find?: FindInfo;
}

export type DatePrecision = 'exact' | 'approximate' | 'tradition';

/** Вид знахідки: скарб, монети, поховання, жертвоприношення, окрема річ, рештки людини. */
export type FindKind = 'hoard' | 'coins' | 'burial' | 'ritual' | 'object' | 'remains';
/** Як знайдено: розкопки, випадково (оранка, будівництво, земляні роботи), металошукачем разом з музеєм, обставини невідомі. */
export type FindHow = 'excavation' | 'chance' | 'detector' | 'unknown';

/** Де зберігається знахідка. */
export interface FindKeeper {
  name: LText;
  /** id картки місця (музею), якщо вона є в data/places. */
  place?: string;
  /** [довгота, широта] музею, якщо картки місця немає: для посилання «Маршрут до музею». */
  coords?: [number, number];
  note?: LText;
}

export interface FindInfo {
  kind: FindKind;
  /**
   * Коли і як знайдено. Дата — як у подіях: "1799", "1926-04", "1971-03-05". Чого джерела не кажуть, того не пишуть:
   * без року немає date і precision, без відомих обставин — how; тоді в картці лишається решта (хоча б примітка).
   */
  found: { date?: string; to?: string; precision?: DatePrecision; how?: FindHow; note?: LText };
  /** Де зберігається; якщо джерела цього не кажуть, поле не пишуть — у картці буде «у використаних джерелах не сказано». */
  keptAt?: FindKeeper[];
  /** Доля знахідки, якщо вона втрачена чи розпорошена. */
  fate?: LText;
  /** Місце знахідки нині за кордоном Угорщини. */
  abroad?: boolean;
  /** Точне місце знахідки загальновідоме й відкрите для відвідувачів (музей, пам'ятка) — лише тоді coordsPrecision може бути exact. */
  spotPublic?: boolean;
  /** Пояснення до місця на мапі (напр. «місце знахідки достеменно невідоме»). */
  spotNote?: LText;
}

/** Знахідка — це місце з типом find і блоком find. */
export type Find = Place & { type: 'find'; find: FindInfo };

/** data/finds.json: вступ до розділу «Знахідки» (Markdown). */
export interface FindsDoc {
  intro: LText;
}

export interface HistEvent {
  id: string;
  title: LText;
  date: { from: string; to?: string; precision: DatePrecision };
  period: string;
  places: string[];
  coords?: [number, number];
  summary: LText;
  description?: LText;
  photos?: Photo[];
  sources: Source[];
}

export interface HistMap {
  id: string;
  title: LText;
  /** Рік або підпис дати; можна двомовно: {"uk": "бл. 1910", "hu": "1910 körül"}. */
  year: number | string | LText;
  author?: string;
  license: string;
  licenseUrl?: string;
  attribution: string;
  source: Source;
  /** Окремі джерела частин мапи (наприклад, аркушів, з яких складено тайли). */
  sources?: Source[];
  /**
   * image: один скан з 4 кутами; xyz: тайли {z}/{x}/{y} (повна адреса https:// або шлях у public/,
   * напр. tiles/generalkarte/{z}/{x}/{y}.avif); geojson: векторний шар (url — шлях у data/, напр. water/…geojson);
   * sheet: аркуш серії без власного зображення — його показує серія (мозаїка, власні тайли, оригінали IIIF),
   * а запис лишається описом аркуша (рік, джерело, межі) і пунктом, яким серію вибирають у списку.
   */
  type: 'image' | 'xyz' | 'geojson' | 'sheet';
  /** Адреса зображення, тайлів чи файлу GeoJSON; у sheet немає. */
  url?: string;
  /** Для image і sheet: 4 кути [NW, NE, SE, SW] як [lon, lat]. */
  coordinates?: [number, number][];
  /** Для xyz: розмір тайла в пікселях (типово 256). */
  tileSize?: number;
  /** Для xyz: найменший і найбільший зум, для яких є тайли (ближче MapLibre збільшує тайли maxzoom). */
  minzoom?: number;
  maxzoom?: number;
  /** Для xyz: межі покриття [захід, південь, схід, північ]; тайли поза ними не запитуються. */
  bounds?: [number, number, number, number];
  periods?: string[];
  /** Серія з data/map-series.json: аркуші однієї серії показуються разом. */
  series?: string;
  /** Номер аркуша в серії, напр. "14:XX". */
  sheet?: string;
  /** Georeference Annotation (шлях у public/): оригінал у повній якості з сервера IIIF бібліотеки через Allmaps. */
  georef?: string;
  /** Для geojson: умовні знаки за properties.kind об'єктів (без legend шар малюється як водойми — заливкою й контуром). */
  legend?: LegendItem[];
  /** Поки накладку вибрано, на мапі лишаються мітки лише цих типів місць (напр. ["military"] для укріплень). */
  placeTypes?: PlaceType[];
}

/** Умовний знак векторної накладки: як малювати об'єкти з properties.kind, що писати в легенді й у підказці. */
export interface LegendItem {
  kind: string;
  label: LText;
  /** line — суцільна лінія, dash — пунктир, longdash — довгий пунктир, fill — площа, point — кружок. */
  style: 'line' | 'dash' | 'longdash' | 'fill' | 'point';
  color: string;
  /** Звідки взято й наскільки точно — показується в підказці при натисканні на об'єкт. */
  note?: LText;
  source?: Source;
}

/** Серія старих мап (data/map-series.json). */
export interface MapSeries {
  id: string;
  title: LText;
  note?: LText;
  /** Зведена мозаїка всіх аркушів серії: видно дрібніше за allmapsMinzoom, а без мережі чи без WebGL2 — запасним шаром на всіх масштабах. */
  overview?: { url: string; coordinates: [number, number][] };
  /**
   * Власні тайли частини аркушів у повній якості (public/tiles/…, зуми minzoom–maxzoom): ці аркуші застосунок показує
   * з них — і з мережею, і без неї (пакет «Без інтернету»), а Allmaps їх пропускає. bounds — прямокутник
   * [захід, південь, схід, північ], який тайли покривають повністю; sheets — аркуші, з яких їх зроблено
   * (кінцівки id елементів прив'язки georef, напр. "15-XX"); pack — назва пакета «Без інтернету» з цими тайлами:
   * без мережі тайли показуються, лише коли пакет завантажено, інакше ці аркуші лишаються за збереженими ділянками.
   */
  tiles?: { url: string; tileSize: number; minzoom: number; maxzoom: number; bounds: [number, number, number, number]; sheets: string[]; pack?: string };
  /** Georeference Annotation усіх аркушів серії (шлях у public/) для показу оригіналів через Allmaps. */
  georef?: string;
  /** Короткий підпис джерел для кнопки «i» мапи (замість підписів кожного аркуша). */
  attribution?: string;
  /** Показувати оригінали IIIF у відтінках сірого (аркуші різних бібліотек мають різний тон паперу). */
  grayscale?: boolean;
  /** Від якого зуму показувати оригінали IIIF; дрібніше видно лише мозаїку (менше запитів на телефоні). */
  allmapsMinzoom?: number;
}

/** Властивості об'єкта в data/routes/*.geojson */
export interface RouteProps {
  id: string;
  period: string;
  kind: 'military' | 'trade' | 'transport' | 'border' | 'growth';
  title: LText;
  /** Початок і кінець руху: "1849-04-09", "1849-04-10T12:00" або рік "324". */
  start?: string;
  end?: string;
  /** Сторона/колір групи, напр. "hu" або "at"; колір беруть із палітри. */
  side?: string;
  note?: LText;
  /** Для kind=growth: ряд значень у часі (населення тощо). */
  values?: { date: string; value: number; label?: LText }[];
  sources: Source[];
}

export interface RouteCollection {
  type: 'FeatureCollection';
  /** Параметри анімації для всього файлу. */
  animation?: {
    event?: string;
    from: string;
    to: string;
    title: LText;
    note?: LText;
  };
  features: {
    type: 'Feature';
    geometry:
      | { type: 'LineString'; coordinates: [number, number][] }
      | { type: 'Point'; coordinates: [number, number] }
      | { type: 'Polygon'; coordinates: [number, number][][] };
    properties: RouteProps;
  }[];
}

/** Сучасна підкладка (data/basemaps.json). */
export interface Basemap {
  id: string;
  title: LText;
  /** Коротка назва для кнопок. */
  short?: LText;
  /**
   * style: готовий стиль MapLibre; raster: тайли зображень; relief: тіньовий рельєф з тайлів висот (tiles) і сучасна вода
   * з векторних тайлів (vector); offline: мапа Угорщини з пристрою (пакет панелі «Без інтернету», url — стиль у public/).
   */
  type: 'style' | 'raster' | 'relief' | 'offline';
  url?: string;
  tiles?: string[];
  /** Для relief: кодування тайлів висот. */
  encoding?: 'terrarium' | 'mapbox';
  /** Для relief: адреса векторних тайлів OpenMapTiles (вода й назви міст). */
  vector?: string;
  /** Ключ API для сервісів, що його вимагають; підставляється замість {key}. */
  key?: string;
  tileSize?: number;
  maxzoom?: number;
  attribution: string;
  license: string;
  licenseUrl?: string;
  source?: Source;
}

/** Історичні кордони одного року (data/borders/y<рік>.geojson). */
export interface BorderCollection {
  type: 'FeatureCollection';
  year: number;
  license: string;
  licenseUrl?: string;
  attribution: string;
  source: Source;
  features: {
    type: 'Feature';
    geometry: { type: 'Polygon' | 'MultiPolygon'; coordinates: unknown };
    properties: { name: string; name_uk: string; name_hu: string; subjecto: string; precision: 1 | 2 | 3 };
  }[];
}

/** Сучасні контури для порівняння (data/borders/modern.geojson). */
export interface ModernOutlines {
  type: 'FeatureCollection';
  license: string;
  attribution: string;
  source: Source;
  features: { type: 'Feature'; geometry: { type: 'Polygon' | 'MultiPolygon'; coordinates: unknown }; properties: { id: string; name_uk: string; name_hu: string } }[];
}

/** Кому інструмент корисніший: пошуковцям з металошукачем чи археологам. */
export type ToolUser = 'detectorist' | 'archaeologist';

export interface ToolCategory {
  id: string;
  name: LText;
  summary: LText;
}

/** data/tools.json: вступ до розділу і порядок підрозділів. */
export interface ToolsDoc {
  intro: LText;
  categories: ToolCategory[];
}

/** data/tools/<id>.json: один інструмент або прийом. */
export interface Tool {
  id: string;
  category: string;
  /** Порядок у межах підрозділу (менше = вище). */
  order: number;
  name: LText;
  users: ToolUser[];
  summary: LText;
  /** Markdown */
  description?: LText;
  photos?: Photo[];
  sources: Source[];
}
