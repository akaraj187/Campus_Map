"""
Agentic Live Navigator for CampusMap.

Provides a tool-grounded campus AI navigator backed by the live GeoJSON routing
graph and campus_buildings.json metadata. Supports Gemini, OpenAI/Ollama, and a
deterministic local grounded agent fallback so navigation works offline too.
"""

import json
import math
import os
import re
import urllib.error
import urllib.request


ALLOWED_UI_ACTIONS = {
    "draw_route",
    "open_building",
    "pan_to",
    "launch_streetview",
    "launch_video_walk",
    "start_live_nav",
    "start_test_walk",
}


# Domain keyword expansions so natural student queries map cleanly to campus entities
DOMAIN_SYNONYMS = {
    "cse": ["computer science", "c-lite", "algorithms", "cloud", "cyber security"],
    "computer": ["computer science", "c-lite", "data science", "ai"],
    "coding": ["computer science", "c-lite", "algorithms"],
    "food": ["canteen", "the hub", "dining", "lounge", "lunch", "snacks", "eat", "cafe", "hungry"],
    "eat": ["canteen", "the hub", "food court", "dining"],
    "hungry": ["canteen", "the hub", "food court"],
    "canteen": ["the hub", "food court"],
    "admission": ["admin", "main building 2", "administration", "first year", "lhc"],
    "admin": ["main building 2", "administration", "admin section"],
    "fresher": ["first year", "lhc", "c-lite", "the hub"],
    "freshman": ["first year", "lhc", "the hub"],
    "first year": ["lhc", "lecture hall complex", "applied physics", "chemistry"],
    "mech": ["mechanical", "robotics", "thermal"],
    "robotics": ["mechanical", "robotics lab"],
    "ece": ["electronics", "ec & ee", "vlsi", "embedded"],
    "eee": ["electrical", "ec & ee", "smart grid", "main building 2"],
    "ai": ["data science", "main building", "gpu compute", "applied ml"],
    "ml": ["data science", "main building", "applied ml"],
    "startup": ["deshpande foundation", "sandbox", "incubation"],
    "sports": ["gymkhana", "cricket", "indoor sports arena", "fitness"],
    "gym": ["gymkhana", "fitness"],
    "hostel": ["boys hostel", "girls hostel"],
    "library": ["central library", "reading", "books"],
    "bus": ["brt station", "transit"],
    "gate": ["brt station", "main building"],
    "auditorium": ["bt auditorium", "amphitheater"],
}


class AgentNavigator:
    """Tool-using campus navigator with LLM and offline grounded fallback modes."""

    def __init__(self, geojson_data, buildings_db, routing_engine, centroid_fn, distance_fn):
        self.geojson = geojson_data
        self.buildings_db = buildings_db
        self.routing_engine = routing_engine
        self.compute_centroid = centroid_fn
        self.haversine_distance_m = distance_fn
        self.polygon_by_id = {}
        self.polygon_by_name = {}
        self._index_polygons()

    def _index_polygons(self):
        for feature in self.geojson.get("features", []):
            if feature.get("geometry", {}).get("type") != "Polygon":
                continue
            props = feature.get("properties", {})
            b_id = (props.get("building_id") or "").strip().lower()
            name = (props.get("name") or "").strip()
            centroid = props.get("centroid")
            if not centroid:
                coords = feature.get("geometry", {}).get("coordinates", [[]])[0]
                centroid = self.compute_centroid(coords)
            entry = {"name": name, "building_id": b_id, "centroid": centroid}
            if b_id:
                self.polygon_by_id[b_id] = entry
            if name:
                self.polygon_by_name[name.lower()] = entry

    def get_provider_info(self):
        """Returns active LLM provider configuration and starter prompts."""
        if os.environ.get("GEMINI_API_KEY"):
            provider = "gemini"
            model = os.environ.get("GEMINI_MODEL", "gemini-2.5-flash")
        elif os.environ.get("OPENAI_API_KEY") or os.environ.get("OLLAMA_BASE_URL"):
            provider = "ollama" if os.environ.get("OLLAMA_BASE_URL") else "openai"
            default_model = "llama3.1" if provider == "ollama" else "gpt-4o-mini"
            model = os.environ.get("LLM_MODEL", default_model)
        else:
            provider = "local_grounded_agent"
            model = "Campus Tool-Router (Offline Ready)"

        return {
            "provider": provider,
            "model": model,
            "routable_buildings": len(self.polygon_by_id),
            "total_buildings": len(self.buildings_db),
            "starter_prompts": [
                "I'm a new CSE admission student — show me the CSE building and a food place",
                "Find an available classroom or lab in C-LITE and take me inside",
                "Route me from Main Building to School of Mechanical Engineering",
                "Where is the nearest building to me right now?",
            ],
        }

    def _is_routable(self, bldg_data):
        b_id = (bldg_data.get("id") or "").strip().lower()
        if b_id in self.polygon_by_id:
            return True
        name = (bldg_data.get("name") or "").strip().lower()
        return name in self.polygon_by_name

    def _get_centroid_latlng(self, bldg_data):
        b_id = (bldg_data.get("id") or "").strip().lower()
        poly = self.polygon_by_id.get(b_id) or self.polygon_by_name.get(
            (bldg_data.get("name") or "").strip().lower()
        )
        if poly and poly.get("centroid"):
            return [poly["centroid"][1], poly["centroid"][0]]
        return None

    def _build_campus_catalog_text(self):
        """Compact grounded summary of all campus buildings for LLM system context."""
        lines = []
        for key, b in self.buildings_db.items():
            routable = "routable" if self._is_routable(b) else "street-view-only (no outdoor map polygon)"
            dept = b.get("dept") or b.get("type", "facility")
            labs = ", ".join(b.get("labs") or [])
            hours = b.get("hours") or ""
            desc = b.get("desc") or ""
            floor_cnt = len(b.get("floors") or [])
            parts = [f"- {key} (id={b.get('id')}, {routable}, dept={dept}, floors={floor_cnt})"]
            if hours:
                parts.append(f"hours={hours}")
            if labs:
                parts.append(f"labs=[{labs}]")
            if desc:
                parts.append(f"desc={desc}")
            lines.append(" | ".join(parts))
        return "\n".join(lines)

    # ---------------------------------------------------------
    # Grounded Agent Tools
    # ---------------------------------------------------------
    def search_campus_places(self, query="", category="", only_available_rooms=False, limit=5):
        """Search buildings, departments, labs, and rooms in campus_buildings.json."""
        raw_q = (query or "").strip().lower()
        tokens = [t for t in re.split(r"[^a-z0-9]+", raw_q) if len(t) >= 2]
        expanded_terms = list(tokens)
        for tok in tokens:
            expanded_terms.extend(DOMAIN_SYNONYMS.get(tok, []))

        scored = []
        for key, b in self.buildings_db.items():
            if category and (b.get("type") or "").lower() != category.lower():
                continue

            searchable = " ".join([
                key,
                b.get("name") or "",
                b.get("id") or "",
                " ".join(b.get("aliases") or []),
                b.get("dept") or "",
                b.get("desc") or "",
                b.get("type") or "",
                b.get("hod") or "",
                " ".join(b.get("labs") or []),
            ]).lower()

            room_matches = []
            available_rooms = []
            for flr in b.get("floors", []):
                for rm in flr.get("rooms", []):
                    rm_name = rm.get("name", "")
                    is_avail = rm.get("status", "").lower() == "available"
                    if is_avail:
                        available_rooms.append({
                            "floor": flr.get("level"),
                            "room": rm_name,
                            "capacity": rm.get("capacity"),
                            "scene_id": rm.get("sceneId", ""),
                        })
                    if any(term in rm_name.lower() for term in expanded_terms):
                        room_matches.append({
                            "floor": flr.get("level"),
                            "floor_index": b.get("floors", []).index(flr),
                            "room": rm_name,
                            "category": rm.get("category", "room"),
                            "status": rm.get("status"),
                            "capacity": rm.get("capacity"),
                            "scene_id": rm.get("sceneId", ""),
                        })

            if only_available_rooms and not available_rooms:
                continue

            score = 0
            if raw_q and (raw_q == key.lower() or raw_q == (b.get("id") or "").lower()):
                score += 20
            for term in expanded_terms:
                if term in key.lower() or term in (b.get("id") or "").lower():
                    score += 8
                elif term in (b.get("dept") or "").lower() or term in (b.get("desc") or "").lower():
                    score += 6
                elif term in searchable:
                    score += 4
            score += len(room_matches) * 6
            if not raw_q and only_available_rooms:
                score += len(available_rooms)

            if score > 0 or not raw_q:
                scored.append((score, key, b, available_rooms, room_matches))

        scored.sort(key=lambda item: item[0], reverse=True)
        results = []
        for score, key, b, avail, rm_matches in scored[:limit]:
            results.append({
                "key": key,
                "id": b.get("id"),
                "name": b.get("name"),
                "type": b.get("type"),
                "dept": b.get("dept"),
                "desc": b.get("desc"),
                "hod": b.get("hod"),
                "students": b.get("students"),
                "faculty": b.get("faculty"),
                "hours": b.get("hours"),
                "labs": b.get("labs") or [],
                "routable": self._is_routable(b),
                "centroid": self._get_centroid_latlng(b),
                "floors_count": len(b.get("floors") or []),
                "available_rooms": avail[:6],
                "matching_rooms": rm_matches[:6],
            })
        return {"count": len(results), "results": results}

    def find_nearest_building(self, lat, lng):
        """Find the closest routable campus building to a [lat, lng] coordinate."""
        query_coord = [float(lng), float(lat)]
        best_name = None
        best_id = None
        best_dist = float("inf")
        best_centroid = None

        for b_id, poly in self.polygon_by_id.items():
            centroid = poly.get("centroid")
            if not centroid:
                continue
            dist = self.haversine_distance_m(query_coord, centroid)
            if dist < best_dist:
                best_dist = dist
                best_name = poly.get("name")
                best_id = b_id
                best_centroid = [centroid[1], centroid[0]]

        matched_db = None
        for key, b in self.buildings_db.items():
            if (b.get("id") or "").lower() == best_id:
                matched_db = b
                break

        return {
            "nearest_building": matched_db.get("name") if matched_db else best_name,
            "building_id": best_id,
            "distance_meters": round(best_dist, 1) if best_name else None,
            "centroid": best_centroid,
        }

    def get_building_indoor_guide(self, building_name, floor_query=""):
        """Return floors, rooms, availability, and 360 Street View scene IDs for a building."""
        target = self._resolve_building_record(building_name)
        if not target:
            return {"error": f"Building '{building_name}' not found."}

        floors_out = []
        fq = (floor_query or "").strip().lower()
        for idx, flr in enumerate(target.get("floors", [])):
            lvl = flr.get("level", "")
            if fq and fq not in lvl.lower() and fq != str(flr.get("level_code", "")).lower():
                continue
            scenes = flr.get("scenes") or {}
            floors_out.append({
                "floor_index": idx,
                "level": lvl,
                "default_scene": flr.get("default_scene") or (next(iter(scenes)) if scenes else None),
                "scenes": [
                    {"scene_id": sk, "title": sv.get("title", sk)}
                    for sk, sv in scenes.items()
                ],
                "rooms": flr.get("rooms", []),
            })

        return {
            "name": target.get("name"),
            "id": target.get("id"),
            "dept": target.get("dept"),
            "labs": target.get("labs") or [],
            "hours": target.get("hours"),
            "routable": self._is_routable(target),
            "floors": floors_out,
        }

    def plan_campus_route(self, stops):
        """
        Compute a single or multi-stop A* pedestrian route across 2+ stops.
        Each stop may be a building name string or [lat, lng] list.
        """
        if not isinstance(stops, list) or len(stops) < 2:
            return {"error": "At least 2 stops (origin and destination) are required."}

        combined_coords = []
        total_dist = 0.0
        legs = []
        resolved_stops = []

        for i in range(len(stops) - 1):
            start_stop = stops[i]
            end_stop = stops[i + 1]
            start_param = [start_stop[1], start_stop[0]] if isinstance(start_stop, list) else str(start_stop)
            end_param = [end_stop[1], end_stop[0]] if isinstance(end_stop, list) else str(end_stop)

            leg_data, err = self.routing_engine.route(start_param, end_param)
            if err:
                return {"error": f"Leg {i + 1} ({start_stop} -> {end_stop}): {err}"}

            coords = leg_data["coordinates"]
            if combined_coords and coords:
                combined_coords.extend(coords[1:])
            else:
                combined_coords.extend(coords)

            total_dist += leg_data["distance_meters"]
            legs.append({
                "from": str(start_stop),
                "to": str(end_stop),
                "distance_meters": leg_data["distance_meters"],
                "walk_time_minutes": leg_data["walk_time_minutes"],
            })

            if i == 0 and coords:
                resolved_stops.append({"name": str(start_stop), "lat": coords[0][0], "lng": coords[0][1]})
            if coords:
                resolved_stops.append({"name": str(end_stop), "lat": coords[-1][0], "lng": coords[-1][1]})

        walk_time = max(1, round(total_dist / (1.3 * 60)))
        instructions = []
        for idx, leg in enumerate(legs):
            if idx == 0:
                instructions.append(f"Start at {leg['from']} and walk {leg['distance_meters']}m (~{leg['walk_time_minutes']} min) to {leg['to']}")
            else:
                instructions.append(f"Continue {leg['distance_meters']}m (~{leg['walk_time_minutes']} min) from {leg['from']} to {leg['to']}")
        instructions.append(f"Arrive at final destination: {legs[-1]['to']}")

        return {
            "status": "success",
            "distance_meters": round(total_dist, 1),
            "walk_time_minutes": walk_time,
            "coordinates": combined_coords,
            "instructions": instructions,
            "legs": legs,
            "stops": resolved_stops,
        }

    def _resolve_building_record(self, query):
        q = (query or "").strip().lower()
        if not q:
            return None
        for key, b in self.buildings_db.items():
            candidates = [key.lower(), (b.get("name") or "").lower(), (b.get("id") or "").lower()] + [
                a.lower() for a in b.get("aliases", [])
            ]
            if q in candidates:
                return b
        for key, b in self.buildings_db.items():
            if q in key.lower() or q in (b.get("name") or "").lower():
                return b
        return None

    # ---------------------------------------------------------
    # Public Chat Entrypoint
    # ---------------------------------------------------------
    def chat(self, message, user_location=None, current_building=None, history=None):
        """Process a user request using LLM tool-calling or offline grounded fallback."""
        msg = (message or "").strip()
        if not msg:
            return {"status": "error", "message": "Message is required."}

        ui_actions = []
        quick_actions = []

        if os.environ.get("GEMINI_API_KEY"):
            try:
                reply, mode = self._run_gemini_loop(msg, user_location, current_building, history or [], ui_actions, quick_actions)
                return self._format_response(reply, mode, ui_actions, quick_actions)
            except Exception:
                pass

        if os.environ.get("OPENAI_API_KEY") or os.environ.get("OLLAMA_BASE_URL"):
            try:
                reply, mode = self._run_openai_loop(msg, user_location, current_building, history or [], ui_actions, quick_actions)
                return self._format_response(reply, mode, ui_actions, quick_actions)
            except Exception:
                pass

        reply = self._run_local_grounded_agent(msg, user_location, current_building, ui_actions, quick_actions)
        return self._format_response(reply, "local_grounded_agent", ui_actions, quick_actions)

    def _format_response(self, reply, mode, actions, quick_actions):
        safe_actions = [a for a in actions if isinstance(a, dict) and a.get("type") in ALLOWED_UI_ACTIONS]
        safe_quick = [
            qa for qa in quick_actions
            if isinstance(qa, dict) and isinstance(qa.get("action"), dict)
            and qa["action"].get("type") in ALLOWED_UI_ACTIONS
        ]
        return {
            "status": "success",
            "mode": mode,
            "reply": reply,
            "actions": safe_actions,
            "quick_actions": safe_quick,
        }

    # ---------------------------------------------------------
    # Tool Dispatcher (Shared by LLM Loops)
    # ---------------------------------------------------------
    def _execute_tool(self, name, args, ui_actions, quick_actions):
        if not isinstance(args, dict):
            return {"error": "Tool arguments must be a JSON object."}
        if name == "search_campus_places":
            try:
                limit = max(1, min(10, int(args.get("limit", 5))))
            except (TypeError, ValueError):
                return {"error": "Invalid 'limit' parameter."}
            return self.search_campus_places(
                query=str(args.get("query", ""))[:120],
                category=str(args.get("category", ""))[:40],
                only_available_rooms=bool(args.get("only_available_rooms", False)),
                limit=limit,
            )
        if name == "find_nearest_building":
            try:
                lat = float(args["lat"])
                lng = float(args["lng"])
            except (KeyError, TypeError, ValueError):
                return {"error": "Valid numeric 'lat' and 'lng' are required."}
            if not (-90.0 <= lat <= 90.0 and -180.0 <= lng <= 180.0) or math.isnan(lat) or math.isnan(lng):
                return {"error": "Coordinates out of valid latitude/longitude range."}
            res = self.find_nearest_building(lat, lng)
            if res.get("nearest_building"):
                ui_actions.append({"type": "open_building", "building_name": res["nearest_building"]})
            return res
        if name == "get_building_indoor_guide":
            b_name = str(args.get("building_name", "")).strip()
            if not b_name:
                return {"error": "Parameter 'building_name' is required."}
            return self.get_building_indoor_guide(b_name, str(args.get("floor_query", "")))
        if name == "plan_campus_route":
            stops = args.get("stops", [])
            if not isinstance(stops, list) or len(stops) < 2 or len(stops) > 8:
                return {"error": "'stops' must be a list of 2 to 8 stop names."}
            res = self.plan_campus_route(stops)
            if res.get("status") == "success":
                ui_actions.append({
                    "type": "draw_route",
                    "coordinates": res["coordinates"],
                    "distance_meters": res["distance_meters"],
                    "walk_time_minutes": res["walk_time_minutes"],
                    "instructions": res["instructions"],
                    "stops": res["stops"],
                    "origin": res["legs"][0]["from"],
                    "destination": res["legs"][-1]["to"],
                })
                quick_actions.append({"label": "📍 Start Live Nav", "action": {"type": "start_live_nav"}})
                quick_actions.append({"label": "🎮 Test Walk", "action": {"type": "start_test_walk"}})
            return res
        if name == "trigger_street_view":
            bldg = self._resolve_building_record(str(args.get("building_name", "")))
            if not bldg:
                return {"error": f"Building '{args.get('building_name', '')}' not found."}
            floors = bldg.get("floors") or []
            try:
                floor_idx = int(args.get("floor_index", 0))
            except (TypeError, ValueError):
                return {"error": "Invalid 'floor_index' parameter."}
            if floor_idx < 0 or (floors and floor_idx >= len(floors)):
                floor_idx = 0
            scene_id = str(args.get("scene_id", ""))
            act = {
                "type": "launch_streetview",
                "building_name": bldg["name"],
                "floor_index": floor_idx,
                "scene_id": scene_id,
            }
            if args.get("auto_open", False):
                ui_actions.append(act)
            quick_actions.append({"label": f"🚶 Inside {bldg['name']} (360°)", "action": act})
            if bldg.get("video_walk"):
                quick_actions.append({
                    "label": f"🎬 Video Walk: {bldg['name']}",
                    "action": {
                        "type": "launch_video_walk",
                        "building_name": bldg["name"],
                        "floor_index": floor_idx,
                    },
                })
            return {"status": "ready", "building": bldg["name"], "floor_index": floor_idx, "scene_id": scene_id}
        return {"error": f"Unknown tool: {name}"}

    def _system_prompt(self, user_location, current_building):
        loc_text = f"[{user_location[0]}, {user_location[1]}]" if user_location else "unknown (default campus entry: BVB College BRT Station or Main Building)"
        curr_text = current_building or "none selected"
        return (
            "You are the CampusMap Live Campus Navigator for KLE Technological University (BVB Campus).\n"
            "You help students, visitors, and new admissions navigate campus buildings, labs, classrooms, food courts, and 360° Street View.\n"
            "ALWAYS use your tools before stating routes, distances, walk times, room availability, or building facts.\n"
            "For multi-stop requests (e.g., CSE building and food place), explain each building's highlights (department, labs, hours) and call `plan_campus_route` so the map draws the route, plus `trigger_street_view` so the user can step inside.\n"
            "If a building is marked street-view-only (no outdoor map polygon), be honest that it cannot be routed on the outdoor map yet, but offer its indoor info and 360° Street View.\n"
            f"User GPS: {loc_text} | Currently viewed building: {curr_text}\n\n"
            f"Campus Directory:\n{self._build_campus_catalog_text()}"
        )

    def _tool_schemas_openai(self):
        return [
            {
                "type": "function",
                "function": {
                    "name": "search_campus_places",
                    "description": "Search campus buildings, departments, labs, food courts, and available rooms.",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "query": {"type": "string", "description": "Search terms like 'cse', 'food', 'robotics', 'library'"},
                            "category": {"type": "string", "description": "Optional type: academic, facility, hostel"},
                            "only_available_rooms": {"type": "boolean"},
                            "limit": {"type": "integer"},
                        },
                    },
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "find_nearest_building",
                    "description": "Find the closest routable building to latitude/longitude coordinates.",
                    "parameters": {
                        "type": "object",
                        "properties": {"lat": {"type": "number"}, "lng": {"type": "number"}},
                        "required": ["lat", "lng"],
                    },
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "get_building_indoor_guide",
                    "description": "Get floor levels, rooms, availability statuses, and 360 scene IDs for a building.",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "building_name": {"type": "string"},
                            "floor_query": {"type": "string"},
                        },
                        "required": ["building_name"],
                    },
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "plan_campus_route",
                    "description": "Plan a single or multi-stop A* pedestrian route on campus and draw it on the map.",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "stops": {
                                "type": "array",
                                "items": {"type": "string"},
                                "description": "Ordered list of 2+ building names, e.g. ['Main Building', 'C-LITE', 'The Hub']",
                            }
                        },
                        "required": ["stops"],
                    },
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "trigger_street_view",
                    "description": "Prepare or open 360 indoor Street View for a building floor or room scene.",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "building_name": {"type": "string"},
                            "floor_index": {"type": "integer"},
                            "scene_id": {"type": "string"},
                            "auto_open": {"type": "boolean"},
                        },
                        "required": ["building_name"],
                    },
                },
            },
        ]

    def _post_json(self, url, payload, headers):
        req = urllib.request.Request(
            url,
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json", **headers},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=25) as resp:
            return json.loads(resp.read().decode("utf-8"))

    def _run_gemini_loop(self, msg, user_location, current_building, history, ui_actions, quick_actions):
        api_key = os.environ["GEMINI_API_KEY"]
        model = os.environ.get("GEMINI_MODEL", "gemini-2.5-flash")
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={api_key}"

        func_decls = [t["function"] for t in self._tool_schemas_openai()]
        contents = []
        for turn in history[-6:]:
            role = "model" if turn.get("role") == "assistant" else "user"
            contents.append({"role": role, "parts": [{"text": str(turn.get("content", ""))}]})
        contents.append({"role": "user", "parts": [{"text": msg}]})

        for _ in range(5):
            resp = self._post_json(
                url,
                {
                    "systemInstruction": {"parts": [{"text": self._system_prompt(user_location, current_building)}]},
                    "contents": contents,
                    "tools": [{"functionDeclarations": func_decls}],
                },
                {},
            )
            candidate = (resp.get("candidates") or [{}])[0]
            content = candidate.get("content") or {}
            parts = content.get("parts") or []
            contents.append({"role": "model", "parts": parts})

            fn_calls = [p["functionCall"] for p in parts if "functionCall" in p]
            if not fn_calls:
                text = "\n".join(p.get("text", "") for p in parts if "text" in p).strip()
                return text or "Done.", f"gemini:{model}"

            fn_responses = []
            for fc in fn_calls:
                result = self._execute_tool(fc["name"], fc.get("args") or {}, ui_actions, quick_actions)
                fn_responses.append({
                    "functionResponse": {
                        "name": fc["name"],
                        "response": {"result": result},
                    }
                })
            contents.append({"role": "user", "parts": fn_responses})

        return "I have prepared your route and campus guide on the map.", f"gemini:{model}"

    def _run_openai_loop(self, msg, user_location, current_building, history, ui_actions, quick_actions):
        base_url = (os.environ.get("OLLAMA_BASE_URL") or os.environ.get("OPENAI_BASE_URL") or "https://api.openai.com/v1").rstrip("/")
        api_key = os.environ.get("OPENAI_API_KEY", "ollama")
        provider = "ollama" if os.environ.get("OLLAMA_BASE_URL") else "openai"
        model = os.environ.get("LLM_MODEL", "llama3.1" if provider == "ollama" else "gpt-4o-mini")

        messages = [{"role": "system", "content": self._system_prompt(user_location, current_building)}]
        for turn in history[-6:]:
            messages.append({"role": turn.get("role", "user"), "content": str(turn.get("content", ""))})
        messages.append({"role": "user", "content": msg})

        for _ in range(5):
            resp = self._post_json(
                f"{base_url}/chat/completions",
                {"model": model, "messages": messages, "tools": self._tool_schemas_openai()},
                {"Authorization": f"Bearer {api_key}"},
            )
            choice_msg = resp["choices"][0]["message"]
            messages.append(choice_msg)

            tool_calls = choice_msg.get("tool_calls") or []
            if not tool_calls:
                return (choice_msg.get("content") or "Done.").strip(), f"{provider}:{model}"

            for tc in tool_calls:
                fn_name = tc["function"]["name"]
                fn_args = json.loads(tc["function"].get("arguments") or "{}")
                result = self._execute_tool(fn_name, fn_args, ui_actions, quick_actions)
                messages.append({
                    "role": "tool",
                    "tool_call_id": tc["id"],
                    "content": json.dumps(result),
                })

        return "I have prepared your route and campus guide on the map.", f"{provider}:{model}"

    # ---------------------------------------------------------
    # Deterministic Local Grounded Agent Fallback
    # ---------------------------------------------------------
    def _extract_explicit_from_to(self, msg_lower):
        m = re.search(r"from\s+(.+?)\s+to\s+(.+?)(?:\s+and\s+|$|[?.!])", msg_lower)
        if not m:
            return None
        origin = self._resolve_building_record(m.group(1).strip())
        dest = self._resolve_building_record(m.group(2).strip())
        if origin and dest:
            return origin["name"], dest["name"]
        return None

    def _find_mentioned_buildings(self, msg_lower):
        """Detect explicit building names/aliases or semantic campus targets in order of mention."""
        found = []
        seen_ids = set()

        # 1. Match explicit building names/aliases sorted longest-first to avoid partial shadows
        candidates = []
        for key, b in self.buildings_db.items():
            terms = [key, b.get("name") or ""] + list(b.get("aliases") or [])
            for term in terms:
                t = term.strip().lower()
                if len(t) >= 3:
                    candidates.append((len(t), t, b))
        candidates.sort(key=lambda x: x[0], reverse=True)

        matches_with_pos = []
        for _, term, b in candidates:
            m = re.search(rf"\b{re.escape(term)}\b", msg_lower)
            if m and b["id"] not in seen_ids:
                seen_ids.add(b["id"])
                matches_with_pos.append((m.start(), b))

        # 2. Match semantic domain intents (e.g., "cse", "food", "library", "admission")
        intent_probes = [
            (["cse", "computer science", "coding"], "cse"),
            (["food", "canteen", "eat", "hungry", "lunch", "snacks", "cafe"], "food"),
            (["first year", "fresher", "freshman", "lecture hall"], "first year"),
            (["admin", "admission office", "administration", "office", "fees"], "admin"),
            (["mech", "mechanical", "robotics"], "robotics"),
            (["ece", "eee", "electronics", "electrical"], "ece"),
            (["biotech"], "biotech"),
            (["library", "books", "study"], "library"),
            (["startup", "sandbox", "incubation"], "startup"),
            (["hostel"], "hostel"),
            (["gym", "sports", "cricket"], "sports"),
            (["brt", "bus", "gate"], "brt"),
        ]
        for keywords, probe_query in intent_probes:
            for kw in keywords:
                m = re.search(rf"\b{re.escape(kw)}\b", msg_lower)
                if m:
                    res = self.search_campus_places(query=probe_query, limit=1)["results"]
                    if res:
                        b = self.buildings_db.get(res[0]["key"]) or self._resolve_building_record(res[0]["name"])
                        if b and b["id"] not in seen_ids:
                            seen_ids.add(b["id"])
                            matches_with_pos.append((m.start(), b))
                    break

        matches_with_pos.sort(key=lambda x: x[0])
        for _, b in matches_with_pos:
            found.append(b)
        return found

    def _find_matching_rooms(self, msg_lower):
        """Find specific rooms, labs, or faculty cabins mentioned in a user query."""
        stop_words = {
            "where", "is", "the", "in", "on", "at", "to", "for", "of", "and", "or", "can",
            "you", "show", "me", "take", "go", "find", "room", "lab", "laboratory", "building",
            "floor", "cabin", "office", "please", "want", "see", "visit", "which", "how"
        }
        tokens = [t for t in re.split(r"[^a-z0-9]+", msg_lower) if len(t) >= 2 and t not in stop_words]
        if not tokens:
            return []

        matches = []
        for _key, b in self.buildings_db.items():
            for f_idx, flr in enumerate(b.get("floors", [])):
                for rm in flr.get("rooms", []):
                    rm_name = (rm.get("name") or "").strip()
                    rm_low = rm_name.lower()
                    if not rm_low:
                        continue
                    if rm_low in msg_lower:
                        score = 100 + len(rm_low)
                    else:
                        rm_tokens = set(re.split(r"[^a-z0-9]+", rm_low))
                        overlap = sum(1 for t in tokens if t in rm_tokens or (len(t) >= 3 and t in rm_low))
                        if overlap == 0:
                            continue
                        # Require at least 2 matching tokens unless a distinctive token (>=4 chars or digits) matched
                        has_distinct = any((len(t) >= 4 or any(ch.isdigit() for ch in t)) and t in rm_low for t in tokens)
                        if overlap < 2 and not has_distinct:
                            continue
                        score = overlap * 10
                    matches.append({
                        "score": score,
                        "building": b,
                        "building_name": b.get("name"),
                        "floor_index": f_idx,
                        "floor_level": flr.get("level"),
                        "room_name": rm_name,
                        "category": rm.get("category", "room"),
                        "scene_id": rm.get("sceneId", ""),
                        "video_clip": rm.get("video_clip", ""),
                        "video_time": rm.get("video_time", 0),
                        "has_video_walk": bool(b.get("video_walk")),
                    })
        matches.sort(key=lambda x: x["score"], reverse=True)
        return matches

    def _run_local_grounded_agent(self, msg, user_location, current_building, ui_actions, quick_actions):
        msg_lower = msg.lower()

        # Case 1: Nearest building query
        if "nearest" in msg_lower or "closest" in msg_lower or "where am i" in msg_lower:
            lat, lng = (user_location[0], user_location[1]) if user_location else (15.3689, 75.1214)
            nearest = self.find_nearest_building(lat, lng)
            loc_label = "your GPS position" if user_location else "the current map center"
            if nearest.get("nearest_building"):
                bldg = self._resolve_building_record(nearest["nearest_building"])
                ui_actions.append({"type": "open_building", "building_name": nearest["nearest_building"]})
                if nearest.get("centroid"):
                    ui_actions.append({"type": "pan_to", "lat": nearest["centroid"][0], "lng": nearest["centroid"][1], "zoom": 18})
                if bldg and bldg.get("floors"):
                    quick_actions.append({
                        "label": f"🚶 Inside {bldg['name']} (360°)",
                        "action": {"type": "launch_streetview", "building_name": bldg["name"], "floor_index": 0},
                    })
                return (
                    f"The closest building to {loc_label} is **{nearest['nearest_building']}** "
                    f"(~{nearest['distance_meters']} m away). I've centered the map and opened its details for you."
                )

        # Case 2: Explicit "from X to Y"
        explicit_pair = self._extract_explicit_from_to(msg_lower)
        if explicit_pair:
            origin_name, dest_name = explicit_pair
            route_res = self._execute_tool("plan_campus_route", {"stops": [origin_name, dest_name]}, ui_actions, quick_actions)
            if route_res.get("error"):
                return f"I couldn't compute that route: {route_res['error']}"
            dest_bldg = self._resolve_building_record(dest_name)
            if dest_bldg:
                ui_actions.append({"type": "open_building", "building_name": dest_bldg["name"]})
                if dest_bldg.get("video_walk"):
                    quick_actions.append({
                        "label": f"🎬 Video Walk: {dest_bldg['name']}",
                        "action": {"type": "launch_video_walk", "building_name": dest_bldg["name"], "floor_index": 0},
                    })
                if dest_bldg.get("floors"):
                    quick_actions.append({
                        "label": f"🚶 Step Inside {dest_bldg['name']} (360°)",
                        "action": {"type": "launch_streetview", "building_name": dest_bldg["name"], "floor_index": 0},
                    })
            return self._compose_tour_summary([dest_bldg] if dest_bldg else [], route_res, origin_name, is_new_student=False)

        # Case 3: Available rooms query
        if "available" in msg_lower and ("room" in msg_lower or "class" in msg_lower or "lab" in msg_lower):
            mentioned = self._find_mentioned_buildings(msg_lower)
            target_query = mentioned[0]["name"] if mentioned else ""
            res = self.search_campus_places(query=target_query, only_available_rooms=True, limit=3)["results"]
            if not res:
                return "I couldn't find any currently available rooms matching that query."
            lines = ["Here are currently **Available** rooms on campus:"]
            for item in res:
                rm_list = ", ".join(f"{r['room']} ({r['floor']}, cap {r['capacity']})" for r in item["available_rooms"][:4])
                lines.append(f"• **{item['name']}**: {rm_list}")
                first_rm = item["available_rooms"][0]
                if first_rm.get("scene_id"):
                    quick_actions.append({
                        "label": f"🚶 View {first_rm['room']} (360°)",
                        "action": {"type": "launch_streetview", "building_name": item["name"], "floor_index": 0, "scene_id": first_rm["scene_id"]},
                    })
            first_b = res[0]
            ui_actions.append({"type": "open_building", "building_name": first_b["name"]})
            return "\n".join(lines)

        # Case 4: Multi-stop / single-target navigation or tour (e.g., new admission student -> CSE + Food, or specific room/cabin)
        targets = self._find_mentioned_buildings(msg_lower)
        matched_rooms = self._find_matching_rooms(msg_lower)
        is_new_student = any(w in msg_lower for w in ["new", "admission", "fresher", "freshman", "tour", "visit"])
        wants_inside = any(w in msg_lower for w in ["inside", "street view", "360", "panorama", "enter"])
        wants_video = any(w in msg_lower for w in ["video", "walkthrough", "tour video"])
        wants_walk_start = any(w in msg_lower for w in ["start walk", "test walk", "simulate"])

        # Add host buildings from specific room/cabin/lab matches
        seen_target_ids = {b["id"] for b in targets if b}
        for rm_m in matched_rooms[:3]:
            b = rm_m["building"]
            if b["id"] not in seen_target_ids:
                targets.append(b)
                seen_target_ids.add(b["id"])

        if not targets:
            res = self.search_campus_places(query=msg, limit=3)["results"]
            targets = [self._resolve_building_record(r["name"]) for r in res if self._resolve_building_record(r["name"])]

        if not targets:
            return (
                "Welcome to **KLE Tech Campus (CampusMap)**! Ask me to:\n"
                "• Plan a tour (e.g., *\"I'm a new CSE student, show me the CSE building and a food place\"*)\n"
                "• Route between any two buildings (e.g., *\"Route from Main Building to Mechanical\"*)\n"
                "• Find available classrooms/labs or jump into 360° indoor Street View."
            )

        routable_targets = [b for b in targets if self._is_routable(b)]
        unroutable_targets = [b for b in targets if not self._is_routable(b)]

        # Pick a sensible origin when not explicitly given
        origin_label = None
        if user_location:
            nearest = self.find_nearest_building(user_location[0], user_location[1])
            origin_label = nearest.get("nearest_building")
        elif current_building and self._is_routable(self._resolve_building_record(current_building) or {}):
            if not routable_targets or current_building.lower() != routable_targets[0]["name"].lower():
                origin_label = current_building

        if not origin_label:
            # Default campus entry point for new students/visitors
            origin_label = "BVB College BRT Station" if is_new_student else "Main Building"
            if routable_targets and routable_targets[0]["name"] == origin_label:
                origin_label = "Main Building" if origin_label != "Main Building" else "BVB College BRT Station"

        route_res = None
        if routable_targets:
            stops = [origin_label] + [b["name"] for b in routable_targets]
            if len(stops) >= 2 and stops[0] != stops[1]:
                route_res = self._execute_tool("plan_campus_route", {"stops": stops}, ui_actions, quick_actions)

        primary = targets[0]
        ui_actions.append({"type": "open_building", "building_name": primary["name"]})

        for rm_m in matched_rooms[:2]:
            quick_actions.append({
                "label": f"🚶 View {rm_m['floor_level']}: {rm_m['room_name']}",
                "action": {
                    "type": "launch_streetview",
                    "building_name": rm_m["building_name"],
                    "floor_index": rm_m["floor_index"],
                    "scene_id": rm_m["scene_id"],
                },
            })
            if rm_m.get("has_video_walk"):
                quick_actions.append({
                    "label": f"🎬 Walk to {rm_m['room_name']} (Video)",
                    "action": {
                        "type": "launch_video_walk",
                        "building_name": rm_m["building_name"],
                        "floor_index": rm_m["floor_index"],
                        "video_clip": rm_m.get("video_clip", ""),
                        "video_time": rm_m.get("video_time", 0),
                    },
                })

        for b in targets[:3]:
            if b.get("video_walk"):
                quick_actions.append({
                    "label": f"🎬 Video Walk: {b['name']}",
                    "action": {
                        "type": "launch_video_walk",
                        "building_name": b["name"],
                        "floor_index": 0,
                    },
                })
            if b.get("floors"):
                quick_actions.append({
                    "label": f"🚶 Inside {b['name']} (Walk View)",
                    "action": {
                        "type": "launch_streetview",
                        "building_name": b["name"],
                        "floor_index": 0,
                        "scene_id": b["floors"][0].get("default_scene", ""),
                    },
                })

        if wants_video and primary.get("video_walk"):
            top_rm = matched_rooms[0] if matched_rooms and matched_rooms[0].get("has_video_walk") else None
            ui_actions.append({
                "type": "launch_video_walk",
                "building_name": top_rm["building_name"] if top_rm else primary["name"],
                "floor_index": top_rm["floor_index"] if top_rm else 0,
                "video_clip": top_rm.get("video_clip", "") if top_rm else "",
                "video_time": top_rm.get("video_time", 0) if top_rm else 0,
            })
        elif wants_inside and primary.get("floors"):
            top_rm = matched_rooms[0] if matched_rooms else None
            ui_actions.append({
                "type": "launch_streetview",
                "building_name": top_rm["building_name"] if top_rm else primary["name"],
                "floor_index": top_rm["floor_index"] if top_rm else 0,
                "scene_id": top_rm["scene_id"] if top_rm else primary["floors"][0].get("default_scene", ""),
            })
        if wants_walk_start and route_res and route_res.get("status") == "success":
            ui_actions.append({"type": "start_test_walk"})

        summary = self._compose_tour_summary(targets, route_res, origin_label, is_new_student=is_new_student, matched_rooms=matched_rooms)
        if unroutable_targets:
            names = ", ".join(b["name"] for b in unroutable_targets)
            summary += (
                f"\n\n*Note:* **{names}** currently doesn't have an outdoor map polygon in `campus_data.json`, "
                "so I didn't draw an outdoor path to it—but you can still explore its indoor 360° Street View using the button below."
            )
        return summary

    def _compose_tour_summary(self, targets, route_res, origin_label, is_new_student=False, matched_rooms=None):
        lines = []
        if matched_rooms:
            top = matched_rooms[0]
            lines.append(
                f"📍 **{top['room_name']}** is located in **{top['building_name']}** on the **{top['floor_level']}**."
            )
            if len(matched_rooms) > 1:
                others = ", ".join(f"{r['room_name']} ({r['floor_level']})" for r in matched_rooms[1:4])
                lines.append(f"• Related spaces found: {others}")
        if is_new_student:
            lines.append(f"Welcome to **KLE Tech**! Starting from **{origin_label}**, here is your guided campus walk:")
        elif route_res and route_res.get("status") == "success":
            lines.append(f"I've mapped your walking route starting from **{origin_label}**:")

        for idx, b in enumerate(targets, start=1):
            if not b:
                continue
            details = []
            if b.get("dept"):
                details.append(f"Department: {b['dept']}")
            if b.get("desc"):
                details.append(b["desc"])
            if b.get("hod"):
                details.append(f"HOD: {b['hod']}")
            if b.get("labs"):
                details.append("Key labs: " + ", ".join(b["labs"][:4]))
            if b.get("hours"):
                details.append(f"Hours: {b['hours']}")

            total_rooms = sum(len(flr.get("rooms", [])) for flr in b.get("floors", []))
            avail_cnt = sum(
                1 for flr in b.get("floors", []) for rm in flr.get("rooms", [])
                if (rm.get("status") or "").lower() == "available"
            )
            if avail_cnt:
                details.append(f"{avail_cnt} rooms marked Available across {len(b.get('floors', []))} floor(s)")
            elif total_rooms:
                details.append(f"{total_rooms} rooms/labs mapped across {len(b.get('floors', []))} floor(s)")

            prefix = f"{idx}. **{b['name']}**" if len(targets) > 1 else f"**{b['name']}**"
            lines.append(f"{prefix} — " + " • ".join(details) if details else prefix)

        if route_res and route_res.get("status") == "success":
            legs_txt = " → ".join(
                f"{leg['from']} to {leg['to']} ({leg['distance_meters']}m, ~{leg['walk_time_minutes']} min)"
                for leg in route_res.get("legs", [])
            )
            lines.append(
                f"\n**Route Summary:** {route_res['distance_meters']} m total (~{route_res['walk_time_minutes']} min walk)\n"
                f"• Path: {legs_txt}\n"
                "Use **Start Live Nav** for GPS guidance or **Test Walk** to preview the walk on the map, or click a **360°** button below to step inside!"
            )

        return "\n".join(lines)
