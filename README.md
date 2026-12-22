# Wasatch Slope Map

A personal backcountry ski map, packaged as a single page (`index.html`) with no build step.

- **3D terrain:** MapLibre GL, with AWS Terrain Tiles for elevation.
- **Base maps:**
  - **Alpine** (default): our own style. Vector roads, trails, water, forest and labels come from [OpenFreeMap](https://openfreemap.org) (OpenStreetMap data, no API key). They're drawn over our own hillshade and contour lines, which [maplibre-contour](https://github.com/onthegomap/maplibre-contour) computes in the browser from the elevation tiles, in ft or m to match your units.
  - Also OpenTopoMap, USGS topo and satellite. OpenTopoMap is faded when zoomed out, because its colouring tints all of Utah's high ground red-brown.
- **Slope shading:** white under 20°, green 20–26°, dark green 27–29°, then orange/red/magenta/purple from 30° up.
- **Aspect shading.**
- **Lidar 1 m:** a sharp hillshade of USGS 3DEP lidar elevation (about 1 m, public domain), for seeing couloirs, cliff bands and gullies at zoom 12 and up. Tiles for the Wasatch are our own copy and load fast; elsewhere USGS renders them on demand, which can take several seconds. With Slope shading on, ticking it also switches the slope colours to 1 m lidar slope angles at zoom 12 and up . The 3D shape still uses the 10–30 m elevation tiles.
- **Utah Avalanche Center danger by slope:**
  - Zone polygons and overall danger load live from api.avalanche.org.
  - You enter each day's danger rose (the 24-cell "pyramid") in the Forecast panel.
  - Slopes of 30° and steeper are coloured by the rose for their aspect and elevation.
- **Routes:** draw a route to get distance, gain, max slope and an elevation profile. Routes import and export as GPX and save in your browser.
- **Search:** ski zones, passes and tours around the western US and Canada, plus OpenStreetMap place search.
- **Timpanogos approaches:** trails and trailheads from OpenStreetMap, stored in `data/approaches.geojson`.
- **Wasatch ski-tour segments:** 15 OpenStreetMap ski-tour lines (`piste:type=skitour`) in `data/skitours.geojson`, drawn as dashed teal lines.
- **Peaks:** 399 named Wasatch peaks with elevations (`data/peaks.geojson`), labelled in ft or m.
- **Ski areas:** 18 Utah resort boundaries (`data/skiareas.geojson`).
- **Lifts:** 214 Utah lift lines (`data/lifts.geojson`), named and typed.
  - Both come from OpenStreetMap and can be searched by name.
- **Tours '76 (optional layer, off by default):** 162 approach and run lines for 66 tours from the 1976 guidebook *Wasatch Tours* (Kelner & Hanscom), in `data/wasatch_tours_1976.geojson`.
  - Colours: red = approach, blue = run, purple = tour or out-and-back, dotted gray = reference only (Stairs Gulch, which the book advises against).
  - Click a line for the book's notes, distance and gain. Tour names are searchable, and choosing one turns the layer on.
  - The lines were reconstructed from the book's text and placed on terrain data. They're approximate (typically within 100–300 m), not GPS tracks, and 1976 access, roads and lifts have changed.
- **Live OSM trailheads and ski-tour routes:** loaded from the Overpass API.
- **"WBS map" button:** shows the [Wasatch Backcountry Skiing](https://wbskiing.com) map live in a side panel. That map is © Steve Achelis, and none of its data is copied into this repo.

## Run it

The page has to be served over HTTP (it fetches the GeoJSON files), so opening it as a file won't work. From this folder:

```bash
python3 serve.py
```

Then open http://localhost:8765. `serve.py` tells the browser not to cache, so a normal refresh always shows your latest edits.

## Navigating

- **Map tools** (top right): Layers, My location, Crosshair, Draw route, Save offline.
- **My location:** tap once to show and follow you, again to turn the map with your heading (compass), again to stop. Dragging the map stops following but keeps the blue dot.
- **Crosshair:** shows coordinates, elevation, slope, aspect and today's danger at the centre of the screen. Tap the readout to copy the coordinates.
- **Long-press** the map (right-click on a computer): save a pin, start or extend a route, get the National Weather Service forecast there, or copy coordinates. Pins are listed in the panel and can be shared.
- **Routes:** distance, gain, loss, high point, steepest terrain, distance on 30°+ slopes, and a skin-time estimate (Munter: 4 units an hour, where a unit is 1 km or 100 m of climbing). Sections on 30°+ slopes are coloured on the map by today's danger rating there, or magenta outside forecast zones. **Snap to trails** routes each new leg along mapped trails with [BRouter](https://brouter.de). **Share** makes a link that opens the route. **Follow route** shows distance and climb left, the next danger section, and warns when you're off the line.
- **Save offline:** downloads the area on screen (Alpine map, elevation data for the shading, USGS topo if selected, our lidar tiles) so it works without signal.
- **Layers:** Hybrid (satellite with trails, contours and labels), Public land (BLM surface management), SNOTEL (NRCS snow depth, water and recent change at Utah stations).

- **Snow depth (terrain shading):** modelled depth by place, elevation and aspect, from our simulated snowpack (`tools/build_snowpack.py`). The `Daily snow depth` GitHub job on kylepdahl/wasatchslopemap rebuilds it each morning and saves it to the `snow-data` branch. To run it now: `gh workflow run snow-depth.yml -R kylepdahl/wasatchslopemap`. The layer hides itself once the estimate is 7 days old.

## Speed

- **Slope, aspect and danger tiles** are made on background threads (Web Workers), so panning stays smooth while they're made.
- **Service worker (`sw.js`):** keeps the app and every map tile you've viewed on your device (up to about 6,000 tiles). Reopening is fast, and places you've looked at still show with poor or no signal. The page and data files always check for a newer version first, but fall back to the saved copy after 3 s.
- **Our own lidar tiles:** `tiles/lidar/` holds lidar relief and slope tiles from Provo Peak to Ben Lomond, built from USGS's raw 1 m elevation files with `tools/build_lidar_from_dem.py` (except a strip across Little Cottonwood around 40.55° N where USGS has no 1 m file; those tiles came from its image service with `tools/build_lidar_tiles.py`). Flat ground is left out. Outside them, slope shows the 10 m colours at once and swaps in the sharp ones when USGS answers.
- **Phones** start in flat 2D (tilted 3D loads far more tiles) and draw at most 2 pixels per point.

## On your phone

The layout adapts to phones:
- the map fills the screen and the controls tuck into a bottom bar (tap the title to open it)
- the panel closes itself when you pick a search result or start drawing a route

To use it like an app, open the hosted link and choose **Add to Home Screen** (Safari share menu, or Chrome's ⋮ menu). GPS ("show my location") only works on the hosted https link, not on localhost from another device.

## Hosting on GitHub Pages

The site is plain static files with relative paths, so GitHub Pages can serve it as is:
1. Turn it on: **Settings → Pages → Build and deployment → Deploy from a branch → `main` / root**. Only a repo admin can do this.
2. It appears at `https://<owner>.github.io/wasatchslopemap/` and updates on every push to `main`.

Two things to know:
- GitHub Pages on a private repo needs a paid plan (Pro, Team or Enterprise), unless the repo is made public.
- A Pages site is public to anyone with the link, even when the repo is private (except on Enterprise Cloud with private Pages).

## Data and credits

- OpenStreetMap data © OpenStreetMap contributors, ODbL.
- Elevation: AWS Terrain Tiles (SRTM, USGS and others); lidar hillshade from USGS 3DEP.
- Map tiles: OpenFreeMap / OpenMapTiles (OpenStreetMap data), OpenTopoMap (CC-BY-SA), USGS National Map, Esri World Imagery.
- Avalanche zones: avalanche.org / Utah Avalanche Center.

**Safety:** this is a planning aid, not a forecast. Read the full UAC forecast at utahavalanchecenter.org every day. Slope angles come from roughly 10–30 m elevation data, so they miss small steep rollovers.
