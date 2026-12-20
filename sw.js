/* Service worker: makes the map fast to reopen and usable on weak signal.
   - The page and our data files: network first (so a push shows up right away), but if the
     network is slow (over 3 s) or gone, the last saved copy is used instead.
   - Libraries and fonts (fixed versions): saved once, then served from the phone.
   - Map tiles: served from the phone if seen before, otherwise downloaded and saved.
     The tile store is trimmed so it never grows past TILE_MAX entries.
   Bump VERSION when this file's rules change. */
const VERSION = 'v1';
const APP = 'app-' + VERSION, LIBS = 'libs-' + VERSION, TILES = 'tiles-' + VERSION;
const TILE_MAX = 6000;

const TILE_HOSTS = [
  'tile.opentopomap.org', 'basemap.nationalmap.gov', 'server.arcgisonline.com', 'tiles.openfreemap.org',
  's3.amazonaws.com', 'elevation.nationalmap.gov',
];
const LIB_HOSTS = ['cdnjs.cloudflare.com', 'cdn.jsdelivr.net', 'protomaps.github.io'];

self.addEventListener('install', e => {
  e.waitUntil(caches.open(APP).then(c => c.addAll(['./', './index.html', './manifest.webmanifest'])).catch(() => {}));
  self.skipWaiting();
});

self.addEventListener('activate', e => {
  e.waitUntil((async () => {
    const keep = [APP, LIBS, TILES];
    for (const k of await caches.keys()) if (!keep.includes(k)) await caches.delete(k);
    await self.clients.claim();
  })());
});

const isTile = url =>
  TILE_HOSTS.some(h => url.hostname === h || url.hostname.endsWith('.' + h)) ||
  (url.origin === self.location.origin && url.pathname.includes('/tiles/'));

self.addEventListener('fetch', e => {
  const req = e.request;
  if (req.method !== 'GET') return;
  const url = new URL(req.url);
  // tile JSON for the vector map changes when OpenFreeMap publishes new data: keep it fresh
  if (url.hostname === 'tiles.openfreemap.org' && !url.pathname.endsWith('.pbf')) return e.respondWith(networkFirst(req, LIBS));
  if (isTile(url)) return e.respondWith(cacheFirst(req, TILES, true));
  if (LIB_HOSTS.includes(url.hostname)) return e.respondWith(cacheFirst(req, LIBS, false));
  if (url.origin === self.location.origin) return e.respondWith(networkFirst(req, APP));
  // everything else (avalanche forecast, OpenStreetMap search, WBS) goes straight to the network
});

async function cacheFirst(req, name, trim) {
  const cache = await caches.open(name);
  const hit = await cache.match(req);
  if (hit) return hit;
  const res = await fetch(req);
  if (res.ok || res.type === 'opaque') {
    cache.put(req, res.clone()).then(() => trim && maybeTrim(cache));
  }
  return res;
}

async function networkFirst(req, name) {
  const cache = await caches.open(name);
  const net = fetch(req).then(res => {
    if (res.ok) cache.put(req, res.clone());
    return res;
  });
  const slow = new Promise(r => setTimeout(r, 3000));
  try {
    const first = await Promise.race([net, slow.then(() => null)]);
    if (first) return first;
    const hit = await cache.match(req, { ignoreSearch: true });
    return hit || await net;
  } catch (err) {
    const hit = await cache.match(req, { ignoreSearch: true });
    if (hit) return hit;
    throw err;
  }
}

let puts = 0;
async function maybeTrim(cache) {
  if (++puts % 200) return;   // checking the size is slow, so only now and then
  const keys = await cache.keys();
  // oldest entries come first, so delete from the front
  for (let i = 0; i < keys.length - TILE_MAX; i++) await cache.delete(keys[i]);
}
