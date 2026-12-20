#!/usr/bin/env python3
"""Download USGS 3DEP lidar tiles (hillshade + slope colours) for one area, to host them ourselves.

USGS renders these on demand, which takes seconds per tile. Saving them once as plain files
lets GitHub Pages serve them instantly. The data is public domain (USGS 3DEP).

Usage:  python3 tools/build_lidar_tiles.py            (skips tiles already downloaded)
Writes: tiles/lidar/hs/{z}/{x}/{y}.jpg and tiles/lidar/slope/{z}/{x}/{y}.png, plus tiles/lidar/coverage.json
The bbox, zooms and slope colours must match LIDAR_LOCAL and SLOPE_BANDS in index.html.
"""
import json, math, os, sys, time, urllib.parse, urllib.request
from concurrent.futures import ThreadPoolExecutor

BBOX = (-111.85, 40.45, -111.48, 40.72)          # west, south, east, north: Central Wasatch
ZOOMS = range(12, 16)                             # 12..15; the map stretches z15 for closer zooms
SIZE = 512                                        # pixels per tile (sharp on phones)
SLOPE_BANDS = [(0, (255, 255, 255)), (20, (80, 190, 80)), (27, (20, 100, 40)), (30, (255, 150, 0)),
               (35, (235, 45, 30)), (40, (190, 0, 120)), (45, (110, 35, 175)), (50, (35, 35, 80))]
SERVICE = 'https://elevation.nationalmap.gov/arcgis/rest/services/3DEPElevation/ImageServer/exportImage'
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'tiles', 'lidar')

def slope_rule():
    lo = [b[0] for b in SLOPE_BANDS]; hi = lo[1:] + [91]
    return {'rasterFunction': 'Colormap', 'rasterFunctionArguments': {
        'Colormap': [[i + 1, *c] for i, (_, c) in enumerate(SLOPE_BANDS)],
        'Raster': {'rasterFunction': 'Remap', 'outputPixelType': 'U8', 'rasterFunctionArguments': {
            'InputRanges': [v for pair in zip(lo, hi) for v in pair], 'OutputValues': list(range(1, len(lo) + 1)),
            'Raster': {'rasterFunction': 'Slope Degrees'}}}}}

KINDS = {
    'hs':    ('jpg', {'format': 'jpg', 'compressionQuality': 72}, {'rasterFunction': 'Hillshade Multidirectional'}),
    'slope': ('png', {'format': 'png8'}, slope_rule()),
}

def tile_xy(lon, lat, z):
    n = 2 ** z; r = math.radians(lat)
    return int((lon + 180) / 360 * n), int((1 - math.log(math.tan(r) + 1 / math.cos(r)) / math.pi) / 2 * n)

def tile_bbox_3857(z, x, y):
    size = 2 * 20037508.342789244 / 2 ** z
    minx = -20037508.342789244 + x * size; maxy = 20037508.342789244 - y * size
    return minx, maxy - size, minx + size, maxy

def tiles():
    for z in ZOOMS:
        x0, y0 = tile_xy(BBOX[0], BBOX[3], z); x1, y1 = tile_xy(BBOX[2], BBOX[1], z)
        for x in range(x0, x1 + 1):
            for y in range(y0, y1 + 1):
                yield z, x, y

def fetch(job):
    kind, (z, x, y) = job
    ext, fmt, rule = KINDS[kind]
    path = os.path.join(OUT, kind, str(z), str(x), f'{y}.{ext}')
    if os.path.exists(path) and os.path.getsize(path) > 0:
        return 0
    q = {'bbox': ','.join(f'{v:.2f}' for v in tile_bbox_3857(z, x, y)), 'bboxSR': 3857, 'imageSR': 3857,
         'size': f'{SIZE},{SIZE}', 'f': 'image', 'renderingRule': json.dumps(rule), **fmt}
    url = SERVICE + '?' + urllib.parse.urlencode(q)
    for attempt in range(5):
        try:
            req = urllib.request.Request(url, headers={'User-Agent': 'wasatch-slope-map tile builder'})
            with urllib.request.urlopen(req, timeout=120) as r:
                data = r.read()
            if not (data[:3] == b'\xff\xd8\xff' or data[:4] == b'\x89PNG'):
                raise ValueError(data[:200])
            os.makedirs(os.path.dirname(path), exist_ok=True)
            tmp = path + '.part'
            with open(tmp, 'wb') as f:
                f.write(data)
            os.replace(tmp, path)
            return len(data)
        except Exception as e:
            if attempt == 4:
                print(f'FAILED {kind} {z}/{x}/{y}: {e}', flush=True)
                return -1
            time.sleep(3 * (attempt + 1))

def main():
    only = sys.argv[1:]  # optional: "test" downloads just a few tiles
    jobs = [(k, t) for t in tiles() for k in KINDS]
    if only == ['test']:
        jobs = jobs[:4]
    print(f'{len(jobs)} tiles to check', flush=True)
    done = got = failed = 0
    with ThreadPoolExecutor(max_workers=4) as pool:   # be polite to the USGS server
        for n in pool.map(fetch, jobs):
            done += 1
            if n > 0: got += n
            if n < 0: failed += 1
            if done % 100 == 0:
                print(f'{done}/{len(jobs)} done, {got / 1e6:.0f} MB new, {failed} failed', flush=True)
    with open(os.path.join(OUT, 'coverage.json'), 'w') as f:
        json.dump({'bbox': BBOX, 'minzoom': min(ZOOMS), 'maxzoom': max(ZOOMS), 'size': SIZE}, f)
    print(f'finished: {done} tiles, {got / 1e6:.0f} MB new, {failed} failed', flush=True)

if __name__ == '__main__':
    main()
