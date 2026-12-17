# CampusMap — KLE Tech 3D Smart Campus Navigator

Interactive 3D campus map, in-campus A\* pedestrian router, Google Maps-style indoor walk-in Street View, and tool-grounded **Agentic Live Campus Navigator** for **KLE Technological University (BVB Campus, Hubballi)**.

---

## Features Implemented

### 1. Interactive 3D Campus Map & Themes
- **3D Building Extrusion:** Renders `18` mapped campus building footprints from `campus_data.json` using **Leaflet `1.9.4`** + **OSMBuildings `0.2.2b`** with department color-coding (`buildingThemeMap`), floating pill badges, and `45°` 3D rotation.
- **Multi-Theme Base Layers:** Switch seamlessly between **Dark Tech**, **Clean Light**, and **Satellite 3D** (Esri ArcGIS tiles).
- **Capacity & Triage Overlay (`/api/map/graph`):** Toggles node capacity (`active_nodes / max_capacity`) and `triage_priority` badges, explicitly labelled as static/sample dataset values (`data_source: "static_sample"`).

### 2. In-Campus A\* Pedestrian & Dual-Mode Routing
- **Pedestrian Graph (`CampusRoutingEngine`):** Clusters `49` road/footpath `LineString`s (`16 m` vertex clustering, `32 m` intersection linking) and connects `18` polygon centroids computed via the Shoelace formula (`compute_polygon_centroid`).
- **Accurate A\* Pathfinding (`/api/route`):** Separates `f_score` and `g_cost` with Haversine distance (`1.3 m/s` walking estimate) and performs unambiguous building resolution (ID → exact name/alias → unambiguous partial match).
- **Public Road Mode:** Optional **OSRM** (`leaflet-routing-machine`) fallback for public road driving/directions.
- **Nearest Building Discovery (`/api/map/nearest`):** Validates coordinates and snaps to the closest mapped building centroid from GPS or map center.

### 3. Live GPS, Compass & Test Walk HUD
- **Real-Time Tracking:** Uses HTML5 `navigator.geolocation.watchPosition` and `DeviceOrientationEvent` compass heading (`gps-heading-beam`), guarded by `campusBounds` so off-campus GPS fixes never drag the map away from campus.
- **Turn-by-Turn Navigation HUD:** Computes bearing angles between consecutive route waypoints (`Left`, `Right`, `Straight`, `Arrived`) and updates remaining distance and estimated minutes.
- **Test Walk Simulator:** Interpolates ~`8 m` steps along any active route for desk demonstrations without physical GPS movement.

### 4. Google Maps-Style Walk-In Street View & Photo Upload Builder
- **Multi-Stop Indoor Walkthroughs:** Covers `24` campus buildings (`117` rooms, `58` scenes, `34` hotspots) with **Walk Forward (`W`/`ArrowUp`)**, **Step Back (`S`/`ArrowDown`)**, scene breadcrumb strip, elevator-style floor dock, and live yaw radar cone.
- **Adaptive Projection (`360° Sphere` vs. `Walk Photo`):** Auto-detects `2:1` equirectangular panoramas (Pannellum WebGL) vs. standard/ultra-wide smartphone photos (horizontal click-and-drag pan viewer with floating directional chevron hotspots).
- **Dynamic Photo Upload (`POST /api/buildings/<id>/upload`):** Validates file extension, `15 MB` limit (`HTTP 413`), and image magic bytes (`JPEG`, `PNG`, `GIF`, `WEBP`); supports adding **Building Exterior**, **Main Entrance**, or **New Walk-In Stops** with explicit `confirm_link` gating for bidirectional hotspot creation.

### 5. Agentic Live Campus Navigator (`agent_navigator.py`)
- **Tool-Grounded Assistant (`POST /api/agent/chat`):** Supports **Google Gemini** (`GEMINI_API_KEY`), **OpenAI / local Ollama**, and a zero-dependency **Offline Grounded Agent** fallback (`local_grounded_agent`).
- **5 Bounded Tools:** `search_campus_places` (with campus synonym expansion), `find_nearest_building`, `get_building_indoor_guide`, `plan_campus_route` (single or multi-stop tours), and `trigger_street_view`.
- **Safe UI Action Dispatch:** Backend and frontend enforce an `ALLOWED_UI_ACTIONS` allow-list (`draw_route`, `open_building`, `pan_to`, `launch_streetview`, `start_live_nav`, `start_test_walk`) and HTML escaping (`escapeHtml`), plus live arrival narration during walks.

---

## Project Structure

```text
map_project/
├── app.py                     # Flask backend, geospatial math, A* routing, upload & agent APIs
├── agent_navigator.py         # Tool-grounded CampusMap AI Navigator (Gemini / OpenAI / Ollama / Offline)
├── index.html                 # Responsive SPA frontend (Leaflet, OSMBuildings, Pannellum, HUD, AI Drawer)
├── campus_data.json           # GeoJSON campus map (67 features: 18 building polygons, 49 road/path lines)
├── campus_buildings.json      # Directory & Street View graph (24 buildings, 117 rooms, 58 scenes, 34 hotspots)
├── static/streetview/         # Building exterior, entrance, corridor, and lab imagery
├── docs/                      # SRS specifications and complete SRS report (CampusMap_Complete_SRS.docx)
├── .env.example               # Safe environment variable template (no secrets)
└── .gitignore                 # Excludes .env, __pycache__, *.pyc, and Zone.Identifier files
```

---

## Setup & Running Locally

### 1. Install Dependencies
Requires **Python 3.12+** (with `flask`, `flask-cors`, `werkzeug`):
```bash
pip install flask flask-cors werkzeug
```

### 2. Configure Environment Variables (Safe `.env` Handling)
Never commit `.env` or real API keys to Git (`.env` is excluded in `.gitignore`).
```bash
cp .env.example .env
```
Edit `.env` to enable an optional cloud or local LLM (leave blank to run fully offline with `local_grounded_agent`):
```env
GEMINI_API_KEY=your_gemini_api_key_here
# Optional overrides:
# GEMINI_MODEL=gemini-2.5-flash
# OLLAMA_BASE_URL=http://localhost:11434/v1
# LLM_MODEL=llama3.1
```

### 3. Start the Server
```bash
python3 app.py
```
Open `http://127.0.0.1:5000` in your browser.

### 4. Mobile Phone Access (Port Forwarding)
- `app.py` binds to `0.0.0.0:5000` and `index.html` uses `window.location.origin` dynamically with responsive `@media (max-width: 768px)` layout rules.
- For **Live GPS & Compass** on mobile, use an **HTTPS** tunnel (VS Code Port Forwarding HTTPS, `ngrok http 5000`, `cloudflared tunnel --url http://localhost:5000`) or Android USB `adb reverse tcp:5000 tcp:5000`.

---

## API Overview

| Method & Endpoint | Description |
| :--- | :--- |
| `GET /` | Serves `index.html` |
| `GET /static/<path:filename>` | Serves Street View media with `level1`↔`level_1` normalization & `no-cache` headers |
| `GET /api/map` | Returns GeoJSON enriched with Shoelace polygon centroids |
| `GET /api/map/graph` | Returns node capacity/triage topology (`data_source: "static_sample"`) |
| `GET /api/map/nearest?lat=&lng=` | Validates coordinates and returns nearest mapped building & distance in meters |
| `GET /api/buildings` | Returns all `24` campus building records |
| `GET /api/buildings/<identifier>` | Retrieves single building by ID, name, or alias |
| `POST /api/buildings/<id>/upload` | Uploads validated image (`<= 15 MB`, magic-byte check) & optional confirmed scene links |
| `GET, POST /api/route` | Calculates in-campus A\* pedestrian route (`start`, `dest`) |
| `GET /api/agent/status` | Reports active AI provider mode and starter prompts |
| `POST /api/agent/chat` | Processes natural-language queries and returns grounded reply + allow-listed UI actions |
