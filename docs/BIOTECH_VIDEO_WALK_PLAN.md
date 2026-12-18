# Biotechnology Branching Video Navigation — Implementation Plan

> **Target Project:** CampusMap (`KLE Tech 3D Smart Campus Navigator`)  
> **Target Building:** `Department of Biotechnology` (`id: "biotech"`)  
> **Purpose:** Complete step-by-step blueprint to implement smooth, Google Maps-style branching video walkthroughs across Ground Floor and First Floor using the 6 recorded clips on your video PC.

---

## 1. Recorded Video Graph (Hub-and-Spoke Topology)

Your 6 recorded clips form a **directed branching graph** with two main decision hubs (**Ground Corridor Hub** and **First Floor Landing Hub**):

```text
[1. g_entry.mp4]
  Building Exterior ──> Main Entrance ──> [Ground Corridor Hub]
                                               │
             ┌─────────────────────────────────┼─────────────────────────────────┐
             ▼                                 ▼                                 ▼
[2. g_left_wing.mp4]                [3. g_right_wing.mp4]             [4. g_to_f1_stairs.mp4]
  Ground Left Wing Complete           Ground Right Wing                 Step Up Staircase
  (Aud / Office / HOD / Lib /         (Labs / Classrooms /                     │
   Wing Rooms)                         Prajna Bioscience)                      ▼
                                                                     [First Floor Hub]
                                                                               │
                                                             ┌─────────────────┴─────────────────┐
                                                             ▼                                   ▼
                                                   [5. f1_left_wing.mp4]               [6. f1_right_wing.mp4]
                                                     First Floor Left Wing               First Floor Right Wing
                                                     (Dr PM Patil Cabin /                (Research Labs 1 & 2 /
                                                      Director / Staff)                   Applied Physics Lab)
```

### Target Directory & Naming Convention
Store processed videos under:
```text
static/streetview/biotech/videos/
├── g_entry.mp4
├── g_left_wing.mp4
├── g_right_wing.mp4
├── g_to_f1_stairs.mp4
├── f1_left_wing.mp4
└── f1_right_wing.mp4
```

---

## 2. Step 1 — Video Preprocessing (Run on the PC Storing the Videos)

Raw phone `1080p60` videos are typically `50–150 MB` each (slow to seek in browsers and risky for GitHub's `100 MB` file limit). Transcode them with **`ffmpeg`** using dense keyframes (`-g 12`) so stepping/pausing at room doors is instant:

### Single-File Command
```bash
ffmpeg -i raw_clip.mp4 -vf "scale=1280:-2" -c:v libx264 -preset fast -crf 24 -g 12 -keyint_min 12 -movflags +faststart -an output.mp4
```
- `scale=1280:-2`: Crisp `720p` landscape (`~5–15 MB` per clip). Use `1920:-2` only if small enough (`< 25 MB`).
- `-g 12 -keyint_min 12`: Keyframe every `0.2–0.4 s` for instant forward/backward timestamp jumps.
- `-movflags +faststart`: Places MP4 `moov` atom at file start so streaming begins immediately.
- `-an`: Strips background crowd audio.

### Batch Script (Linux / Git Bash)
```bash
mkdir -p static/streetview/biotech/videos
for f in raw_videos/*.mp4; do
  name=$(basename "$f")
  ffmpeg -i "$f" -vf "scale=1280:-2" -c:v libx264 -preset fast -crf 24 -g 12 -keyint_min 12 -movflags +faststart -an "static/streetview/biotech/videos/$name"
done
```

### Optional: Smooth `60 fps` Reverse Clips (`_rev.mp4`)
Browsers cannot reliably play HTML5 `<video>` at negative `playbackRate` (`-1`). If you want silky `60 fps` backward walking when clicking **⬅ Step Back** (instead of stepped keyframe rewinding), generate reversed clips:
```bash
ffmpeg -i g_left_wing.mp4 -vf reverse -c:v libx264 -preset fast -crf 24 -g 12 -movflags +faststart -an g_left_wing_rev.mp4
```

---

## 3. Step 2 — Data Schema in `campus_buildings.json`

Add a `video_walk` block inside `Department of Biotechnology` in `campus_buildings.json` and link each of the `25` existing rooms (`16` Ground Floor + `9` First Floor) to its clip and timestamp:

```json
"video_walk": {
  "default_node": "g_exterior",
  "nodes": {
    "g_exterior": {
      "label": "Building Exterior",
      "floor": "Ground Floor",
      "clip": "g_entry",
      "time": 0.0
    },
    "g_hub": {
      "label": "Ground Floor Main Corridor Hub",
      "floor": "Ground Floor",
      "clip": "g_entry",
      "time": 12.0,
      "branches": [
        { "label": "↰ Walk Left Wing", "clip": "g_left_wing", "to": "g_left_end" },
        { "label": "↱ Walk Right Wing", "clip": "g_right_wing", "to": "g_right_end" },
        { "label": "🔼 Step Up to First Floor", "clip": "g_to_f1_stairs", "to": "f1_hub" },
        { "label": "⬅ Back to Entrance / Outside", "reverse_from_clip": "g_entry", "to": "g_exterior" }
      ]
    },
    "g_left_end": {
      "label": "Ground Left Wing End",
      "floor": "Ground Floor",
      "branches": [
        { "label": "↩ Return to Corridor Hub", "jump_node": "g_hub" }
      ]
    },
    "g_right_end": {
      "label": "Ground Right Wing End",
      "floor": "Ground Floor",
      "branches": [
        { "label": "↩ Return to Corridor Hub", "jump_node": "g_hub" }
      ]
    },
    "f1_hub": {
      "label": "First Floor Landing Hub",
      "floor": "First Floor",
      "clip": "g_to_f1_stairs",
      "time": 15.0,
      "branches": [
        { "label": "↰ Walk Floor 1 Left Wing", "clip": "f1_left_wing", "to": "f1_left_end" },
        { "label": "↱ Walk Floor 1 Right Wing", "clip": "f1_right_wing", "to": "f1_right_end" },
        { "label": "🔽 Go Down to Ground Floor", "jump_node": "g_hub" }
      ]
    },
    "f1_left_end": {
      "label": "First Floor Left Wing End",
      "floor": "First Floor",
      "branches": [
        { "label": "↩ Return to First Floor Hub", "jump_node": "f1_hub" }
      ]
    },
    "f1_right_end": {
      "label": "First Floor Right Wing End",
      "floor": "First Floor",
      "branches": [
        { "label": "↩ Return to First Floor Hub", "jump_node": "f1_hub" }
      ]
    }
  },
  "clips": {
    "g_entry": {
      "title": "Outside → Main Entrance → Main Corridor",
      "src": "/static/streetview/biotech/videos/g_entry.mp4",
      "from_node": "g_exterior",
      "to_node": "g_hub",
      "stops": [
        { "time": 0.0, "label": "Building Exterior" },
        { "time": 5.0, "label": "Main Entrance & Portico" },
        { "time": 12.0, "label": "Main Corridor Hub" }
      ]
    },
    "g_left_wing": {
      "title": "Ground Floor Left Wing",
      "src": "/static/streetview/biotech/videos/g_left_wing.mp4",
      "from_node": "g_hub",
      "to_node": "g_left_end",
      "stops": [
        { "time": 0.0, "label": "Corridor Hub (Left)" }
      ]
    },
    "g_right_wing": {
      "title": "Ground Floor Right Wing",
      "src": "/static/streetview/biotech/videos/g_right_wing.mp4",
      "from_node": "g_hub",
      "to_node": "g_right_end",
      "stops": [
        { "time": 0.0, "label": "Corridor Hub (Right)" }
      ]
    },
    "g_to_f1_stairs": {
      "title": "Stairs to First Floor",
      "src": "/static/streetview/biotech/videos/g_to_f1_stairs.mp4",
      "from_node": "g_hub",
      "to_node": "f1_hub",
      "stops": [
        { "time": 0.0, "label": "Staircase Base" },
        { "time": 15.0, "label": "First Floor Landing" }
      ]
    },
    "f1_left_wing": {
      "title": "First Floor Left Wing",
      "src": "/static/streetview/biotech/videos/f1_left_wing.mp4",
      "from_node": "f1_hub",
      "to_node": "f1_left_end",
      "stops": [
        { "time": 0.0, "label": "First Floor Left Start" }
      ]
    },
    "f1_right_wing": {
      "title": "First Floor Right Wing",
      "src": "/static/streetview/biotech/videos/f1_right_wing.mp4",
      "from_node": "f1_hub",
      "to_node": "f1_right_end",
      "stops": [
        { "time": 0.0, "label": "First Floor Right Start" }
      ]
    }
  }
}
```

### Room-to-Video Linking (Example)
Add `"video_clip"` and `"video_time"` to each room entry in `floors[].rooms[]` so clicking any room/lab/cabin chip jumps straight to that point in the video:
```json
{ "name": "Dr PM Patil Cabin", "category": "cabin", "sceneId": "entrance", "video_clip": "f1_left_wing", "video_time": 8.5 }
```

---

## 4. Step 3 — Backend Updates (`app.py`)

1. **HTTP Range Streaming:** Flask's `send_from_directory` in `/static/<path:filename>` already supports HTTP `206 Partial Content` byte-range requests needed for `<video>` scrubbing. Verify `Range` headers work cleanly when testing.
2. **Optional Video Upload Support (`upload_building_image`):**
   - Separate `ALLOWED_IMAGE_EXTENSIONS = {'png', 'jpg', 'jpeg', 'webp', 'gif'}` and `ALLOWED_VIDEO_EXTENSIONS = {'mp4', 'webm'}`.
   - Add video magic-byte validation:
     - `mp4`: `b'ftyp'` at bytes `4:8`
     - `webm`: header starts with `b'\x1a\x45\xdf\xa3'`
   - Set a larger video cap (e.g., `80 MB`) if uploading videos through the UI instead of copying them directly into `static/streetview/biotech/videos/`.

---

## 5. Step 4 — Frontend Video Walk Player (`index.html`)

Inside `#gmaps-streetview-wrapper`, add a third viewing layer alongside `#streetview-panorama` (360°/Pano) and `#streetview-flat-container` (2D Photo):

### UI Components to Add
1. **`#streetview-video-container`:**
   - `<video id="streetview-video" playsinline muted preload="auto">` filling `100% × 100%` (`object-fit: cover`).
   - `#sv-video-branches`: Overlay container rendering Google Maps-style directional pills (`↰ Left Wing`, `↱ Right Wing`, `🔼 Step Up`, `↩ Return to Hub`) when paused at a Hub/End node.
   - Compact video bar inside `#gmaps-walk-dock`:
     - Playback speed toggle (`1x`, `1.5x`, `2x`)
     - Progress scrub slider (`<input type="range">`)
     - **📍 Mark Timestamp** helper button (logs `{ clip, time: video.currentTime.toFixed(1) }` to console/clipboard so you can tag all 25 Biotech rooms quickly while watching each clip!)
2. **Entry Points:**
   - In `openBuildingDetails()`: show a **`🎬 Video Walk`** button whenever `bldg.video_walk` is present.
   - In `.gmaps-card`: add **`🎬 Video Walk`** mode switcher button alongside `🌐 Panorama / 360°` and `🖼️ Walk Photo`.
   - Clicking any room chip (`Dr PM Patil Cabin`, `BTC202`, etc.) with `video_clip` launches Video Walk directly at `video_time`.

### Playback State Machine (`videoWalkState`)
- **`loadVideoClip(clipId, startTime = 0, autoPlayToNext = false)`:**
  - Sets `<video>.src`, seeks to `startTime`, renders clip stops in `#walk-scene-strip`, and clears branch buttons until reaching `to_node`.
- **`videoWalkForward()` (triggered by `⬆ Walk Forward` / `W` / `ArrowUp`):**
  - Finds next `stop` in `clip.stops` with `time > video.currentTime + 0.3`.
  - Sets `targetStopTime` and calls `video.play()`; a `requestAnimationFrame` watcher pauses smoothly once `video.currentTime >= targetStopTime`.
  - At the end of the clip (`clip.to_node`), shows the node's `branches` buttons (e.g., at `g_hub`, user picks Left Wing, Right Wing, or Stairs Up).
- **`videoWalkBack()` (triggered by `⬅ Step Back` / `S` / `ArrowDown`):**
  - If `reverse_src` (`_rev.mp4`) is configured, plays backward smoothly; otherwise steps `currentTime` backward cleanly across keyframes (`~0.25 s` per frame tick) down to the previous stop or `from_node`.

---

## 6. Step 5 — Agentic AI Integration (`agent_navigator.py`)

1. Add `"launch_video_walk"` to `ALLOWED_UI_ACTIONS` in `agent_navigator.py` and `index.html`.
2. In `_find_matching_rooms()` and `_run_local_grounded_agent()`:
   - Return `video_clip` and `video_time` when available on matched rooms.
   - Attach a quick action button: **`🎬 Walk to <Room> (Video)`** alongside the existing `Walk View` button so asking *"Take me to Dr PM Patil Cabin"* opens the exact First Floor Left Wing video right at her cabin.

---

## 7. Step 6 — Verification & Repo Checklist on the Video PC

Before committing the new videos and code on your other PC:
1. Verify all 6 `.mp4` files are under `< 50 MB` each (definitely `< 100 MB` GitHub limit).
2. Test HTTP `206` seeking and video playback in Chrome/Edge and on mobile forwarding.
3. Run code checks:
   ```bash
   python3 -m py_compile app.py agent_navigator.py
   node -e "const fs=require('fs'),h=fs.readFileSync('index.html','utf8'),m=h.match(/<script>([\s\S]*?)<\/script>/g); require('vm').compileFunction(m[m.length-1].slice(8,-9)); console.log('JS OK')"
   ```
4. Verify `.env` stays untracked (`git status`) before pushing to `https://github.com/akaraj187/Campus_Map.git`.
