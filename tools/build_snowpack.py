#!/usr/bin/env python3
"""Simulate the season's snowpack across the Wasatch from public data, for the map's Slope risk layer.

Standard library only.   Usage:  python3 tools/build_snowpack.py [--validate]
Writes data/snowpack.json. --validate hides each SNOTEL station in turn and predicts it from the rest.

Sources: NRCS SNOTEL daily snow water, depth and temperature (measured); NOAA HRRR wind, cloud, humidity
and sun, past and next 24 h, through Open-Meteo (free for non-commercial use, CC BY 4.0).

For every grid point x elevation x aspect it keeps a stack of snow layers and, each day: adds new snow,
settles it, works out the temperature gradient through each layer, grows facets (depth hoar) where that
passes ~1 C per 10 cm, rounds them slowly where it doesn't, and grows or destroys surface hoar.

PROTOTYPE. The rates are reasoned estimates, not calibrated against snowpits or avalanches.
"""
import datetime as dt, json, math, os, sys, urllib.request
from concurrent.futures import ThreadPoolExecutor

W, S, E, N = -112.0, 40.2, -111.4, 41.45          # map area
NX, NY = 5, 11
ELEVS = [1800, 2200, 2600, 3000, 3400]            # metres
ASPECTS = ['N', 'NE', 'E', 'SE', 'S', 'SW', 'W', 'NW']
STATION_BOX = (-112.1, 40.1, -111.2, 41.5)
WX = [(40.40, -111.63), (40.60, -111.63), (40.90, -111.78), (41.35, -111.90)]   # ridge weather points
OUT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'data', 'snowpack.json')
AWDB = 'https://wcc.sc.egov.usda.gov/awdbRestApi/services/v1'
clamp = lambda x, a=0.0, b=1.0: min(b, max(a, x))


def get(url, tries=4):
    for k in range(tries):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers={'User-Agent': 'snowpack-model'}), timeout=60) as r:
                return json.load(r)
        except Exception:
            if k == tries - 1: raise
            import time; time.sleep(2 * (k + 1))


def season():
    t = dt.date.today()
    return dt.date(t.year if t.month >= 10 else t.year - 1, 10, 1), t


# ---------- measured: SNOTEL ----------
def stations(beg, end):
    meta = get(f'{AWDB}/stations?stationTriplets=*:UT:SNTL&activeOnly=true')
    w, s, e, n = STATION_BOX
    meta = [m for m in meta if w <= m['longitude'] <= e and s <= m['latitude'] <= n]
    data = get(f"{AWDB}/data?stationTriplets={','.join(m['stationTriplet'] for m in meta)}"
               f'&elements=SNWD,WTEQ,TAVG&duration=DAILY&beginDate={beg}&endDate={end}')
    by = {d['stationTriplet']: {x['stationElement']['elementCode']: {v['date'][:10]: v.get('value') for v in x['values']}
                                for x in d['data']} for d in data}
    days = [(beg + dt.timedelta(i)).isoformat() for i in range((end - beg).days + 1)]
    out = []
    for m in meta:
        d = by.get(m['stationTriplet'], {})
        if not all(k in d for k in ('SNWD', 'WTEQ', 'TAVG')): continue
        def series(k, lo, hi, step):
            res, last = [], None
            for day in days:
                v = d[k].get(day)
                if v is not None and lo <= v <= hi and (last is None or abs(v - last) <= step): last = v
                elif v is not None and last is None and lo <= v <= hi: last = v
                res.append(last)
            first = next((x for x in res if x is not None), None)
            return [first if x is None else x for x in res]
        swe, hs, t = series('WTEQ', 0, 100, 6), series('SNWD', 0, 250, 45), series('TAVG', -40, 90, 60)
        if None in (swe[0], hs[0], t[0]): continue
        swe = [x * 25.4 for x in swe]
        out.append(dict(id=m['stationId'], name=m['name'], lat=m['latitude'], lon=m['longitude'], z=m['elevation'] * .3048,
                        swe=swe, hs=[x * 2.54 for x in hs], t=[(x - 32) / 1.8 for x in t],
                        inc=[0] + [max(0, b - a) for a, b in zip(swe, swe[1:])],
                        loss=[0] + [max(0, a - b) for a, b in zip(swe, swe[1:])]))
    return days, out


# ---------- modelled weather: HRRR ----------
def weather(beg, end):
    v = 'cloud_cover,wind_speed_80m,wind_direction_80m,relative_humidity_2m,shortwave_radiation,wind_speed_10m,precipitation,temperature_2m'
    def point(ll):
        q = f'latitude={ll[0]}&longitude={ll[1]}&elevation=3000&hourly={v}&models=gfs_hrrr&timezone=America/Denver&wind_speed_unit=ms'
        h = get(f'https://historical-forecast-api.open-meteo.com/v1/forecast?{q}&start_date={beg}&end_date={end}')['hourly']
        f = get(f'https://api.open-meteo.com/v1/forecast?{q}&forecast_days=3')['hourly']
        days = {}
        for i, t in enumerate(h['time']):
            days.setdefault(t[:10], []).append({k: h[k][i] for k in h if k != 'time'})
        now = dt.datetime.now().strftime('%Y-%m-%dT%H:00')
        k = next((i for i, t in enumerate(f['time']) if t >= now), 0)
        nxt = [{a: f[a][i] for a in f if a != 'time'} for i in range(k, min(k + 24, len(f['time'])))]
        return dict(lat=ll[0], lon=ll[1], daily={d: summarize(x) for d, x in days.items()}, next=summarize(nxt))
    with ThreadPoolExecutor(4) as ex: return list(ex.map(point, WX))


def summarize(hrs):
    ok = lambda k, rows=hrs: [r[k] for r in rows if r.get(k) is not None]
    mean = lambda a, d: sum(a) / len(a) if a else d
    night = [r for r in hrs if (r.get('shortwave_radiation') or 0) < 1]
    # snow drift by wind direction: starts ~7 m/s at ridge height, little extra above ~22 m/s
    drift = [0.0] * 8
    for r in hrs:
        u, a = r.get('wind_speed_80m'), r.get('wind_direction_80m')
        if u is not None and a is not None and u > 7: drift[round(a / 45) % 8] += ((min(u, 22) - 7) / 15) ** 1.5 / 24
    t = ok('temperature_2m')
    return dict(cloud=mean(ok('cloud_cover'), 50) / 100, ncloud=mean(ok('cloud_cover', night), 50) / 100,
                nrh=mean(ok('relative_humidity_2m', night), 60), nwind=mean(ok('wind_speed_10m', night), 4),
                sw=mean(ok('shortwave_radiation'), 90), drift=drift, precip=sum(ok('precipitation')),
                tmax=max(t) if t else -5, tmean=mean(t, -5))


def sun_ratio(doy, lat=40.8, slope=35):
    """Clear-sky daily sun on a slope facing each way, relative to flat ground."""
    d = math.radians(23.45) * math.sin(2 * math.pi * (284 + doy) / 365); la, sl = math.radians(lat), math.radians(slope)
    flat, by = 0.0, [0.0] * 8
    for k in range(97):
        h = math.radians(-180 + k * 3.75)
        up = math.sin(la) * math.sin(d) + math.cos(la) * math.cos(d) * math.cos(h)
        if up <= .03: continue
        north = math.cos(la) * math.sin(d) - math.sin(la) * math.cos(d) * math.cos(h); east = -math.cos(d) * math.sin(h)
        flat += up
        for a in range(8):
            az = math.radians(a * 45)
            by[a] += max(0, up * math.cos(sl) + math.sin(sl) * (north * math.cos(az) + east * math.sin(az)))
    return [.75 * b / flat + .25 for b in by]        # a quarter of the light is diffuse


# ---------- projecting stations onto the terrain ----------
DZ, SMOOTH = 60, 9      # metres of height that count like 1 km of distance; smoothing (km^2)
def weights(sts, lat, lon, z):
    """Nearer in distance AND elevation counts more."""
    w = [1 / (((s['lat'] - lat) * 111) ** 2 + ((s['lon'] - lon) * 84) ** 2 + ((s['z'] - z) / DZ) ** 2 + SMOOTH) for s in sts]
    t = sum(w); return [x / t for x in w]


def precip_gradient(sts):
    """Fractional rise in season snowfall per 1000 m, from the stations themselves."""
    zs = [s['z'] for s in sts]; ps = [sum(s['inc']) for s in sts]; mz, mp = sum(zs) / len(zs), sum(ps) / len(ps)
    b = sum((z - mz) * (p - mp) for z, p in zip(zs, ps)) / (sum((z - mz) ** 2 for z in zs) or 1)
    return clamp(b * 1000 / (mp or 1), 0, 1.2), mz


def forcing(sts, grad, lat, lon, z, nday):
    k, mz = grad; w = weights(sts, lat, lon, z)
    f = lambda h: max(.25, 1 + k * (min(h, 3200) - mz) / 1000)
    inc = [sum(wi * s['inc'][d] * f(z) / f(s['z']) for wi, s in zip(w, sts)) for d in range(nday)]
    t = [sum(wi * (s['t'][d] - 5.5 * (z - s['z']) / 1000) for wi, s in zip(w, sts)) for d in range(nday)]
    # measured melt at the stations, so melting is observed rather than guessed
    loss = [sum(wi * s['loss'][d] for wi, s in zip(w, sts)) for d in range(nday)]
    return inc, t, loss


def wx_at(pts, lat, lon):
    w = [1 / ((p['lat'] - lat) ** 2 + (p['lon'] - lon) ** 2 + .003) for p in pts]; t = sum(w); w = [x / t for x in w]
    def mix(ds): return {k: ([sum(a * d[k][i] for a, d in zip(w, ds)) for i in range(8)] if k == 'drift'
                             else sum(a * d[k] for a, d in zip(w, ds))) for k in ds[0]}
    return mix


# ---------- one slope's snowpack ----------
def conductivity(rho):
    r = rho / 1000
    return .138 - 1.01 * r + 3.233 * r * r if r > .156 else .023 + .234 * r


def simulate(inc, temp, loss, wx, suns, aspect, z, each=None):
    """aspect None = flat. Layers run bottom to top: [swe mm, density, facets 0-1, surface hoar 0-1, day laid]."""
    L, sh, melts = [], 0.0, []
    windy = clamp((z - 1700) / 1500, .15, 1)
    for d, (p, ta, lo, w) in enumerate(zip(inc, temp, loss, wx)):
        sun = 1 if aspect is None else suns[d][aspect]
        clear = 1 - w['cloud']
        warm = .15 * w['sw'] * sun / 10                           # absorbed sunshine, as degrees
        ts = min(0, ta - 7 * clear + warm)                        # snow surface runs colder than the air under clear sky
        if p > .5:
            if L and sh > .1: L[-1][3] = max(L[-1][3], sh)        # today's surface is tomorrow's weak layer
            sh = 0
            L.append([p, clamp(100 + 6 * (ta + 6), 55, 170), 0.0, 0.0, d])
        elif L:
            grow = clamp((.45 - w['ncloud']) / .45) * clamp((w['nrh'] - 55) / 30) * clamp((4.5 - w['nwind'] * windy) / 3)
            sh = clamp(sh * clamp(1.4 - w['nwind'] * windy / 9) + .35 * grow)
            if ta + warm > 0: sh *= .3
            # near-surface facets: big day-night swings under clear skies, best where the sun doesn't melt the surface
            if ta + warm < -1: L[-1][2] = clamp(L[-1][2] + .06 * clear * clamp(1.3 - L[-1][1] / 300) * (1 - L[-1][2]))
        # melt, strongest on sunny slopes
        # measured flat-ground loss, scaled by how much more or less sun this slope gets
        flat = .15 * w['sw'] / 10
        m = lo if aspect is None else lo * clamp((max(0, ta + 3) + 2 * warm) / (max(0, ta + 3) + 2 * flat + .1), .25, 2.5)
        melts.append(m if L else 0); left = m
        while L and left > 0:
            if L[-1][0] <= left: left -= L.pop()[0]
            else:
                L[-1][0] -= left; left = 0
                if m > 2: L[-1][2] *= .5; L[-1][1] = min(420, L[-1][1] + 25)
        if not L:
            sh = 0
            if each: each(d, L, melts)
            continue
        # temperature gradient: ground ~0 C, surface ts, steepest through low-density snow
        ks = [conductivity(l[1]) for l in L]
        R = sum(l[0] / l[1] / k for l, k in zip(L, ks)); q = -ts / max(R, .3)
        tb, above = 0.0, sum(l[0] for l in L)
        for l, k in zip(L, ks):
            h = l[0] / l[1]; g = q / k; tm = tb - g * h / 2; tb -= g * h; above -= l[0]
            if g > 10 and l[1] < 380:                             # over ~1 C per 10 cm: facets grow
                rate = FACET * min(4, (g - 10) / 10) * (1 if -15 < tm < -1.5 else .5) * clamp(1.5 - l[1] / 350, .2, 1)
                l[2] += rate * (1 - l[2])
            else:                                                 # weak gradient: rounding, about half as fast
                l[2] *= 1 - ROUND * math.exp(.08 * max(tm, -20)) * (1 + above / 200)
            l[3] *= 1 - .03 * math.exp(.08 * max(tm, -20))
            l[1] += (400 - l[1]) * (SETTLE + above / 9000) * math.exp(.06 * max(tm, -20)) * (1 - .6 * l[2])
        L = merge(L)
        if each: each(d, L, melts)                                # lets tests score every day in one run
    return L, sh, melts


FACET, ROUND = .035, .015   # daily facet growth and rounding rates
SETTLE = .04       # settling rate, set so modelled depth matches SNOTEL depth on average
def merge(L):
    out = []
    for l in L:
        o = out[-1] if out else None
        if o and l[4] - o[4] <= 1 and o[3] < .1 and abs(o[2] - l[2]) < .15:
            t = o[0] + l[0]; o[1] = t / (o[0] / o[1] + l[0] / l[1]); o[2] = (o[2] * o[0] + l[2] * l[0]) / t; o[3] = l[3]; o[4] = l[4]; o[0] = t
        else: out.append(l)
    return out


def weak_layer(L):
    """Worst buried persistent layer: how weak, how deep (cm), 1 = facets/depth hoar, 2 = surface hoar."""
    best = (0, 0, 0); over = depth = 0.0
    for l in reversed(L):
        for v, kind in ((l[3], 2), (l[2], 1)):                    # surface hoar sits on top of its layer
            slab = clamp((over - 8) / 25)                         # needs a slab above it
            reach = clamp(1.25 - depth / 160, .3, 1)              # people rarely trigger layers deeper than ~1 m
            s = v * slab * reach
            if s > best[0]: best = (s, depth, kind)
        over += l[0]; depth += l[0] / l[1] * 100
    return best


# ---------- instability, following the scoring rules in RISK.md ----------
def interp(x, pts):
    if x <= pts[0][0]: return pts[0][1]
    for (a, b), (c, e) in zip(pts, pts[1:]):
        if x <= c: return b + (e - b) * (x - a) / (c - a)
    return pts[-1][1]


LOAD = [(0, 0), (10, .25), (25, .6), (45, .85), (80, 1)]           # mm of water -> stress
LEE = [.1, .2, .6, .95, 1]
OR = lambda *p: 1 - math.prod(1 - clamp(x) for x in p)


def instability(L, melts, inc, temp, wx, nxt, aspect, z):
    weak, depth, kind = weak_layer(L)
    nday = len(inc); hs = sum(l[0] / l[1] for l in L) * 100
    pers = clamp((weak - .1) / .25)                               # 0 = storm snow only, 1 = clearly persistent; gradual, no cliff
    # recent load, fading slowly on persistent layers and within a day or two otherwise
    def faded(vals, half): return sum(v * .5 ** ((nday - 1 - d) / half) for d, v in enumerate(vals) if d >= nday - 21)
    new = faded(inc, 1.2 + 3.8 * pers)
    soft = lambda d: clamp(sum(inc[max(0, d - 2):d + 1]) / 12, .1, 1)  # loose snow available to drift
    expo = clamp((z - 1900) / 1100, .1, 1)
    lee = lambda dr: sum(x * LEE[min(abs(a - aspect), 8 - abs(a - aspect))] for a, x in enumerate(dr))
    wind = faded([lee(w['drift']) * soft(d) for d, w in enumerate(wx)], 1.2 + 2.8 * pers) * expo * 45
    have = clamp(hs / 40)                                         # thin cover: rocks and brush still anchor it
    w = max(.45, weak ** .7)
    loading = .85 * interp(new + wind, LOAD) * w
    latent = .35 * clamp(weak * 1.3)
    rise = temp[-1] - sum(temp[-4:-1]) / 3
    warm = .4 * clamp((rise - 5) / 8) * (.5 + .5 * pers)
    m2 = sum(melts[-2:]); wet = .8 * clamp((m2 - 4) / 25)
    now = OR(max(loading, latent), warm, wet) * have
    snow = nxt['precip'] if temp[-1] < 2 else 0                   # the next 24 hours
    more = .85 * interp(new + wind + snow + lee(nxt['drift']) * expo * 45 * clamp(soft(nday - 1) + snow / 12), LOAD) * w
    later = OR(max(more, latent), warm, wet) * have
    return dict(i=max(now, later), now=now, p=weak, d=depth, k=kind, hs=hs, n=sum(inc[-3:]), w=wind, m=m2,
                parts=dict(new=new, wind=wind, have=have, w=w, loading=loading, more=more, latent=latent, warm=warm, wet=wet, rise=rise,
                           next_snow=snow, later=later))


def validate(days, sts, pts):
    rows = []
    suns = None
    for s in sts:
        rest = [x for x in sts if x is not s]
        inc, t, loss = forcing(rest, precip_gradient(rest), s['lat'], s['lon'], s['z'], len(days))
        mix = wx_at(pts, s['lat'], s['lon']); wx = [mix([p['daily'][d] for p in pts]) for d in days]
        L, _, _ = simulate(inc, t, loss, wx, suns, None, s['z'])
        near = min(rest, key=lambda x: (x['lat'] - s['lat']) ** 2 + (x['lon'] - s['lon']) ** 2)
        rows.append((s['name'], s['z'], s['swe'][-1], sum(l[0] for l in L), near['swe'][-1],
                     s['hs'][-1], sum(l[0] / l[1] for l in L) * 100, near['hs'][-1],
                     sum(s['inc'][-14:]), sum(inc[-14:]), sum(near['inc'][-14:])))
    mae = lambda a, b: sum(abs(r[a] - r[b]) for r in rows) / len(rows)
    return rows, dict(n=len(rows), swe_mm=round(mae(2, 3), 1), swe_nearest=round(mae(2, 4), 1), swe_mean=round(sum(r[2] for r in rows) / len(rows), 1),
                      depth_cm=round(mae(5, 6), 1), depth_nearest=round(mae(5, 7), 1), depth_mean=round(sum(r[5] for r in rows) / len(rows), 1),
                      new14_mm=round(mae(8, 9), 1), new14_nearest=round(mae(8, 10), 1), new14_mean=round(sum(r[8] for r in rows) / len(rows), 1))


def main():
    beg, end = season()
    with ThreadPoolExecutor(2) as ex:
        a, b = ex.submit(stations, beg, end), ex.submit(weather, beg, end); (days, sts), pts = a.result(), b.result()
    n = min(len(days), *(sum(d in p['daily'] for d in days) for p in pts)); days = days[:n]
    for s in sts:
        for k in ('swe', 'hs', 't', 'inc', 'loss'): s[k] = s[k][:n]
    if len(sts) < 8: sys.exit(f'Only {len(sts)} usable SNOTEL stations; not writing a map from that.')
    rows, val = validate(days, sts, pts)
    if '--validate' in sys.argv:
        print(f"{'station':22}{'m':>6} | SWE mm  real  ours  nearest | depth cm real  ours  nearest")
        for r in rows: print(f'{r[0]:22}{r[1]:6.0f} | {r[2]:12.0f}{r[3]:6.0f}{r[4]:9.0f} | {r[5]:13.0f}{r[6]:6.0f}{r[7]:9.0f}')
        print(json.dumps(val, indent=1))
    grad = precip_gradient(sts); suns = [sun_ratio(dt.date.fromisoformat(d).timetuple().tm_yday) for d in days]
    keys = ('i', 'now', 'p', 'd', 'k', 'hs', 'n', 'w', 'm'); cells = {k: [] for k in keys}
    for y in range(NY):
        for x in range(NX):
            lat, lon = S + (N - S) * y / (NY - 1), W + (E - W) * x / (NX - 1)
            mix = wx_at(pts, lat, lon); wx = [mix([p['daily'][d] for p in pts]) for d in days]; nxt = mix([p['next'] for p in pts])
            for z in ELEVS:
                inc, t, loss = forcing(sts, grad, lat, lon, z, n)
                for a in range(8):
                    L, _, melts = simulate(inc, t, loss, wx, suns, a, z)
                    r = instability(L, melts, inc, t, wx, nxt, a, z)
                    for k in keys: cells[k].append(round(r[k] * 100) if k in ('i', 'now', 'p') else round(r[k]))
    out = dict(built=dt.datetime.now(dt.timezone.utc).isoformat(timespec='minutes'), through=days[-1], bounds=[W, S, E, N], nx=NX, ny=NY,
               elevs=ELEVS, stations=len(sts), validation=val, note='Prototype model output. Not an avalanche forecast.', **cells)
    tmp = OUT + '.tmp'
    with open(tmp, 'w') as f: json.dump(out, f, separators=(',', ':'))
    os.replace(tmp, OUT)
    print(f'Wrote {OUT}: {len(cells["i"])} cells through {days[-1]}, {os.path.getsize(OUT) // 1024} KB')
    print('\nModel by aspect, central Wasatch (instability | weak-layer strength 0-100, depth cm)')
    y, x = 4, 3
    print(' ' * 8 + ''.join(f'{a:>14}' for a in ASPECTS))
    for zi in reversed(range(len(ELEVS))):
        o = ((y * NX + x) * len(ELEVS) + zi) * 8
        print(f'{ELEVS[zi]:5} m ' + ''.join(f"{cells['i'][o + a]:6}|{cells['p'][o + a]:3},{cells['d'][o + a]:3}" for a in range(8)))


if __name__ == '__main__': main()
