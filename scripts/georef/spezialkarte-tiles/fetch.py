#!/usr/bin/env python3
"""Скани аркушів Spezialkarte 1:75 000 для власних тайлів: завантаження з серверів IIIF бібліотек.

Аркуші й адреси служб IIIF беруться з прив'язки public/georef/spezialkarte-75000.json (елемент «…#15-XX»).
- IOS Реґенсбурґ (iiif.ios-regensburg.de, Cantaloupe): цілий аркуш сервер не віддає («max_pixels»), найбільша
  дозволена область — 2048 × 2048 px, тому аркуш береться областями 2048 px (20–48 запитів на аркуш).
  У кожен JPEG вбудовано профіль сканера «OS10000_A2_B5_mG» (411 КБ). Браузер застосовує його під час декодування
  (так бачить шматки Allmaps), а без нього значення на ~38 рівнів темніші. Тому тут профіль теж застосовується:
  профіль → sRGB, намір «relative colorimetric» — з браузером (Chrome, createImageBitmap) збігається в межах
  2 рівнів (середня різниця 0,6), «perceptual» — у межах 4.
- NYPL (iiif.nypl.org): цілий аркуш одним запитом full/max, профілю немає.

Далі колір зводиться до сірого тією самою формулою, що в шейдері Allmaps (0,21 R + 0,71 G + 0,07 B), і аркуш
зберігається цілим масивом <work>/gray/<аркуш>.npy (uint8) — з нього тайли будує sptiles.py.

Запуск: python3 -I fetch.py <робоча тека> [аркуш …]      (аркуші типово — 12 довкола Göd, Vác і Dunakeszi)
Завантажені частини лежать у <work>/scans/<аркуш>/ і вдруге не завантажуються. Між запитами пауза 1,5 с.
"""
import io, json, os, subprocess, sys, time
import numpy as np
from PIL import Image, ImageCms

Image.MAX_IMAGE_PIXELS = None
HERE = os.path.dirname(os.path.abspath(__file__))
GEOREF = os.path.join(HERE, '..', '..', '..', 'public', 'georef', 'spezialkarte-75000.json')
# два аркуші з Göd, Vác і Dunakeszi (14:XX, 15:XX) і всі сусідні: зони 13–16 × колони XIX–XXI
BLOCK = [f'{z}-{c}' for z in (13, 14, 15, 16) for c in ('XIX', 'XX', 'XXI')]
UA = 'histmap-research/1.0 (personal non-commercial project; curl)'
PART = 2048
PAUSE = 1.5


def items():
    out = {}
    for it in json.load(open(GEOREF, encoding='utf-8'))['items']:
        sid = it['id'].rsplit('#', 1)[-1]
        src = it['target']['source']
        out[sid] = (src['id'].rstrip('/'), int(src['width']), int(src['height']))
    return out


def get(url, path):
    """Завантажити url у файл path (якщо його ще немає й він не зіпсований); повтори при збоях."""
    if os.path.exists(path):
        try:
            Image.open(path).verify()
            return False
        except Exception:
            os.remove(path)
    for attempt, wait in enumerate((0, 10, 30, 60, 120)):
        if wait: time.sleep(wait)
        tmp = path + '.part'
        r = subprocess.run(['curl', '-sS', '-m', '300', '-A', UA, '-o', tmp, '-w', '%{http_code}', url], capture_output=True, text=True)
        code = r.stdout.strip()
        if code == '200':
            try:
                Image.open(tmp).verify()
                os.replace(tmp, path)
                time.sleep(PAUSE)
                return True
            except Exception as e:
                print('   зіпсований файл', e, flush=True)
        else:
            print(f'   {code} {r.stderr.strip()[:120]} (спроба {attempt + 1})', flush=True)
    raise SystemExit(f'не вдалося завантажити {url}')


_srgb = ImageCms.createProfile('sRGB')
_tf = {}


def gray(path):
    """JPEG → сірий uint8 так, як його показує Allmaps у браузері: профіль сканера → sRGB, далі 0,21R+0,71G+0,07B."""
    im = Image.open(path)
    icc = im.info.get('icc_profile')
    im = im.convert('RGB')
    if icc:
        key = hash(icc)
        if key not in _tf:
            _tf[key] = ImageCms.buildTransform(ImageCms.ImageCmsProfile(io.BytesIO(icc)), _srgb, 'RGB', 'RGB', renderingIntent=ImageCms.Intent.RELATIVE_COLORIMETRIC)
        im = ImageCms.applyTransform(im, _tf[key])
    a = np.asarray(im, dtype=np.float32)
    return np.clip(np.rint(0.21 * a[..., 0] + 0.71 * a[..., 1] + 0.07 * a[..., 2]), 0, 255).astype(np.uint8)


def main():
    if len(sys.argv) < 2: raise SystemExit(__doc__)
    work = sys.argv[1]
    want = sys.argv[2:] or BLOCK
    all_items = items()
    os.makedirs(os.path.join(work, 'gray'), exist_ok=True)
    for sid in want:
        service, W, H = all_items[sid]
        out = os.path.join(work, 'gray', f'{sid}.npy')
        if os.path.exists(out):
            print(sid, 'уже є', flush=True)
            continue
        d = os.path.join(work, 'scans', sid)
        os.makedirs(d, exist_ok=True)
        big = np.zeros((H, W), np.uint8)
        t0 = time.time()
        if 'nypl.org' in service:
            p = os.path.join(d, 'full.jpg')
            get(f'{service}/full/max/0/default.jpg', p)
            g = gray(p)
            if g.shape != (H, W): raise SystemExit(f'{sid}: розмір {g.shape[::-1]} замість {(W, H)}')
            big[:] = g
            n = 1
        else:
            n = 0
            for y in range(0, H, PART):
                for x in range(0, W, PART):
                    w, h = min(PART, W - x), min(PART, H - y)
                    p = os.path.join(d, f'{x}_{y}.jpg')
                    get(f'{service}/{x},{y},{w},{h}/{w},/0/default.jpg', p)
                    g = gray(p)
                    if g.shape != (h, w): raise SystemExit(f'{sid}: частина {x},{y} має розмір {g.shape[::-1]} замість {(w, h)}')
                    big[y:y + h, x:x + w] = g
                    n += 1
        np.save(out, big)
        print(f'{sid}: {W}×{H}, частин {n}, {time.time() - t0:.0f} с, середній тон {big.mean():.1f}', flush=True)


if __name__ == '__main__':
    main()
