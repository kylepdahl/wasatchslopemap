#!/usr/bin/env python3
"""Build our lidar tiles (hillshade + slope colours) straight from USGS's raw 1 m elevation files.

Much faster than tools/build_lidar_tiles.py, which asks USGS's image service to draw every tile.
Reads only the parts it needs of the public-domain files on Amazon S3, newest survey first.

Needs:  pip install rasterio numpy pillow
Usage:  python3 tools/build_lidar_from_dem.py [--out DIR] [--procs N] -- west south east north
        (ours: -- -112.0 40.2 -111.45 41.4, Provo Peak to Ben Lomond)
Writes: {out}/{hs|slope}/{z}/{x}/{y}.webp for zooms 12-15, skipping tiles that already exist (in any
        format), tiles with gaps in the lidar, and flat tiles (nothing steep enough to be coloured).
        Then rewrites {out}/index.json, the list of tiles the map reads.
SLOPE_BANDS must match index.html.
"""
import argparse, json, math, os, sys, time, urllib.parse, urllib.request
from concurrent.futures import ProcessPoolExecutor, as_completed
import numpy as np

SLOPE_BANDS = [(0, (255, 255, 255)), (20, (80, 190, 80)), (27, (20, 100, 40)), (30, (255, 150, 0)),
               (35, (235, 45, 30)), (40, (190, 0, 120)), (45, (110, 35, 175)), (50, (35, 35, 80))]
ZMIN, ZMAX, SIZE, BLOCK = 12, 15, 512, 8          # work in blocks of 8x8 zoom-15 tiles (one zoom-12 tile)
W = 20037508.342789244
HERE = os.path.dirname(os.path.abspath(__file__))
os.environ.update(GDAL_DISABLE_READDIR_ON_OPEN='EMPTY_DIR', CPL_VSIL_CURL_ALLOWED_EXTENSIONS='.tif',
                  GDAL_HTTP_MAX_RETRY='5', GDAL_HTTP_RETRY_DELAY='2', GDAL_CACHEMAX='256', VSI_CACHE='TRUE')

def tile_xy(lon, lat, z):
    n = 2 ** z; r = math.radians(lat)
    return int((lon + 180) / 360 * n), int((1 - math.log(math.tan(r) + 1 / math.cos(r)) / math.pi) / 2 * n)
def lonlat(x, y, z):
    n = 2 ** z
    return x / n * 360 - 180, math.degrees(math.atan(math.sinh(math.pi * (1 - 2 * y / n))))

def catalogue(b):
    items, off = [], 0
    while True:
        q = urllib.parse.urlencode({'datasets': 'Digital Elevation Model (DEM) 1 meter', 'bbox': ','.join(map(str, b)),
                                    'max': 200, 'offset': off, 'outputFormat': 'JSON'})
        with urllib.request.urlopen('https://tnmaccess.nationalmap.gov/api/v1/products?' + q, timeout=120) as r:
            d = json.load(r)
        items += d['items']; off += 200
        if off >= d['total'] or not d['items']: break
    out = {}
    for i in items:
        bb = i['boundingBox']; u = i['downloadURL']
        if u.startswith('https://prd-tnm.s3.amazonaws.com/') and u.endswith('.tif'):
            out[u] = (i['publicationDate'], (bb['minX'], bb['minY'], bb['maxX'], bb['maxY']))
    return sorted(((d, u, bb) for u, (d, bb) in out.items()), reverse=True)

def exists(out, k, z, x, y):
    return any(os.path.exists(f'{out}/{k}/{z}/{x}/{y}.{e}') for e in ('webp', 'png', 'jpg'))

def block(args):
    bx, by, cat, out = args
    import rasterio
    from rasterio.enums import Resampling
    from rasterio.vrt import WarpedVRT
    from rasterio.transform import from_origin
    from rasterio.windows import Window
    from PIL import Image
    todo = [(z, x, y) for z in range(ZMIN, ZMAX + 1) for x in range(bx << (z - 12), (bx + 1) << (z - 12))
            for y in range(by << (z - 12), (by + 1) << (z - 12)) if not (exists(out, 'hs', z, x, y) and exists(out, 'slope', z, x, y))]
    if not todo: return 0, 0, 0
    w, n = lonlat(bx, by, 12); e, s = lonlat(bx + 1, by + 1, 12)
    files = [u for _, u, (a, b, c, d) in cat if a < e + .003 and c > w - .003 and b < n + .003 and d > s - .003]
    N, pad = BLOCK * SIZE, 2
    res = 2 * W / 2 ** ZMAX / SIZE
    tr = from_origin(-W + bx * 2 * W / 4096 - pad * res, W - by * 2 * W / 4096 + pad * res, res, res)
    M = N + 2 * pad
    dem = np.full((M, M), np.nan, 'f4')
    for u in files:
        if not np.isnan(dem).any(): break
        for t in range(4):
            try:
                with rasterio.open('/vsicurl/' + u) as src, WarpedVRT(src, crs='EPSG:3857', transform=tr, width=M, height=M,
                        resampling=Resampling.bilinear, nodata=-999999, dtype='float32') as v:
                    a = v.read(1)
                break
            except rasterio.errors.RasterioError:
                if t == 3: raise
                time.sleep(3 * (t + 1))
        ok = (a > -500) & (a < 9000) & np.isnan(dem)
        dem[ok] = a[ok]
    made = size = flat = 0
    for z in range(ZMAX, ZMIN - 1, -1):
        f = 2 ** (ZMAX - z); n_ = N // f
        if f == 1: d = dem
        else:                                       # average down, keeping a 1-pixel edge for the gradient
            core = dem[pad:-pad, pad:-pad].reshape(n_, f, n_, f).mean(axis=(1, 3))
            d = np.pad(core, pad, mode='reflect', reflect_type='odd')
        lat = np.radians([lonlat(0, (by + (i + .5) / n_), 12)[1] for i in range(n_)])
        cell = (res * f * np.cos(lat)).astype('f4')[:, None]     # Web Mercator stretches the ground: use true metres
        c = d[1:-1, 1:-1]; p = d[pad - 1:n_ + pad + 1, pad - 1:n_ + pad + 1]
        gx = ((p[:-2, 2:] + 2 * p[1:-1, 2:] + p[2:, 2:]) - (p[:-2, :-2] + 2 * p[1:-1, :-2] + p[2:, :-2])) / (8 * cell)
        gy = ((p[2:, :-2] + 2 * p[2:, 1:-1] + p[2:, 2:]) - (p[:-2, :-2] + 2 * p[:-2, 1:-1] + p[:-2, 2:])) / (8 * cell)
        bad = np.isnan(gx) | np.isnan(gy)
        sl = np.degrees(np.arctan(np.hypot(gx, gy)))
        band = np.digitize(np.nan_to_num(sl), [b[0] for b in SLOPE_BANDS[1:]]).astype('u1')
        nz = 1 / np.sqrt(1 + gx * gx + gy * gy); hs = 0
        for az, wt in ((315, .4), (270, .2), (360, .2), (225, .2)):
            r, alt = math.radians(az), math.radians(45)
            hs = hs + wt * np.clip((-gx * math.sin(r) + gy * math.cos(r)) * nz * math.cos(alt) + nz * math.sin(alt), 0, 1)
        shade = np.nan_to_num(np.clip(hs * 255 + 28, 0, 255)).astype('u1')
        rgb = np.array([b[1] for b in SLOPE_BANDS], 'u1')
        for zz, x, y in todo:
            if zz != z: continue
            i, j = (y - (by << (z - 12))) * SIZE, (x - (bx << (z - 12))) * SIZE
            sli = np.s_[i:i + SIZE, j:j + SIZE]
            if bad[sli].any(): continue
            if (band[sli] > 0).mean() < .01: flat += 1; continue
            for k, im, kw in (('hs', Image.fromarray(shade[sli]).convert('RGB'), dict(quality=62, method=5)),
                              ('slope', Image.fromarray(rgb[band[sli]]), dict(lossless=True, quality=80, method=5))):
                if exists(out, k, z, x, y): continue
                pth = f'{out}/{k}/{z}/{x}/{y}.webp'; os.makedirs(os.path.dirname(pth), exist_ok=True)
                im.save(pth + '.part', 'WEBP', **kw); os.replace(pth + '.part', pth)
                made += 1; size += os.path.getsize(pth)
    return made, size, flat

def write_index(out):
    """{z: {x: [y, ...]}} for tiles that have both kinds; a leading 1 in 'old' marks the first (png/jpg) batch."""
    idx = {'webp': {}, 'old': {}}
    for z in range(ZMIN, ZMAX + 1):
        base = f'{out}/slope/{z}'
        for x in sorted(os.listdir(base), key=int) if os.path.isdir(base) else []:
            for fn in os.listdir(f'{base}/{x}'):
                y, ext = fn.split('.', 1)
                key = {'webp': 'webp', 'png': 'old'}.get(ext)
                if key and os.path.exists(f'{out}/hs/{z}/{x}/{y}.' + ('webp' if key == 'webp' else 'jpg')):
                    idx[key].setdefault(str(z), {}).setdefault(x, []).append(int(y))
    for k in idx.values():
        for zz in k.values():
            for ys in zz.values(): ys.sort()
    json.dump(idx, open(f'{out}/index.json', 'w'), separators=(',', ':'))

if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('bbox', nargs=4, type=float); ap.add_argument('--out', default=os.path.join(HERE, '..', 'tiles', 'lidar'))
    ap.add_argument('--procs', type=int, default=5)
    a = ap.parse_args()
    cat = catalogue(a.bbox); print(len(cat), 'elevation files', flush=True)
    x0, y0 = tile_xy(a.bbox[0], a.bbox[3], 12); x1, y1 = tile_xy(a.bbox[2], a.bbox[1], 12)
    jobs = [(x, y, cat, a.out) for y in range(y0, y1 + 1) for x in range(x0, x1 + 1)]
    t0 = time.time(); tot = [0, 0, 0]; failed = 0
    with ProcessPoolExecutor(a.procs) as ex:
        fs = {ex.submit(block, j): j[:2] for j in jobs}
        for n, f in enumerate(as_completed(fs), 1):
            try: tot = [p + q for p, q in zip(tot, f.result())]
            except Exception as err: failed += 1; print('FAILED', fs[f], err, flush=True)
            print(f'{n}/{len(jobs)} blocks, {tot[0]} tiles, {tot[1] / 1e6:.0f} MB, {tot[2]} flat skipped, {time.time() - t0:.0f} s', flush=True)
    write_index(a.out)
    print('finished,', failed, 'failed')
