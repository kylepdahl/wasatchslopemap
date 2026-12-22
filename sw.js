/* Service worker: makes the map fast to reopen and usable on weak signal.
   - The page and our data files: network first (so a push shows up right away), but if the
     network is slow (over 3 s) or gone, the last saved copy is used instead.
   - Libraries and fonts (fixed versions): saved once, then served from the phone.
   - Map tiles: straight from the network (the browser's own cache handles repeats). Only when the
     network fails do we look in the areas saved with Save offline. Routing every tile through
     our cache made panning and zooming slow, so we no longer do that.
   Bump VERSION when this file's rules change. */
const VERSION = 'v3';
const APP = 'app-' + VERSION, LIBS = 'libs-' + VERSION;
// areas saved with the Save offline button (index.html writes here); kept across versions
const TILES = 'tiles-offline';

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
    const keep = [APP, LIBS, TILES];   // drops app-v1, libs-v1 and the old auto tile cache tiles-v1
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
  if (isTile(url)) {
    if (navigator.onLine) return;            // online: the browser fetches it directly, fastest
    return e.respondWith(offlineTile(req));
  }
  if (LIB_HOSTS.includes(url.hostname)) return e.respondWith(cacheFirst(req, LIBS));
  if (url.origin === self.location.origin) return e.respondWith(networkFirst(req, APP));
  if (url.hostname === 'raw.githubusercontent.com') return e.respondWith(networkFirst(req, APP));   // daily snow depth
  // everything else (avalanche forecast, OpenStreetMap search, WBS) goes straight to the network
});

async function offlineTile(req) {
  const hit = await (await caches.open(TILES)).match(req, { ignoreVary: true });
  return hit || fetch(req);
}

async function cacheFirst(req, name) {
  const cache = await caches.open(name);
  const hit = await cache.match(req);
  if (hit) return hit;
  const res = await fetch(req);
  if (res.ok) cache.put(req, res.clone());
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
