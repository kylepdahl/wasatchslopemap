#!/usr/bin/env python3
"""Copy just the snow depths out of the simulated snowpack, for the map's Snow depth layer.

Usage:  python3 tools/build_snowdepth.py [path/to/snowpack.json]
Reads data/snowpack.json (made by the avalanche-risk project's build_snowpack.py), writes data/snowdepth.json.
"""
import json, os, sys

DATA = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'data')
src = sys.argv[1] if len(sys.argv) > 1 else os.path.join(DATA, 'snowpack.json')
s = json.load(open(src))
assert len(s['hs']) == s['nx'] * s['ny'] * len(s['elevs']) * 8, 'unexpected grid size'
out = {k: s[k] for k in ('built', 'through', 'bounds', 'nx', 'ny', 'elevs', 'stations')}
out['error_cm'], out['mean_cm'] = s['validation']['depth_cm'], s['validation']['depth_mean']
out['note'] = 'Modelled snow depth in cm by place, elevation and aspect. An estimate, not a measurement.'
out['hs'] = s['hs']
dst = os.path.join(DATA, 'snowdepth.json')
with open(dst + '.tmp', 'w') as f: json.dump(out, f, separators=(',', ':'))
os.replace(dst + '.tmp', dst)
print(f"Wrote {dst}: {len(out['hs'])} cells, snowpack through {out['through']}")
