from flask import Flask, jsonify, request, send_from_directory
from flask_cors import CORS
from werkzeug.utils import secure_filename
import json
import math
import heapq
import os
import uuid

from agent_navigator import AgentNavigator

app = Flask(__name__, static_folder='static')
app.json.sort_keys = False
MAX_IMAGE_BYTES = 15 * 1024 * 1024  # 15 MB image upload limit
MAX_VIDEO_BYTES = 80 * 1024 * 1024  # 80 MB walkthrough video upload limit
MAX_UPLOAD_BYTES = MAX_IMAGE_BYTES
app.config['MAX_CONTENT_LENGTH'] = MAX_VIDEO_BYTES
CORS(app)

DATA_DIR = os.path.dirname(os.path.abspath(__file__))


def _load_dotenv():
    """Load key=value pairs from .env in project root without external packages."""
    env_path = os.path.join(DATA_DIR, '.env')
    if not os.path.exists(env_path):
        return
    with open(env_path, 'r', encoding='utf-8') as f:
        for raw_line in f:
            line = raw_line.strip()
            if not line or line.startswith('#') or '=' not in line:
                continue
            key, val = line.split('=', 1)
            key = key.strip()
            val = val.strip().strip('"').strip("'")
            if key and val:
                os.environ[key] = val


_load_dotenv()
CAMPUS_DATA_PATH = os.path.join(DATA_DIR, 'campus_data.json')
BUILDINGS_DATA_PATH = os.path.join(DATA_DIR, 'campus_buildings.json')
UPLOAD_FOLDER = os.path.join(DATA_DIR, 'static', 'streetview')
ALLOWED_IMAGE_EXTENSIONS = {'png', 'jpg', 'jpeg', 'webp', 'gif'}
ALLOWED_VIDEO_EXTENSIONS = {'mp4', 'webm'}
ALLOWED_EXTENSIONS = ALLOWED_IMAGE_EXTENSIONS | ALLOWED_VIDEO_EXTENSIONS


def is_valid_image_bytes(header: bytes, ext: str) -> bool:
    """Validate actual image file magic bytes rather than trusting filename extension alone."""
    if not header or len(header) < 12:
        return False
    if ext in ('jpg', 'jpeg'):
        return header.startswith(b'\xff\xd8\xff')
    if ext == 'png':
        return header.startswith(b'\x89PNG\r\n\x1a\n')
    if ext == 'gif':
        return header.startswith(b'GIF87a') or header.startswith(b'GIF89a')
    if ext == 'webp':
        return header[:4] == b'RIFF' and header[8:12] == b'WEBP'
    return False


def is_valid_video_bytes(header: bytes, ext: str) -> bool:
    """Validate walkthrough video magic bytes for MP4 and WebM uploads."""
    if not header or len(header) < 8:
        return False
    if ext == 'mp4':
        return header[4:8] == b'ftyp'
    if ext == 'webm':
        return header.startswith(b'\x1a\x45\xdf\xa3')
    return False


@app.errorhandler(413)
def handle_file_too_large(_err):
    return jsonify({
        "status": "error",
        "message": f"Uploaded file exceeds maximum allowed size of {MAX_VIDEO_BYTES // (1024 * 1024)} MB"
    }), 413

# -------------------------------------------------------------
# 1. Geospatial Mathematics (Haversine & Shoelace Centroids)
# -------------------------------------------------------------
def haversine_distance_m(coord1, coord2):
    """
    Computes accurate great-circle distance in meters between two [lng, lat] points.
    """
    lon1, lat1 = coord1[0], coord1[1]
    lon2, lat2 = coord2[0], coord2[1]
    R = 6371000  # Earth radius in meters
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlam = math.radians(lon2 - lon1)
    a = math.sin(dphi / 2)**2 + math.cos(phi1) * math.cos(phi2) * math.sin(dlam / 2)**2
    c = 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))
    return R * c

def compute_polygon_centroid(coords):
    """
    Calculates true geometric centroid of a polygon via Green's theorem (Shoelace formula).
    Input: list of [lng, lat] coordinates representing polygon outer ring.
    Output: [centroid_lng, centroid_lat]
    """
    if not coords or len(coords) == 0:
        return None
    pts = list(coords)
    if pts[0] != pts[-1]:
        pts.append(pts[0])
    
    n = len(pts)
    if n < 4:  # Triangle has 4 pts when closed
        avg_lng = sum(p[0] for p in coords) / len(coords)
        avg_lat = sum(p[1] for p in coords) / len(coords)
        return [avg_lng, avg_lat]
        
    signed_area = 0.0
    cx = 0.0
    cy = 0.0
    for i in range(n - 1):
        x0, y0 = pts[i][0], pts[i][1]
        x1, y1 = pts[i + 1][0], pts[i + 1][1]
        cross = (x0 * y1) - (x1 * y0)
        signed_area += cross
        cx += (x0 + x1) * cross
        cy += (y0 + y1) * cross
        
    signed_area *= 0.5
    if abs(signed_area) < 1e-12:
        avg_lng = sum(p[0] for p in coords) / len(coords)
        avg_lat = sum(p[1] for p in coords) / len(coords)
        return [avg_lng, avg_lat]
        
    return [cx / (6.0 * signed_area), cy / (6.0 * signed_area)]

# -------------------------------------------------------------
# 2. Data Initialization & Pre-computation
# -------------------------------------------------------------
with open(CAMPUS_DATA_PATH, 'r', encoding='utf-8') as f:
    campus_geojson = json.load(f)

def load_buildings_data():
    if os.path.exists(BUILDINGS_DATA_PATH):
        with open(BUILDINGS_DATA_PATH, 'r', encoding='utf-8') as f:
            return json.load(f)
    return {}

buildings_db = load_buildings_data()

# Precompute polygon centroids and enrich GeoJSON features
for feature in campus_geojson['features']:
    geom = feature.get('geometry', {})
    if geom.get('type') == 'Polygon':
        coords = geom.get('coordinates', [[]])[0]
        centroid = compute_polygon_centroid(coords)
        feature['properties']['centroid'] = centroid
        feature['properties']['centroid_lat'] = centroid[1] if centroid else None
        feature['properties']['centroid_lng'] = centroid[0] if centroid else None

# -------------------------------------------------------------
# 3. In-Campus Pedestrian & Road Graph for A* Routing
# -------------------------------------------------------------
class CampusRoutingEngine:
    def __init__(self, geojson_data, buildings):
        self.geojson = geojson_data
        self.buildings = buildings
        self.clusters = []
        self.adj = {}
        self.building_nodes = {}
        self.building_nodes_by_id = {}
        self.build_graph()

    def build_graph(self):
        lines = [f for f in self.geojson['features'] if f.get('geometry', {}).get('type') == 'LineString']
        
        # Collect road vertices and cluster within 16 meters to bridge minor trace gaps
        all_pts = []
        for l in lines:
            for c in l['geometry']['coordinates']:
                all_pts.append((round(c[0], 6), round(c[1], 6)))

        self.clusters = []
        for p in all_pts:
            matched = False
            for c in self.clusters:
                if haversine_distance_m(p, c['rep']) < 16:
                    matched = True
                    break
            if not matched:
                self.clusters.append({'rep': p, 'id': len(self.clusters)})

        self.adj = {c['id']: {} for c in self.clusters}

        # Add edges along LineStrings
        for l in lines:
            coords = l['geometry']['coordinates']
            for i in range(len(coords) - 1):
                u = self.get_closest_node(coords[i])[0]
                v = self.get_closest_node(coords[i + 1])[0]
                if u != v:
                    d = haversine_distance_m(self.clusters[u]['rep'], self.clusters[v]['rep'])
                    self.adj[u][v] = min(self.adj[u].get(v, float('inf')), d)
                    self.adj[v][u] = min(self.adj[v].get(u, float('inf')), d)

        # Connect graph nodes that are within 32 meters of each other (crossings / intersections)
        node_ids = list(self.adj.keys())
        for i in range(len(node_ids)):
            u = node_ids[i]
            for j in range(i + 1, len(node_ids)):
                v = node_ids[j]
                d = haversine_distance_m(self.clusters[u]['rep'], self.clusters[v]['rep'])
                if d < 32:
                    self.adj[u][v] = min(self.adj[u].get(v, float('inf')), d)
                    self.adj[v][u] = min(self.adj[v].get(u, float('inf')), d)

        # Connect building centroids to the road graph
        for feature in self.geojson['features']:
            props = feature.get('properties', {})
            name = props.get('name')
            bldg_id = (props.get('building_id') or '').strip().lower()
            if feature.get('geometry', {}).get('type') == 'Polygon' and name:
                centroid = props.get('centroid')
                if centroid:
                    nearest_road_node, dist = self.get_closest_node(centroid)
                    bldg_node_id = len(self.clusters)
                    self.clusters.append({'rep': centroid, 'id': bldg_node_id, 'name': name, 'building_id': bldg_id})
                    self.adj[bldg_node_id] = {nearest_road_node: dist}
                    self.adj[nearest_road_node][bldg_node_id] = dist
                    self.building_nodes[name.lower()] = bldg_node_id
                    if bldg_id:
                        self.building_nodes_by_id[bldg_id] = bldg_node_id

    def get_closest_node(self, coord):
        best_id = 0
        best_dist = float('inf')
        for c in self.clusters:
            d = haversine_distance_m(coord, c['rep'])
            if d < best_dist:
                best_dist = d
                best_id = c['id']
        return best_id, best_dist

    def find_node_by_name(self, name_query):
        query = name_query.strip().lower()
        # 1. Direct exact match by building_id or GeoJSON name
        if query in self.building_nodes_by_id:
            return self.building_nodes_by_id[query]
        if query in self.building_nodes:
            return self.building_nodes[query]

        # 2. Exact match in buildings_db (key, name, id, or aliases) -> resolve via building_id first
        for bldg_name, bldg_info in self.buildings.items():
            bldg_id = (bldg_info.get('id') or '').strip().lower()
            candidates = [bldg_name.lower(), (bldg_info.get('name') or '').lower(), bldg_id] + [
                a.lower() for a in bldg_info.get('aliases', [])
            ]
            if query in candidates:
                if bldg_id in self.building_nodes_by_id:
                    return self.building_nodes_by_id[bldg_id]
                for cand in candidates:
                    if cand in self.building_nodes:
                        return self.building_nodes[cand]

        # 3. Unambiguous partial match against GeoJSON building names
        partial_matches = []
        for key, node_id in self.building_nodes.items():
            if query in key or key in query:
                partial_matches.append(node_id)
        if len(set(partial_matches)) == 1:
            return partial_matches[0]
        if len(set(partial_matches)) > 1:
            return None  # Ambiguous partial query

        # 4. Unambiguous partial match against buildings_db aliases
        alias_matches = []
        for bldg_name, bldg_info in self.buildings.items():
            bldg_id = (bldg_info.get('id') or '').strip().lower()
            aliases = [a.lower() for a in bldg_info.get('aliases', [])] + [bldg_name.lower()]
            if any(query in a or a in query for a in aliases):
                if bldg_id in self.building_nodes_by_id:
                    alias_matches.append(self.building_nodes_by_id[bldg_id])
                else:
                    for key, node_id in self.building_nodes.items():
                        if any(a in key or key in a for a in aliases):
                            alias_matches.append(node_id)
        if len(set(alias_matches)) == 1:
            return alias_matches[0]
        return None

    def astar(self, start_id, goal_id):
        pq = [(0, 0.0, start_id, [start_id])]
        visited = {}
        while pq:
            _, g_cost, curr, path = heapq.heappop(pq)
            if curr == goal_id:
                return path, g_cost
            if curr in visited and visited[curr] <= g_cost:
                continue
            visited[curr] = g_cost
            for nxt, weight in self.adj.get(curr, {}).items():
                new_cost = g_cost + weight
                if nxt not in visited or new_cost < visited[nxt]:
                    h = haversine_distance_m(self.clusters[nxt]['rep'], self.clusters[goal_id]['rep'])
                    heapq.heappush(pq, (new_cost + h, new_cost, nxt, path + [nxt]))
        return None, float('inf')

    def route(self, start_param, dest_param):
        # Resolve start
        if isinstance(start_param, str):
            start_node = self.find_node_by_name(start_param)
        else:
            start_node, _ = self.get_closest_node(start_param)

        # Resolve destination
        if isinstance(dest_param, str):
            dest_node = self.find_node_by_name(dest_param)
        else:
            dest_node, _ = self.get_closest_node(dest_param)

        if start_node is None or dest_node is None:
            return None, "Unable to resolve start or destination location."

        path_nodes, total_distance = self.astar(start_node, dest_node)
        if not path_nodes:
            return None, "No path found between the specified locations."

        # Coordinates formatted as Leaflet-friendly [lat, lng]
        route_coords = [[self.clusters[nid]['rep'][1], self.clusters[nid]['rep'][0]] for nid in path_nodes]
        
        # Calculate human-readable walking directions
        walk_speed_mps = 1.3  # Average campus pedestrian walking speed ~4.7 km/h
        walk_time_mins = max(1, round(total_distance / (walk_speed_mps * 60)))

        instructions = []
        instructions.append(f"Start journey at {self.clusters[start_node].get('name', 'selected origin')}")
        if len(path_nodes) > 2:
            mid_node = path_nodes[len(path_nodes) // 2]
            mid_name = self.clusters[mid_node].get('name', 'campus pathway')
            instructions.append(f"Follow designated pedestrian route past {mid_name}")
        instructions.append(f"Arrive at destination: {self.clusters[dest_node].get('name', 'selected target')}")

        return {
            "status": "success",
            "distance_meters": round(total_distance, 1),
            "walk_time_minutes": walk_time_mins,
            "coordinates": route_coords,
            "instructions": instructions,
            "nodes_count": len(path_nodes)
        }, None

routing_engine = CampusRoutingEngine(campus_geojson, buildings_db)
agent_navigator = AgentNavigator(
    campus_geojson,
    buildings_db,
    routing_engine,
    compute_polygon_centroid,
    haversine_distance_m,
)

# -------------------------------------------------------------
# 4. API Endpoints
# -------------------------------------------------------------
@app.route('/static/<path:filename>')
def serve_static_media(filename):
    """
    Serves static media files with flexible path normalization (level1 <-> level_1)
    and disables aggressive browser caching so newly dropped photos update instantly.
    """
    full_path = os.path.join(app.static_folder, filename)
    if not os.path.exists(full_path):
        # Try converting level_X to levelX or vice-versa
        alt_filename = filename
        if 'level_' in filename:
            alt_filename = filename.replace('level_', 'level')
        elif 'level' in filename:
            for digit in '123456789':
                if f'level{digit}' in filename:
                    alt_filename = filename.replace(f'level{digit}', f'level_{digit}')
                    break
        alt_full_path = os.path.join(app.static_folder, alt_filename)
        if os.path.exists(alt_full_path):
            filename = alt_filename
            full_path = alt_full_path

    response = send_from_directory(app.static_folder, filename, conditional=True)
    response.headers['Accept-Ranges'] = 'bytes'
    response.headers['Cache-Control'] = 'no-cache, no-store, must-revalidate'
    response.headers['Pragma'] = 'no-cache'
    response.headers['Expires'] = '0'
    return response

@app.route('/', methods=['GET'])
def index():
    """Serves the main interactive 3D map client."""
    return send_from_directory(DATA_DIR, 'index.html')

@app.route('/api/map', methods=['GET'])
def get_map():
    """Returns the enriched GeoJSON data containing polygon centroids."""
    return jsonify(campus_geojson)

@app.route('/api/map/graph', methods=['GET'])
def get_graph_topology():
    """Returns node resource allocation data clearly labelled as static/sample dataset."""
    nodes = []
    for feature in campus_geojson['features']:
        props = feature.get('properties', {})
        if 'name' in props:
            has_props = ('active_nodes' in props) or ('capacity' in props) or ('priority' in props)
            nodes.append({
                "node_id": props['name'],
                "active_nodes": props.get('active_nodes', 4),
                "max_capacity": props.get('capacity', 200),
                "triage_priority": props.get('priority', 'normal'),
                "source": "geojson_property" if has_props else "sample_default"
            })
    return jsonify({
        "status": "ready_for_allocation",
        "data_source": "static_sample",
        "topology": nodes
    })

@app.route('/api/map/nearest', methods=['GET'])
def get_nearest_node():
    """
    Finds the closest building using true polygon centroids and Haversine distance in meters.
    Example: /api/map/nearest?lat=15.3689&lng=75.1214
    """
    try:
        lat = float(request.args.get('lat', 15.3689))
        lng = float(request.args.get('lng', 75.1214))
    except (TypeError, ValueError):
        return jsonify({"status": "error", "message": "Invalid numeric coordinates for 'lat' or 'lng'"}), 400

    if not (-90.0 <= lat <= 90.0 and -180.0 <= lng <= 180.0) or math.isnan(lat) or math.isnan(lng):
        return jsonify({"status": "error", "message": "Coordinates out of valid latitude/longitude range"}), 400

    query_coord = [lng, lat]

    nearest_node = None
    min_dist_meters = float('inf')
    best_centroid = None

    for feature in campus_geojson['features']:
        props = feature.get('properties', {})
        if feature['geometry']['type'] == 'Polygon' and 'name' in props:
            centroid = props.get('centroid')
            if not centroid:
                coords = feature['geometry']['coordinates'][0]
                centroid = compute_polygon_centroid(coords)
            
            dist_m = haversine_distance_m(query_coord, centroid)
            if dist_m < min_dist_meters:
                min_dist_meters = dist_m
                nearest_node = props['name']
                best_centroid = {"lat": centroid[1], "lng": centroid[0]}

    return jsonify({
        "query_coordinates": {"lat": lat, "lng": lng},
        "nearest_node": nearest_node,
        "centroid": best_centroid,
        "distance_meters": round(min_dist_meters, 2)
    })

@app.route('/api/buildings', methods=['GET'])
def get_buildings():
    """Dynamic buildings endpoint serving decoupled floor and department data."""
    global buildings_db
    buildings_db = load_buildings_data()
    return jsonify({
        "status": "success",
        "count": len(buildings_db),
        "buildings": buildings_db
    })

@app.route('/api/buildings/<path:identifier>', methods=['GET'])
def get_building_detail(identifier):
    """Retrieve detailed floor and streetview metadata for a specific building."""
    global buildings_db
    buildings_db = load_buildings_data()
    ident = identifier.strip().lower()

    for name, data in buildings_db.items():
        if data.get('id', '').lower() == ident or name.lower() == ident:
            return jsonify({"status": "success", "building": data})
        if any(ident == a.lower() for a in data.get('aliases', [])):
            return jsonify({"status": "success", "building": data})

    return jsonify({"status": "error", "message": f"Building '{identifier}' not found"}), 404

@app.route('/api/buildings/<building_id>/upload', methods=['POST'])
def upload_building_image(building_id):
    """
    Upload real photos or walkthrough videos for a building/floor.
    Supports regular wide photos, 360 equirectangular panoramas, and MP4/WebM video clips.
    """
    global buildings_db
    if 'file' not in request.files:
        return jsonify({"status": "error", "message": "No file part in request"}), 400

    file = request.files['file']
    if file.filename == '':
        return jsonify({"status": "error", "message": "No file selected"}), 400

    level = request.form.get('level', 'Level 1').strip()
    room_name = request.form.get('room', '').strip()
    scene_id = request.form.get('scene_id', '').strip()
    scene_title = request.form.get('scene_title', '').strip()
    link_from = request.form.get('link_from', '').strip()
    confirm_link = request.form.get('confirm_link', 'false').lower() == 'true'
    is_360 = request.form.get('is_360', 'false').lower() == 'true'

    ext = file.filename.rsplit('.', 1)[-1].lower() if '.' in file.filename else ''
    if ext not in ALLOWED_EXTENSIONS:
        return jsonify({"status": "error", "message": "Allowed extensions: " + ", ".join(sorted(ALLOWED_EXTENSIONS))}), 400

    is_video = ext in ALLOWED_VIDEO_EXTENSIONS
    size_limit = MAX_VIDEO_BYTES if is_video else MAX_IMAGE_BYTES

    # Read and validate file magic bytes + size limit
    file_bytes = file.stream.read(size_limit + 1)
    if len(file_bytes) > size_limit:
        return jsonify({"status": "error", "message": f"File exceeds {size_limit // (1024 * 1024)} MB limit"}), 413
    if is_video:
        if not is_valid_video_bytes(file_bytes[:16], ext):
            return jsonify({"status": "error", "message": "Invalid video file content (magic bytes do not match extension)"}), 400
    elif not is_valid_image_bytes(file_bytes[:16], ext):
        return jsonify({"status": "error", "message": "Invalid image file content (magic bytes do not match extension)"}), 400

    # Validate target building before storing file
    buildings = load_buildings_data()
    target_bldg = None
    for name, b in buildings.items():
        if b.get('id', '').lower() == building_id.lower() or name.lower() == building_id.lower():
            target_bldg = b
            break

    if not target_bldg:
        return jsonify({"status": "error", "message": f"Building '{building_id}' not found"}), 404

    safe_bldg_slug = secure_filename(building_id.lower()) or 'building'
    orig_safe = secure_filename(file.filename) or f"upload.{ext}"

    if is_video:
        video_dir = os.path.join(UPLOAD_FOLDER, safe_bldg_slug, 'videos')
        os.makedirs(video_dir, exist_ok=True)
        clip_id = request.form.get('video_clip', '').strip()
        safe_clip_id = secure_filename(clip_id)
        filename = f"{safe_clip_id}.{ext}" if safe_clip_id else f"{uuid.uuid4().hex[:8]}_{orig_safe}"
        save_path = os.path.join(video_dir, filename)
        with open(save_path, 'wb') as out_f:
            out_f.write(file_bytes)
        relative_url = f"/static/streetview/{safe_bldg_slug}/videos/{filename}"

        video_walk = target_bldg.get('video_walk')
        if isinstance(video_walk, dict) and clip_id and clip_id in video_walk.get('clips', {}):
            video_walk['clips'][clip_id]['src'] = relative_url
            with open(BUILDINGS_DATA_PATH, 'w', encoding='utf-8') as f:
                json.dump(buildings, f, indent=2)
            buildings_db = buildings
            agent_navigator.buildings_db = buildings

        return jsonify({
            "status": "success",
            "message": "Video uploaded successfully",
            "video_url": relative_url,
            "is_video": True,
            "clip_id": clip_id,
        })

    target_flr = None
    for flr in target_bldg.get('floors', []):
        if flr.get('level', '').lower() == level.lower():
            target_flr = flr
            break

    if not target_flr:
        return jsonify({"status": "error", "message": f"Floor '{level}' not found for '{target_bldg.get('name')}'"}), 404

    # Save file with collision-safe generated storage name into static/streetview/<building_id>/<level_slug>/
    level_slug = level.lower().replace(' ', '_')
    safe_lvl_slug = secure_filename(level_slug) or 'floor'
    target_dir = os.path.join(UPLOAD_FOLDER, safe_bldg_slug, safe_lvl_slug)
    os.makedirs(target_dir, exist_ok=True)

    filename = f"{uuid.uuid4().hex[:8]}_{orig_safe}"
    save_path = os.path.join(target_dir, filename)
    with open(save_path, 'wb') as out_f:
        out_f.write(file_bytes)

    relative_url = f"/static/streetview/{safe_bldg_slug}/{safe_lvl_slug}/{filename}"

    flr = target_flr
    target_scene = scene_id
    if room_name:
        for rm in flr.get('rooms', []):
            if rm.get('name', '').lower() == room_name.lower():
                rm['image'] = relative_url
                if not target_scene and rm.get('sceneId'):
                    target_scene = rm['sceneId']
    else:
        if 'streetview' not in flr or not flr['streetview']:
            flr['streetview'] = {}
        flr['streetview']['image'] = relative_url
        flr['streetview']['is_360'] = is_360
        flr['streetview']['title'] = f"{target_bldg.get('name')} - {level}"

    scenes = flr.setdefault('scenes', {})
    if isinstance(scenes, dict):
        if scene_id == '__new__':
            base_slug = secure_filename((scene_title or 'step').lower().replace(' ', '_')) or 'step'
            slug = base_slug
            idx = 2
            while slug in scenes:
                slug = f"{base_slug}_{idx}"
                idx += 1
            prev_scene = link_from if link_from in scenes else (list(scenes.keys())[-1] if scenes else None)
            target_scene = slug
            scenes[target_scene] = {
                'title': scene_title or f"{level} - {target_scene.replace('_', ' ').title()}",
                'panorama': relative_url,
                'is_360': is_360,
                'hotSpots': [],
            }
            if confirm_link and prev_scene:
                prev_title = scenes[prev_scene].get('title', prev_scene).split(' - ')[0]
                scenes[prev_scene].setdefault('hotSpots', []).append({
                    'pitch': -5, 'yaw': 0, 'type': 'scene',
                    'text': f"Move to {scenes[target_scene]['title']} →",
                    'sceneId': target_scene,
                })
                scenes[target_scene]['hotSpots'].append({
                    'pitch': -6, 'yaw': 180, 'type': 'scene',
                    'text': f"← Back to {prev_title}",
                    'sceneId': prev_scene,
                })
        elif scene_id == 'exterior' and 'exterior' not in scenes:
            existing_entry = flr.get('default_scene') or ('entrance' if 'entrance' in scenes else (next(iter(scenes), None)))
            new_scenes = {
                'exterior': {
                    'title': scene_title or f"{target_bldg.get('name')} - Exterior & Main Building",
                    'panorama': relative_url,
                    'is_360': is_360,
                    'hotSpots': [],
                }
            }
            new_scenes.update(scenes)
            flr['scenes'] = new_scenes
            flr['default_scene'] = 'exterior'
            target_scene = 'exterior'
            if confirm_link and existing_entry and existing_entry in new_scenes:
                new_scenes['exterior']['hotSpots'].append({
                    'pitch': -5, 'yaw': 0, 'type': 'scene',
                    'text': f"🚪 Walk Inside ({existing_entry.replace('_', ' ').title()}) →",
                    'sceneId': existing_entry,
                })
                new_scenes[existing_entry].setdefault('hotSpots', []).append({
                    'pitch': -6, 'yaw': 180, 'type': 'scene',
                    'text': "← Step Outside to Building Exterior",
                    'sceneId': 'exterior',
                })
        else:
            if not target_scene or target_scene not in scenes:
                target_scene = flr.get('default_scene') or next(iter(scenes), 'entrance')
            if target_scene not in scenes:
                scenes[target_scene] = {
                    'title': scene_title or f"{target_bldg.get('name')} - {level}",
                    'panorama': relative_url,
                    'is_360': is_360,
                    'hotSpots': [],
                }
            else:
                scenes[target_scene]['panorama'] = relative_url
                scenes[target_scene]['is_360'] = is_360
                if scene_title:
                    scenes[target_scene]['title'] = scene_title

    with open(BUILDINGS_DATA_PATH, 'w', encoding='utf-8') as f:
        json.dump(buildings, f, indent=2)
    buildings_db = buildings
    agent_navigator.buildings_db = buildings

    return jsonify({
        "status": "success",
        "message": "Image uploaded successfully",
        "image_url": relative_url,
        "is_360": is_360
    })

@app.route('/api/route', methods=['GET', 'POST'])
def calculate_in_campus_route():
    """
    Calculates in-campus optimal pedestrian navigation using A* algorithm.
    Query params or JSON payload:
      start: building name OR 'lat,lng'
      dest: building name OR 'lat,lng'
    """
    if request.method == 'POST':
        data = request.get_json() or {}
        start = data.get('start')
        dest = data.get('dest')
    else:
        start = request.args.get('start')
        dest = request.args.get('dest')

    if not start or not dest:
        return jsonify({"status": "error", "message": "Parameters 'start' and 'dest' are required"}), 400

    # Parse coordinates if given as 'lat,lng'
    def parse_param(val):
        if ',' in val:
            try:
                parts = [float(p.strip()) for p in val.split(',')]
                return [parts[1], parts[0]]  # [lng, lat]
            except ValueError:
                return val
        return val

    start_param = parse_param(start)
    dest_param = parse_param(dest)

    route_data, err = routing_engine.route(start_param, dest_param)
    if err:
        return jsonify({"status": "error", "message": err}), 400

    return jsonify(route_data)

@app.route('/api/map/config', methods=['GET'])
def get_ui_config():
    """Returns FinTech glassmorphic styling config."""
    return jsonify({
        "theme": "dark_mode_glassmorphism",
        "styling": {
            "backdrop_filter": "blur(12px)",
            "accents": {
                "primary": "#10b981",
                "secondary": "#4f46e5",
                "highlight": "#39ff14",
                "campus_pedestrian": "#2563eb"
            },
            "map_elements": {
                "building_fill": "rgba(79, 70, 229, 0.4)",
                "road_stroke": "#10b981",
                "pathway_stroke": "#2563eb"
            }
        }
    })

@app.route('/api/agent/status', methods=['GET'])
def get_agent_status():
    """Returns active Agentic Navigator backend mode and starter prompts."""
    _load_dotenv()
    return jsonify({
        "status": "success",
        **agent_navigator.get_provider_info(),
    })


@app.route('/api/agent/chat', methods=['POST'])
def agent_chat():
    """Agentic Live Navigator chat endpoint returning reply + structured UI actions."""
    _load_dotenv()
    payload = request.get_json() or {}
    message = payload.get('message', '')
    user_location = payload.get('user_location')
    current_building = payload.get('current_building')
    history = payload.get('history', [])

    result = agent_navigator.chat(
        message=message,
        user_location=user_location,
        current_building=current_building,
        history=history,
    )
    status_code = 200 if result.get('status') == 'success' else 400
    return jsonify(result), status_code


if __name__ == '__main__':
    app.run(debug=True, host='0.0.0.0', port=5000)
