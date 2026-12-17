# CampusMap — KLE Tech Smart Campus Navigator
## Software Requirements Specification (Part 1: Sections 1–5 Draft for Review)

> **Project Title:** CampusMap — Interactive 3D Campus Navigation, Google-Style Indoor Walk-In Street View & Agentic Live Navigator  
> **Target Campus:** KLE Technological University (BVB Campus, Hubballi)  
> **Review Target Date:** December 18, 2026  
> **Prepared Against:** `Complete_SRS_Specification_Guide-v3.docx` (Part I Structure, Sections 1–5)

---

## 1. Introduction

### 1.1 Purpose
This document defines the Software Requirements Specification (SRS) for **CampusMap**, a full-stack web-based 3D campus mapping, pedestrian navigation, indoor walk-in Street View, and Agentic AI guidance system for KLE Technological University. Part 1 covers the product introduction, overall system description, external interfaces, detailed Functional Requirements (`FR-01` to `FR-18`), Use Cases (`UC-01` to `UC-05`), and Non-Functional Requirements (`NFR-01` to `NFR-12`, `BR-01` to `BR-05`) for review prior to generating the complete final SRS report (Sections 1–11).

### 1.2 Document Conventions
- **Requirement Identifiers:**
  - `FR-XX`: Functional Requirement (e.g., `FR-01`)
  - `NFR-XX`: Non-Functional Requirement (e.g., `NFR-01`)
  - `BR-XX`: Business / Operational Rule (e.g., `BR-01`)
  - `UC-XX`: Detailed Use Case flow (e.g., `UC-01`)
- **Priority Markers:**
  - **High (Must-Have):** Core mapping, A\* campus routing, indoor Street View, and grounded AI navigation.
  - **Medium (Should-Have):** Live GPS/compass HUD, capacity/triage overlay, and media upload walkthrough linking.
  - **Low (Nice-to-Have):** Alternative public road OSRM mode and 3D rotation perspective controls.
- **Formatting:** Code paths, JSON keys, and API endpoints are written in monospace (e.g., `/api/route`).

### 1.3 Intended Audience and Reading Suggestions
- **Course Faculty & Reviewers:** Review Sections 1.4, 2.2, 4 (`FR-01`–`FR-18`), and 5 (`NFR-01`–`NFR-12`) to verify requirement completeness, clarity, and alignment with the implemented application.
- **Project Development Team:** Use Sections 3, 4, and 5 as the baseline contract when completing Sections 6–11 (Modules, Implementation, Testing, RTM).
- **Campus Stakeholders (Students, New Admissions, Visitors, Administrators):** Read Sections 1.4, 2.2, 2.3, and 4.3 to understand supported campus navigation workflows.

### 1.4 Product Scope
**CampusMap** solves the navigation gap inside a multi-building university campus where standard commercial maps lack pedestrian footpaths, department/lab metadata, indoor floor-by-floor visibility, and contextual guidance.

- **Core Objectives:**
  1. Render an interactive 3D campus map with department-coded building extrusions, multi-theme base layers, and building capacity/triage overlays.
  2. Compute exact in-campus pedestrian routes using Haversine distances, Shoelace polygon centroids, and an A\* pathfinding engine over mapped campus walkways.
  3. Deliver real-time GPS tracking with a directional compass cone, turn-by-turn navigation HUD, and a desk-friendly simulated **Test Walk** mode.
  4. Provide a Google Maps-style indoor **Walk-In Street View** supporting `2:1` 360° equirectangular panoramas, wide phone panoramic sweeps, perspective walk hotspots, elevator floor switching, and live photo uploads that extend walkthrough chains.
  5. Integrate an **Agentic Live Campus Navigator** capable of answering natural-language queries, planning multi-stop tours (e.g., *CSE building + food court*), executing map/Street View actions, and narrating live waypoint arrivals.
- **System Boundaries:** The current release is scoped to the KLE Tech (BVB) campus geographic bounding box (`15.3550–15.3830° N`, `75.1050–75.1400° E`), using local JSON/GeoJSON datasets (`campus_data.json`, `campus_buildings.json`) and static media storage (`static/streetview/`) without user authentication or external DBMS servers.

### 1.5 Definitions, Acronyms, and Abbreviations
| Term / Acronym | Definition |
| :--- | :--- |
| **A\*** | Best-first graph search algorithm using $f(n) = g(n) + h(n)$ with Haversine heuristic $h(n)$ |
| **API** | Application Programming Interface (RESTful JSON over HTTP/HTTPS) |
| **CORS** | Cross-Origin Resource Sharing |
| **GeoJSON** | Open standard JSON format for encoding geographic features (`Polygon`, `LineString`) |
| **GPS** | Global Positioning System (accessed via HTML5 Geolocation API) |
| **Haversine** | Great-circle distance formula computing shortest surface distance in meters between coordinates |
| **HUD** | Heads-Up Display (top live turn-by-turn navigation banner) |
| **LLM** | Large Language Model (Gemini / OpenAI / Ollama with tool calling) |
| **OSRM** | Open Source Routing Machine (used for public road routing mode) |
| **Pannellum** | Lightweight WebGL-based 360° panorama viewer |
| **RTM** | Requirements Traceability Matrix |
| **Shoelace Formula** | Green's theorem polygon area and geometric centroid calculation method |
| **SRS** | Software Requirements Specification |

---

## 2. Overall Description

### 2.1 Product Perspective
CampusMap is a standalone, self-contained **two-tier web application** backed by file-based geospatial and structured JSON stores:
- **Backend Tier (`app.py`, `agent_navigator.py`):** A Python Flask server (`0.0.0.0:5000`) performing geospatial preprocessing (polygon centroid calculation, road-graph clustering, A\* routing), static media serving, photo upload persistence, and tool-grounded AI orchestration.
- **Data Tier (`campus_data.json`, `campus_buildings.json`, `static/streetview/`):**
  - `campus_data.json`: `67` GeoJSON features (`18` mapped building `Polygon`s and `49` road/pedestrian `LineString`s).
  - `campus_buildings.json`: `24` campus building records containing `117` rooms across floors, `58` Street View scenes, and `34` hotspot transitions.
- **Presentation Tier (`index.html`):** A responsive Single-Page Application (SPA) combining Leaflet (`1.9.4`), OSMBuildings (`0.2.2b`), Leaflet Routing Machine, and Pannellum (`2.5.6`), designed for desktop and mobile browsers (including forwarded/tunneled access).

### 2.2 Product Functions
1. **3D Campus Visualization & Theme Switching:** Displays extruded 3D campus buildings with department color-coding, floating badge pills, 360° perspective rotation (`45°` increments), and Dark Tech / Clean Light / Satellite 3D map layers.
2. **In-Campus A\* Pedestrian Routing & Public Road Mode:** Calculates optimal walking paths between any of the `18` mapped campus buildings or `[lat, lng]` coordinates, displaying distance (meters), estimated walk time (`1.3 m/s`), and polyline paths, with optional OSRM public road fallback.
3. **Capacity & Triage Topology Overlay:** Fetches `/api/map/graph` (`30` named topology nodes) to visualize `active_nodes / max_capacity` and `triage_priority` badges on map pills and building cards.
4. **Live GPS Navigation & Desk Walk Simulator:** Tracks live HTML5 geolocation and mobile compass heading, displays turn-by-turn bearing cues (`Left`, `Right`, `Straight`, `Arrived`), and provides a **Test Walk** simulator along interpolated route points.
5. **Building Directory & Nearest Discovery:** Displays cover photos, departments, HODs, student/faculty counts, labs, hours, and room availability (`Available` / `In Session`), plus **Nearest Building** snapping from GPS or map center.
6. **Google Maps-Style Walk-In Street View:** Provides multi-stop building walkthroughs (Exterior → Entrance → Corridor → Labs/Rooms), automatic detection of `2:1` 360° spheres vs. wide/standard phone photos (with drag-to-pan for wide panoramas), floating arrow hotspots, elevator floor dock, radar orientation cone, and live walk-in photo uploads.
7. **Agentic Live Campus Navigator:** Processes natural-language queries via Gemini/OpenAI/Ollama tool-calling or a deterministic offline grounded tool-router, generating contextual explanations, multi-stop routes, one-click 360° action chips, and live arrival narration during walks.

### 2.3 User Classes and Characteristics
| User Class | Profile & Technical Expertise | Primary Activities | Usage Frequency |
| :--- | :--- | :--- | :--- |
| **New Admission Students & Visitors** | Low familiarity with campus layout; basic smartphone/browser skills | Uses AI Live Navigator for guided tours (e.g., CSE + food court), views 3D map and exterior/entrance Street View | Occasional / First-week high |
| **Current Students & Faculty** | Familiar with campus; mobile/desktop browser users | Checks room availability, finds shortest pedestrian routes to labs/halls, inspects building hours & HOD info | Daily / Frequent |
| **Campus Contributors / Project Maintainers** | Technical or administrative users | Uploads real exterior, corridor, and room photos via the UI upload form to expand Street View walkthrough chains | Periodic |
| **Evaluators / Resilience Analysts** | Faculty reviewers or operations planners | Inspects `/api/map/graph` capacity/triage overlays, verifies A\* routing and Test Walk behavior | Review / Demo sessions |

### 2.4 Operating Environment
- **Server Platform:** Python 3.12+ (tested with Flask `3.1.3`, `flask-cors`, `werkzeug`) running on Linux/WSL2, macOS, or Windows.
- **Client Browsers:** Modern HTML5-compliant desktop and mobile browsers (Chrome, Edge, Firefox, Safari) with WebGL enabled (for 3D buildings and Pannellum 360° viewing).
- **Mobile & Port-Forwarding Access:** Accessible over LAN (`0.0.0.0:5000`) or HTTPS tunnels (`ngrok`, `cloudflared`, VS Code Port Forwarding) and USB `adb reverse`; HTTPS (or `localhost`) is required by mobile browsers for HTML5 Geolocation and `DeviceOrientationEvent`.
- **Network Connectivity:** Required for CDN libraries (Leaflet, OSMBuildings, Pannellum), Esri ArcGIS map tiles, OSRM public road routing, and optional cloud LLM calls (`GEMINI_API_KEY` / `OPENAI_API_KEY`). Local routing, building data, Street View media, and the offline grounded AI agent operate without external LLM connectivity.

### 2.5 Design and Implementation Constraints
- **File-Backed Persistence:** All building metadata and uploaded photo links persist directly to `campus_buildings.json` and `static/streetview/` rather than an RDBMS; concurrent writes are not locked by a database transaction manager.
- **Spatial Coverage Boundary:** Only `18` of the `24` buildings in `campus_buildings.json` currently have surveyed GeoJSON `Polygon` footprints in `campus_data.json`; the remaining `6` entries (`Central Library`, `School of Civil Engineering` [alias of `civil-dept`], `KLE Girls Hostel`, `Cricket Ground`, `Mech Circle`, `Indoor Sports Arena`) cannot be assigned independent outdoor A\* polygon routes without surveyed geometry.
- **Zero External LLM SDK Dependency:** LLM integrations (`Gemini`, `OpenAI`, `Ollama`) use Python's standard `urllib.request` and `.env` parsing without requiring third-party SDK packages (`google-genai`, `python-dotenv`, etc.).
- **WebGL Texture & Projection Constraints:** Wide phone panoramas exceeding `2:1` aspect ratio (e.g., `6048×2240` or `10144×2432`) can distort or exceed mobile WebGL `MAX_TEXTURE_SIZE` in 360° sphere mode, requiring automatic fallback to horizontal drag-pan Walk Photo viewing.

### 2.6 User Documentation
- **In-App Interactive Guidance:** Starter prompt chips inside the **🤖 AI Live Navigator** drawer, tooltips on floating controls, and inline form labels.
- **Repository Configuration & SRS Artifacts:** `.env.example` template for optional Gemini/Ollama setup, and this SRS documentation under `docs/`.

### 2.7 Assumptions and Dependencies
- **Assumptions:**
  - Client devices have JavaScript enabled and sufficient viewport/WebGL support for Leaflet and Pannellum.
  - Average campus pedestrian walking speed is `1.3 m/s` (`~4.68 km/h`) for walk-time estimation.
  - Road `LineString` vertices within `16 m` represent continuous junctions, and nodes within `32 m` represent pedestrian crossings/intersections.
- **Dependencies:**
  - Esri ArcGIS REST tile servers (Dark Gray, Light Gray, World Imagery) and CDN assets (`unpkg.com`, `cdn.jsdelivr.net`, `cdn.osmbuildings.org`).
  - Browser HTML5 Geolocation and `DeviceOrientationEvent` APIs for live outdoor tracking.
  - Optional external `GEMINI_API_KEY` (Google Generative Language API `v1beta`), `OPENAI_API_KEY`, or local Ollama server for generative LLM reasoning; deterministic local grounded agent serves as automatic fallback.

---

## 3. External Interface Requirements

### 3.1 User Interfaces (UI)
- **Main 3D Map Viewport (`#map`):** Full-screen (`100vw × 100vh`) interactive canvas with floating pill badges for each mapped building.
- **Left Navigation & Routing Panel (`#custom-routing-panel`):** Glassmorphic panel (`290px` desktop width; collapsible/responsive on `<=768px` mobile) containing Navigation Mode toggle (`In-Campus Path` / `Public Road`), Origin & Destination selectors (populated strictly with the `18` routable buildings), route summary card (`distance`, `walk time`, `waypoints`, `Start Navigation`, `Test Walk`), quick tools (`🧭 Nearest`, `📊 Capacity`), and Department Color Key.
- **Top-Right Theme Switcher (`.map-theme-switcher`):** Floating pill bar toggling `Dark Tech`, `Clean Light`, and `Satellite 3D`.
- **Bottom-Right Control Stack (`.floating-gps-controls` & `#ai-nav-toggle-btn`):** Circular FABs for 3D Rotation (`🔄`), Zoom In/Out (`+`/`−`), Nearest Building (`🧭`), Live GPS (`🎯`), and the **🤖 AI Live Navigator** pill button opening `#ai-nav-drawer` (`370px × 480px` desktop; bottom sheet on mobile).
- **Building Details Panel (`#building-details-panel`):** Displays Building & Entrance cover photo with stop count badge and **🚪 Walk Inside ➔** CTA, department/HOD/hours/labs metadata, optional capacity/triage metrics, clickable floor & room availability chips, and a collapsible **📤 Upload Building / Walk-In Photo** form.
- **Full-Screen Google-Style Street View Overlay (`#gmaps-streetview-wrapper`):** Top-left floating place card (Back button, title, floor/scene badge, `🌐 360° Sphere` / `🖼️ Walk Photo` toggle), right-side Elevator Floor Dock (`#gmaps-floor-dock`), bottom-left Radar Mini-Map (`#radar-map`, hidden on mobile `<=768px`), and bottom-center Walk-Through Dock (`#gmaps-walk-dock`) with scene breadcrumb pills, **⬅ Step Back**, and **⬆ Walk Forward**.
- **Live Turn-by-Turn Navigation HUD (`#live-nav-hud`):** Top-center dark banner showing directional turn icon (`⬆`, `↱`, `↰`, `🏁`), next maneuver distance, remaining distance/time, and Exit control.

### 3.2 Hardware Interfaces
- **GPS / Location Receiver (Client Device):** Accessed indirectly through the browser's `navigator.geolocation.watchPosition` (`enableHighAccuracy: true`, `timeout: 10000 ms`).
- **Magnetometer / Compass Sensor (Mobile Devices):** Accessed via browser `DeviceOrientationEvent` (`webkitCompassHeading` on iOS; `360 - event.alpha` on Android) to rotate `.gps-heading-beam`.
- **Display & Input Hardware:** Mouse drag/scroll and touch swipe/tap for 3D map panning, 360° panorama rotation, and wide-panorama horizontal scrolling; keyboard shortcuts (`Esc`, `W`/`ArrowUp`, `S`/`ArrowDown`).

### 3.3 Software Interfaces
- **Backend Web Framework:** Flask (`app.py`) with `flask_cors.CORS` and `werkzeug.utils.secure_filename`.
- **Frontend Mapping & Visualization Libraries:**
  - Leaflet `1.9.4` (2D/overlay vector rendering, markers, polylines, tooltips)
  - OSMBuildings `0.2.2b` (3D building polygon extrusion)
  - Leaflet Routing Machine (OSRM public road directions)
  - Pannellum `2.5.6` (WebGL 360° equirectangular panorama rendering & hotspot scenes)
- **AI / LLM Providers (Optional HTTP REST):**
  - Google Gemini `v1beta` `generateContent` endpoint (default `gemini-2.5-flash`) with function declarations
  - OpenAI-compatible `/chat/completions` endpoint (OpenAI or local Ollama) with tool calling

### 3.4 Communications Interfaces
- **Protocol & Encoding:** HTTP/1.1 (or HTTPS via reverse proxy/tunnel) exchanging UTF-8 JSON (`Content-Type: application/json`) and `multipart/form-data` (image uploads).
- **Dynamic Origin Resolution:** Client sets `API_BASE` to `window.location.origin` (falling back to `http://127.0.0.1:5000` for `file://`).
- **Media Caching Policy:** `/static/<path:filename>` returns `Cache-Control: no-cache, no-store, must-revalidate` so newly uploaded photos appear immediately without stale browser caching.
- **Core REST Endpoints:**
  - `GET /`, `GET /api/map`, `GET /api/map/graph`, `GET /api/map/nearest`, `GET /api/map/config`
  - `GET /api/buildings`, `GET /api/buildings/<identifier>`, `POST /api/buildings/<building_id>/upload`
  - `GET, POST /api/route`, `GET /api/agent/status`, `POST /api/agent/chat`

---

## 4. System Features & Functional Requirements

### 4.1 System Feature 1: Interactive 3D Campus Map, Themes & Capacity Overlay
- **4.1.1 Description and Priority:** Renders the KLE Tech campus buildings as 3D extruded polygons with semantic department color themes, multi-layer base maps, and optional node capacity/triage badges. **Priority: High.**
- **4.1.2 Stimulus/Response Sequences:**
  1. User opens `/` → System fetches `/api/buildings` and `/api/map`, computes/reads Shoelace centroids, extrudes `18` buildings in `OSMBuildings`, and attaches floating badge pills.
  2. User clicks a theme button (`Dark Tech`, `Clean Light`, `Satellite 3D`) → System swaps active Esri tile layer and updates active route polyline color.
  3. User clicks `🔄` → System rotates 3D building perspective by `+45°`.
  4. User clicks `📊 Capacity` → System fetches `/api/map/graph` and overlays `active_nodes/max_capacity` and `triage_priority` chips on map badges and the details panel.
- **4.1.3 Functional Requirements:**
  - **FR-01:** On startup, the backend shall compute exact geometric centroids (`compute_polygon_centroid`) for all `Polygon` features in `campus_data.json` and enrich `/api/map` responses with `centroid`, `centroid_lat`, and `centroid_lng`.
  - **FR-02:** The frontend shall render all GeoJSON `LineString` pathways, extrude mapped building polygons in 3D using department color themes (`buildingThemeMap`) and building heights, support `45°` 3D rotation, and switch cleanly between `Dark Tech`, `Clean Light`, and `Satellite 3D` tile layers within bounded campus panning limits (`campusBounds`).
  - **FR-03:** When toggled by the user, the system shall retrieve `/api/map/graph` (`active_nodes`, `max_capacity`, `triage_priority`) and display capacity/triage indicators on building badges and details cards.

### 4.2 System Feature 2: In-Campus A\* Pedestrian & Dual-Mode Routing
- **4.2.1 Description and Priority:** Computes shortest in-campus pedestrian routes across mapped roads and footpaths using Haversine-weighted A\*, with an alternate OSRM public-road mode. **Priority: High.**
- **4.2.2 Stimulus/Response Sequences:**
  1. User selects Origin and Destination from the `18` routable buildings and clicks **Initialize Path** → System calls `GET /api/route?start=...&dest=...`, renders a dashed polyline, frames it with asymmetric padding, and shows total meters, walk minutes, and waypoints.
  2. User switches to **Public Road** mode → System hides the in-campus polyline/summary and delegates endpoint coordinates to `L.Routing.control` (OSRM).
  3. User clicks **Clear** → System removes active route polylines, stop pins, and resets selectors.
- **4.2.3 Functional Requirements:**
  - **FR-04:** `CampusRoutingEngine` shall construct an undirected weighted graph from `LineString` features by clustering vertices within `16 m`, linking intersections within `32 m`, and connecting each building polygon centroid to its nearest road node.
  - **FR-05:** `find_node_by_name` shall resolve origin/destination queries deterministically using `building_id`, exact building name/key, exact alias, and partial fallback—preventing substring collisions (e.g., `"Main Building"` must resolve to `main-building`, not `admin-section`).
  - **FR-06:** `astar` shall track true path cost `g_cost` separately from `f_score = g_cost + h`, returning Leaflet `[lat, lng]` coordinates, distance in meters (`round(total_distance, 1)`), estimated walk time (`max(1, round(d / (1.3 * 60)))`), and instructions via `GET/POST /api/route`, returning HTTP `400` with an error message for invalid/unresolvable inputs.

### 4.3 System Feature 3: Live GPS Tracking, Compass Orientation & Turn-by-Turn HUD
- **4.3.1 Description and Priority:** Provides real-time pedestrian positioning, mobile compass heading beam, live turn-by-turn HUD guidance, and a desk **Test Walk** simulator. **Priority: Medium.**
- **4.3.2 Stimulus/Response Sequences:**
  1. User clicks `🎯` → System invokes `watchPosition`, renders a pulsing blue GPS dot + accuracy circle, and pans the map if coordinates fall within `campusBounds`.
  2. User clicks **📍 Start Navigation** on an initialized route → System opens `#live-nav-hud`, computes bearings (`calcBearing`) between consecutive route waypoints, and displays turn instructions (`Turn Left`, `Turn Right`, `Continue Straight`, `Arrived`).
  3. User clicks **🎮 Test Walk** → System interpolates waypoints (`~8 m` intervals) and steps the simulated user along the route every `1200 ms`, updating heading, HUD distance/time, and AI arrival narration.
- **4.3.3 Functional Requirements:**
  - **FR-07:** The frontend shall track live user location (`navigator.geolocation.watchPosition`) and hardware compass orientation (`DeviceOrientationEvent`), updating the GPS marker, accuracy radius, and directional heading beam while guarding against off-campus auto-panning outside `campusBounds`.
  - **FR-08:** During active navigation, `processLiveNavigationUpdate` shall advance waypoints within `15 m`, compute turn angles (`> 35°` right, `< -35°` left, else straight), display remaining distance/minutes in `#live-nav-hud`, and trigger arrival state within `12 m` of the final destination.
  - **FR-09:** The system shall provide a **Test Walk** simulator (`runSimulationLoop`) that interpolates along `activeRouteCoordinates` (or defaults to `C-LITE → School of Mechanical Engineering` if no route is active) so navigation can be demonstrated off-campus.

### 4.4 System Feature 4: Building Directory, Floor Availability & Nearest Discovery
- **4.4.1 Description and Priority:** Serves decoupled building metadata, indoor floor/room availability statuses, and closest-building geolocation snapping. **Priority: High.**
- **4.4.2 Stimulus/Response Sequences:**
  1. User clicks a 3D building polygon/badge → System displays cover photo (`Building & Entrance`), stop count, department, HOD, student/faculty stats, hours, labs, and floor cards with `Available` / `Busy` room chips.
  2. User clicks **🧭 Nearest** → System calls `GET /api/map/nearest?lat=...&lng=...` using live GPS or map center, pans to the nearest building, pre-fills Origin, and displays distance away in meters.
- **4.4.3 Functional Requirements:**
  - **FR-10:** `/api/buildings` and `/api/buildings/<identifier>` shall serve all `24` entries from `campus_buildings.json` matched by ID, name, or alias, while the routing Origin/Destination dropdowns in `index.html` shall only list the `18` buildings with valid GeoJSON polygons (`routableBuildings`).
  - **FR-11:** `/api/map/nearest` shall compute Haversine distance from `(lat, lng)` to all mapped polygon centroids and return the nearest building name, centroid coordinates, and distance in meters.

### 4.5 System Feature 5: Google Maps-Style Walk-In Street View
- **4.5.1 Description and Priority:** Enables users to preview a building's exterior/entrance, click **🚪 Walk Inside**, and step forward/backward across connected indoor scenes and floors using either 360° spheres or wide/standard photos. **Priority: High.**
- **4.5.2 Stimulus/Response Sequences:**
  1. User clicks **🚪 Walk Inside ➔** (or a floor/room chip) → System opens `#gmaps-streetview-wrapper` at the building's default entry scene (or selected room `sceneId`), loads the elevator floor dock and corner radar mini-map.
  2. System probes image aspect ratio: `~2:1` equirectangular panoramas (`1.85 <= ratio <= 2.15` or `is_360: true`) render in Pannellum 360° with directional arrow hotspots; standard photos (`< 1.85`) and ultra-wide phone sweeps (`> 2.15`, `is_360: false`) render in the Walk Photo viewer with horizontal click-and-drag panning and floating chevron hotspot buttons.
  3. User clicks **⬆ Walk Forward** (`ArrowUp`/`W`), **⬅ Step Back** (`ArrowDown`/`S`), a hotspot arrow, or a scene breadcrumb pill → System transitions scenes, updates walk history, and steps up/down floors when reaching floor boundaries.
- **4.5.3 Functional Requirements:**
  - **FR-12:** The Street View launcher (`launchGoogleStreetView`) shall display building title, department, active floor/scene badge, an elevator-style floor dock (`switchGmapsFloor`), a radar mini-map with synced yaw orientation cone (`radarYawInterval` cleared on exit/floor switch), and a bottom Walk-Through Dock (`#gmaps-walk-dock`).
  - **FR-13:** The viewer shall automatically select between 360° Pannellum projection and Perspective Walk Photo mode (supporting horizontal drag-panning for wide panoramas) based on `is_360` and image aspect ratio, while allowing manual toggle via `toggleProjectionMode` and rendering clickable scene hotspots in both modes.
  - **FR-14:** Users shall be able to walk forward (`walkStepForward`), step back through history (`walkStepBack`), jump via floor scene pills, or navigate via keyboard (`W`/`ArrowUp`, `S`/`ArrowDown`, `Esc`).

### 4.6 System Feature 6: Dynamic Campus Photo Upload & Walkthrough Builder
- **4.6.1 Description and Priority:** Allows users to upload real photos of building exteriors, entrances, corridors, or rooms directly from the browser and automatically wire them into Street View walkthrough chains. **Priority: Medium.**
- **4.6.2 Stimulus/Response Sequences:**
  1. User expands **📤 Upload Building / Walk-In Photo** in Building Details, selects floor level, chooses mode (`Complete Building Exterior`, `Main Entrance`, or `Add New Walk-In Stop`), attaches an image, and submits.
  2. Backend validates file extension, saves file under `static/streetview/<building_id>/<level_slug>/`, updates `campus_buildings.json` (plus in-memory `buildings_db` and `agent_navigator.buildings_db`), and auto-links bidirectional `hotSpots`.
- **4.6.3 Functional Requirements:**
  - **FR-15:** `POST /api/buildings/<building_id>/upload` shall accept image uploads (`png`, `jpg`, `jpeg`, `webp`, `gif`), sanitize filenames/paths via `secure_filename`, store `is_360`, and persist updated scene/room metadata to `campus_buildings.json` with immediate in-memory cache refresh.
  - **FR-16:** When uploading with `scene_id='exterior'` or `scene_id='__new__'`, the backend shall insert the new scene into `flr['scenes']` (setting `default_scene='exterior'` for exterior uploads) and automatically generate bidirectional forward/back `hotSpots` linking adjacent stops.

### 4.7 System Feature 7: Agentic Live Campus Navigator
- **4.7.1 Description and Priority:** Natural-language AI campus assistant grounded in live map and building tools that explains campus facilities, plans multi-stop walking tours, dispatches map/Street View actions, and narrates live arrival milestones. **Priority: High.**
- **4.7.2 Stimulus/Response Sequences:**
  1. User asks (e.g., *"I am a new CSE admission student, show me the CSE building and a food place"*) → `POST /api/agent/chat` invokes `AgentNavigator`, searches campus buildings/synonyms, computes a multi-stop A\* route (`BVB College BRT Station → C-LITE → The Hub`), and returns a grounded explanation + `actions` (`draw_route`, `open_building`) + `quick_actions` (`Start Live Nav`, `Test Walk`, `Inside C-LITE (360°)`, `Inside The Hub (360°)`).
  2. Frontend `executeAgentActions` draws the numbered multi-stop route on the map, populates the route summary, and renders clickable chips inside the chat bubble.
  3. During Live Nav / Test Walk, reaching within `20 m` of a stop triggers `checkLiveWaypointNarration`, posting an arrival prompt and 360° preview button in the chat.
- **4.7.3 Functional Requirements:**
  - **FR-17:** `AgentNavigator` shall expose grounded tools (`search_campus_places`, `find_nearest_building`, `get_building_indoor_guide`, `plan_campus_route`, `trigger_street_view`), support Gemini (`GEMINI_API_KEY`) and OpenAI/Ollama (`OPENAI_API_KEY`/`OLLAMA_BASE_URL`) tool-calling loops loaded dynamically from `.env`, and automatically fall back to `local_grounded_agent` when no external LLM is configured or reachable.
  - **FR-18:** `AgentNavigator` shall support multi-stop A\* routing, accurately distinguish routable polygon buildings (`18`) from Street-View-only entries (`6` unmapped/alias records) without fabricating outdoor routes, and return structured UI `actions` and `quick_actions` executed safely by the frontend (`escapeHtml` + `executeAgentActions`).

---

### 4.3 Use Cases / User Stories — Detailed User Flows

| Use Case ID | Title & Actor | Preconditions | Main Flow | Postconditions & Alternate Paths |
| :--- | :--- | :--- | :--- | :--- |
| **UC-01** | **New Admission Guided Tour** (New Student) | App loaded; `/api/agent/status` ready | 1. Student opens **🤖 AI Live Navigator** and selects or types *"New CSE admission student: show CSE building and food place"*.<br>2. Agent resolves `C-LITE` and `The Hub`, sets default campus entry (`BVB College BRT Station` if GPS unavailable), and runs `plan_campus_route`.<br>3. Frontend draws numbered stops (`1 → 2 → 3`), opens `C-LITE` details, and shows explanation + `360°` / `Test Walk` chips. | Multi-stop route rendered (`~922.2 m`); student can click `Test Walk` or `360°` chips. *Alt:* If student asks for an unmapped facility (e.g., `Central Library`), agent explains no outdoor polygon exists and offers 360° Street View. |
| **UC-02** | **Live Walk & Waypoint Narration** (Student / Visitor) | Route active (`activeRouteCoordinates` populated) | 1. User clicks **📍 Start Navigation** (or **🎮 Test Walk**).<br>2. `#live-nav-hud` opens and updates turn icon + remaining meters/minutes as location updates.<br>3. Upon entering `20 m` of an intermediate/final stop, `checkLiveWaypointNarration` posts arrival guidance + 360° button in AI chat. | Arrival banner (`🏁`) shown within `12 m` of destination. *Alt:* If browser GPS is blocked or off-campus, alert guides user to **Test Walk** and map does not pan away from `campusBounds`. |
| **UC-03** | **Walk-In Street View Exploration** (Visitor / Student) | Building has `>= 1` scene in `campus_buildings.json` | 1. User clicks a building (e.g., `Department of Biotechnology` or `C-LITE`) to inspect its Exterior/Entrance preview.<br>2. User clicks **🚪 Walk Inside ➔**.<br>3. User clicks **⬆ Walk Forward** (`W`/`ArrowUp`) or hotspot arrows to walk `Exterior → Entrance → Main Corridor` (and drags wide panoramas left/right) or switches floors via the Elevator Dock. | User explores indoor spaces seamlessly. *Alt:* User toggles `🌐 360° Sphere` / `🖼️ Walk Photo` manually at any time; `Esc` closes Street View. |
| **UC-04** | **Uploading Real Walk-In Stop Photos** (Maintainer) | Building Details panel open | 1. User expands **📤 Upload Building / Walk-In Photo**, selects Floor, picks `➕ Add New Walk-In Stop` (or `Complete Building Exterior`), enters stop title, selects image, and submits.<br>2. Backend stores file, updates `campus_buildings.json`, and links bidirectional `hotSpots`.<br>3. UI refreshes building data and cover photo immediately. | New stop appears in Street View Walk Dock with forward/back arrows. *Alt:* Unsupported file extension returns HTTP `400` error message inline. |
| **UC-05** | **Nearest Building & Capacity Inspection** (Analyst / Student) | Map loaded | 1. User clicks **🧭 Nearest** → System queries `/api/map/nearest` and highlights closest building with distance.<br>2. User clicks **📊 Capacity** → System fetches `/api/map/graph` and renders `active_nodes/max_capacity` and `triage_priority` badges across campus pills. | Nearest building selected as Origin and topology load visible. |

---

## 5. Non-Functional Requirements (NFRs)

### 5.1 Performance Requirements
- **NFR-01 (API & Routing Latency):** Local API endpoints (`/api/map`, `/api/buildings`, `/api/map/nearest`, `/api/route`, and offline `/api/agent/chat`) shall compute and return JSON responses within **< 250 ms** under normal single-node local/LAN usage.
- **NFR-02 (Initial Client Render & Media Responsiveness):** The 3D map and initial building badges shall render within **< 3 seconds** on standard broadband; static media responses shall disable stale browser caching (`no-cache`) while loading smoothly on image-level transition (`< 300 ms` step animation).
- **NFR-03 (Bounded Memory & Timer Hygiene):** Switching Street View floors or exiting Street View shall destroy prior Pannellum WebGL contexts (`svViewer.destroy()`) and clear active `setInterval` timers (`radarYawInterval`, `simulationTimer`) to prevent memory or CPU leaks during extended sessions.

### 5.2 Safety Requirements
- **NFR-04 (Non-Fabricated Spatial Guidance):** When a building lacks a mapped outdoor GeoJSON polygon (e.g., `Central Library`, `Cricket Ground`), both the routing dropdowns and `AgentNavigator` shall refrain from generating synthetic outdoor routes and instead clearly inform the user while offering indoor Street View.
- **NFR-05 (Graceful Degradation & Offline Resilience):** If external LLM APIs (`Gemini`, `OpenAI`, `Ollama`) fail, time out (`25 s` timeout), or lack credentials, `AgentNavigator` shall seamlessly fall back to `local_grounded_agent` without crashing or blocking navigation. Similarly, if browser GPS is unavailable or off-campus, the map shall preserve campus framing and offer **Test Walk**.

### 5.3 Security Requirements
- **NFR-06 (Upload File & Path Sanitization):** `POST /api/buildings/<building_id>/upload` shall validate extensions strictly against `ALLOWED_EXTENSIONS` (`png`, `jpg`, `jpeg`, `webp`, `gif`) and sanitize `building_id`, `level_slug`, and uploaded filenames via `werkzeug.utils.secure_filename` to prevent directory traversal or arbitrary script uploads.
- **NFR-07 (XSS Prevention in AI & Dynamic UI):** User prompts and agent replies rendered in `#ai-chat-messages` shall be HTML-escaped (`escapeHtml`) prior to formatting bold/italic/line-break markup so arbitrary HTML or script injection cannot execute.
- **NFR-08 (Credential & Transport Hygiene):** API keys (`GEMINI_API_KEY`, `OPENAI_API_KEY`) shall be stored solely in `.env` (excluded from Git via `.gitignore`) and never exposed in frontend code or API responses. Mobile deployments requiring Geolocation/Compass access shall run over HTTPS or `localhost` (`adb reverse`) to satisfy browser secure-context policies. *(Note: Current scope does not include user authentication/RBAC.)*

### 5.4 Software Quality Attributes
- **NFR-09 (Usability & Responsiveness):** Desktop (`> 768px`) and mobile (`<= 768px`) viewports shall remain legible without overlapping primary controls; Street View shall auto-select optimal projection (`360° Sphere` vs. `Walk Photo` with drag-panning) and support keyboard shortcuts (`W`/`S`/`Arrows`/`Esc`).
- **NFR-10 (Maintainability & Decoupled Data):** Building attributes, floors, rooms, and scenes are decoupled from map geometry (`campus_buildings.json` vs. `campus_data.json`), and AI orchestration (`agent_navigator.py`) is modularized separately from Flask HTTP routing (`app.py`).
- **NFR-11 (Portability):** Both backend and frontend run cross-platform without native binary compilation, using standard Python 3.12+ libraries plus Flask/`flask-cors` and origin-relative `API_BASE` URLs for seamless port-forwarding.
- **NFR-12 (Accuracy & Correctness):** A\* routing shall separate `f_score` and `g_cost` to guarantee shortest-path distance accuracy, and `CampusRoutingEngine` shall prioritize exact ID/name matching before partial substring matching.

### 5.5 Business Rules & Operational Constraints
- **BR-01 (Routable Building Constraint):** Only buildings with verified `Polygon` geometry in `campus_data.json` (`18` buildings) shall appear in the Origin/Destination routing selectors and `CampusRoutingEngine` path calculations.
- **BR-02 (Walk-Time Standard):** Pedestrian walk-time estimates across both `/api/route` and `#live-nav-hud` shall standardize on `1.3 m/s` average campus walking speed with a minimum displayed duration of `1` minute.
- **BR-03 (Upload Media Constraint):** Only image extensions (`png`, `jpg`, `jpeg`, `webp`, `gif`) are permitted for Street View uploads; new walk-in stops must auto-generate bidirectional navigation hotspots so users never reach a dead end without a step-back link.
- **BR-04 (Campus Framing Constraint):** Automated map panning on GPS updates shall occur only when coordinates lie within `campusBounds`, preventing off-campus GPS fixes from pulling the viewport away from the campus.
- **BR-05 (Key Order Preservation):** Flask JSON serialization shall disable alphabetical key sorting (`app.json.sort_keys = False`) so multi-stop Street View scenes preserve their intended walk-in order (`exterior → entrance → corridor → room`).
