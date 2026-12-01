# Wasatch Slope Map

A personal backcountry ski map, packaged as a single page (`index.html`) with no build step.

- **3D terrain:** MapLibre GL, with AWS Terrain Tiles for elevation.
- **Base maps:** OpenTopoMap, USGS topo and satellite.
- **Slope shading:** white under 20°, green 20–26°, dark green 27–29°, then orange/red/magenta/purple from 30° up.
- **Aspect shading.**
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

The page has to be served over HTTP (it fetches the GeoJSON file), so opening it as a file won't work:

```bash
python3 -m http.server 8765
```

Then open http://localhost:8765.

## Data and credits

- OpenStreetMap data © OpenStreetMap contributors, ODbL.
- Elevation: AWS Terrain Tiles (SRTM, USGS and others).
- Map tiles: OpenTopoMap (CC-BY-SA), USGS National Map, Esri World Imagery.
- Avalanche zones: avalanche.org / Utah Avalanche Center.

**Safety:** this is a planning aid, not a forecast. Read the full UAC forecast at utahavalanchecenter.org every day. Slope angles come from roughly 10–30 m elevation data, so they miss small steep rollovers.
