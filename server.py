#!/usr/bin/env python3
"""
GeoTrack – Lokaler Kartenserver
Starte mit:  python server.py
Öffne dann:  http://localhost:8080

────────────────────────────────────────────────────────
Fahrzeug-API
────────────────────────────────────────────────────────
Fahrzeug hinzufügen:
  curl -X POST http://localhost:8080/api/vehicles \
       -H "Content-Type: application/json" \
       -d '{"name":"Taxi","icon":"🚕","color":"#f59e0b"}'

Optionale Felder: speed (float), lat (float), lng (float)

────────────────────────────────────────────────────────
Zonen-API  (CRUD)
────────────────────────────────────────────────────────
Alle Zonen abrufen:
  curl http://localhost:8080/api/zones

Zone abrufen:
  curl http://localhost:8080/api/zones/1

Zone erstellen:
  curl -X POST http://localhost:8080/api/zones \
       -H "Content-Type: application/json" \
       -d '{
             "name": "Testzone",
             "color": "#00e5ff",
             "coords": [[50.385,8.060],[50.392,8.070],[50.388,8.080]]
           }'

Zone aktualisieren:
  curl -X PUT http://localhost:8080/api/zones/1 \
       -H "Content-Type: application/json" \
       -d '{"name":"Umbenannt","color":"#ef4444","coords":[[50.385,8.060],[50.392,8.070],[50.388,8.080]]}'

Zone löschen:
  curl -X DELETE http://localhost:8080/api/zones/1

Optionale Felder bei POST/PUT: icon (emoji), desc (string), fillOpacity (float 0-1)
"""
import http.server
import socketserver
import os
import re
import secrets
import time
import webbrowser
import json
import threading
import queue
from pathlib import Path

PORT = 8080
DIRECTORY = Path(__file__).parent
CONFIG_FILE = DIRECTORY / 'config.json'

# ── SSE subscriber queues ─────────────────────────────
_subscribers: list[queue.Queue] = []
_subscribers_lock = threading.Lock()


def _broadcast(data: dict) -> None:
    msg = f"data: {json.dumps(data)}\n\n".encode()
    with _subscribers_lock:
        dead = []
        for q in _subscribers:
            try:
                q.put_nowait(msg)
            except queue.Full:
                dead.append(q)
        for q in dead:
            _subscribers.remove(q)


# ── Theme state ──────────────────────────────────────
_current_theme = 'dark'
_theme_lock = threading.Lock()

# ── API token ─────────────────────────────────────────
_api_token: str = ''
_token_lock = threading.Lock()

# ── Config file watcher ───────────────────────────────
_config_mtime: float = 0.0


def _read_config_file() -> dict:
    try:
        return json.loads(CONFIG_FILE.read_text())
    except Exception:
        return {}


def _save_config() -> None:
    """Write current state to config.json and update the mtime stamp so the
    watcher doesn't re-apply the change we just made ourselves."""
    global _config_mtime
    with _theme_lock:
        theme = _current_theme
    with _token_lock:
        token = _api_token
    cfg = {'theme': theme, 'token': token}
    try:
        CONFIG_FILE.write_text(json.dumps(cfg, indent=2) + '\n')
        _config_mtime = CONFIG_FILE.stat().st_mtime
        print(f"  [config] Gespeichert")
    except Exception as exc:
        print(f"  [config] Schreibfehler: {exc}")


def _apply_config(cfg: dict, *, broadcast: bool) -> None:
    """Apply a config dict to running state. Broadcasts SSE events when
    broadcast=True (file-change driven), stays silent on initial load."""
    global _current_theme, _api_token

    theme = cfg.get('theme')
    if theme in ('dark', 'light'):
        with _theme_lock:
            changed = theme != _current_theme
            _current_theme = theme
        if changed:
            if broadcast:
                _broadcast({'type': 'theme', 'data': {'theme': theme}})
            print(f"  [config] Thema: {theme}")

    token = cfg.get('token', '')
    if token and isinstance(token, str):
        with _token_lock:
            changed = token != _api_token
            _api_token = token
        if changed:
            print(f"  [config] Token aktualisiert")


def _watch_config() -> None:
    """Background thread: polls config.json every second for external edits."""
    global _config_mtime
    while True:
        try:
            mtime = CONFIG_FILE.stat().st_mtime
            if mtime != _config_mtime:
                _config_mtime = mtime
                print(f"  [config] Änderung erkannt – lade neu …")
                _apply_config(_read_config_file(), broadcast=True)
        except FileNotFoundError:
            pass
        except Exception as exc:
            print(f"  [config] Watchfehler: {exc}")
        time.sleep(1)


# ── In-memory zone store ──────────────────────────────
_zones: dict[int, dict] = {}
_zone_counter = 0
_zones_lock = threading.Lock()


def _next_zone_id() -> int:
    global _zone_counter
    _zone_counter += 1
    return _zone_counter


def _validate_zone(body: dict) -> dict:
    """Return cleaned zone dict or raise ValueError."""
    name = str(body.get("name", "")).strip()
    if not name:
        raise ValueError("'name' is required")
    coords = body.get("coords")
    if not isinstance(coords, list) or len(coords) < 3:
        raise ValueError("'coords' must be an array of at least 3 [lat, lng] pairs")
    for pt in coords:
        if not (isinstance(pt, list) and len(pt) == 2):
            raise ValueError("each coord must be [lat, lng]")
    color = str(body.get("color", "#00e5ff"))
    fill_opacity = float(body.get("fillOpacity", 0.2))
    return {
        "name": name,
        "color": color,
        "coords": coords,
        "fillOpacity": fill_opacity,
        "icon": str(body.get("icon", "")) or None,
        "desc": str(body.get("desc", "")) or None,
    }


# URL patterns
_RE_ZONES     = re.compile(r"^/api/zones/?$")
_RE_ZONE_ITEM = re.compile(r"^/api/zones/(\d+)$")


class Handler(http.server.SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(DIRECTORY), **kwargs)

    def log_message(self, format, *args):
        print(f"  [{self.address_string()}] {format % args}")

    def _cors(self):
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, PUT, DELETE, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, Authorization")

    def _check_auth(self) -> bool:
        with _token_lock:
            expected = _api_token
        provided = self.headers.get("Authorization", "")
        return provided == f"Bearer {expected}"

    def _unauthorized(self) -> None:
        self._json(401, {"error": "Unauthorized – set Authorization: Bearer <token>"})

    def _json(self, status: int, body):
        payload = json.dumps(body).encode()
        self.send_response(status)
        self._cors()
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(payload)

    def _read_json(self):
        length = int(self.headers.get("Content-Length", 0))
        return json.loads(self.rfile.read(length))

    def do_OPTIONS(self):
        self.send_response(204)
        self._cors()
        self.end_headers()

    # ── GET ───────────────────────────────────────────
    def do_GET(self):
        # SSE stream – no auth (EventSource API cannot send headers)
        if self.path == "/api/vehicles/stream":
            self._handle_sse()
            return

        if self.path.startswith("/api/") and not self._check_auth():
            self._unauthorized()
            return

        # GET /api/theme
        if self.path == '/api/theme':
            with _theme_lock:
                self._json(200, {'theme': _current_theme})
            return

        # GET /api/zones
        if _RE_ZONES.match(self.path):
            with _zones_lock:
                self._json(200, list(_zones.values()))
            return

        # GET /api/zones/{id}
        m = _RE_ZONE_ITEM.match(self.path)
        if m:
            zid = int(m.group(1))
            with _zones_lock:
                zone = _zones.get(zid)
            if zone is None:
                self._json(404, {"error": f"Zone {zid} not found"})
            else:
                self._json(200, zone)
            return

        super().do_GET()

    # ── POST ──────────────────────────────────────────
    def do_POST(self):
        if not self._check_auth():
            self._unauthorized()
            return

        # POST /api/theme
        if self.path == '/api/theme':
            global _current_theme
            try:
                body = self._read_json()
                theme = body.get('theme', '')
                if theme not in ('dark', 'light'):
                    raise ValueError("'theme' must be 'dark' or 'light'")
                with _theme_lock:
                    _current_theme = theme
                _broadcast({'type': 'theme', 'data': {'theme': theme}})
                _save_config()
                self._json(200, {'ok': True, 'theme': theme})
                print(f"  [API] Thema gesetzt: {theme}")
            except Exception as exc:
                self._json(400, {'error': str(exc)})
            return

        # POST /api/vehicles
        if self.path == "/api/vehicles":
            try:
                vehicle = self._read_json()
                if not vehicle.get("name"):
                    raise ValueError("'name' is required")
                _broadcast({"type": "vehicle", "data": vehicle})
                self._json(201, {"ok": True, "name": vehicle["name"]})
                print(f"  [API] Fahrzeug hinzugefügt: {vehicle['name']}")
            except Exception as exc:
                self._json(400, {"error": str(exc)})
            return

        # POST /api/zones
        if _RE_ZONES.match(self.path):
            try:
                zone = _validate_zone(self._read_json())
                with _zones_lock:
                    zid = _next_zone_id()
                    zone["id"] = zid
                    _zones[zid] = zone
                _broadcast({"type": "zone_created", "data": zone})
                self._json(201, zone)
                print(f"  [API] Zone erstellt: #{zid} \"{zone['name']}\"")
            except Exception as exc:
                self._json(400, {"error": str(exc)})
            return

        self._json(404, {"error": "Not found"})

    # ── PUT ───────────────────────────────────────────
    def do_PUT(self):
        if not self._check_auth():
            self._unauthorized()
            return

        m = _RE_ZONE_ITEM.match(self.path)
        if not m:
            self._json(404, {"error": "Not found"})
            return
        zid = int(m.group(1))
        try:
            zone = _validate_zone(self._read_json())
            with _zones_lock:
                if zid not in _zones:
                    self._json(404, {"error": f"Zone {zid} not found"})
                    return
                zone["id"] = zid
                _zones[zid] = zone
            _broadcast({"type": "zone_updated", "data": zone})
            self._json(200, zone)
            print(f"  [API] Zone aktualisiert: #{zid} \"{zone['name']}\"")
        except Exception as exc:
            self._json(400, {"error": str(exc)})

    # ── DELETE ────────────────────────────────────────
    def do_DELETE(self):
        if not self._check_auth():
            self._unauthorized()
            return

        m = _RE_ZONE_ITEM.match(self.path)
        if not m:
            self._json(404, {"error": "Not found"})
            return
        zid = int(m.group(1))
        with _zones_lock:
            if zid not in _zones:
                self._json(404, {"error": f"Zone {zid} not found"})
                return
            del _zones[zid]
        _broadcast({"type": "zone_deleted", "data": {"id": zid}})
        self._json(200, {"ok": True, "id": zid})
        print(f"  [API] Zone gelöscht: #{zid}")

    # ── SSE ───────────────────────────────────────────
    def _handle_sse(self):
        self.send_response(200)
        self._cors()
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("X-Accel-Buffering", "no")
        self.end_headers()

        q: queue.Queue = queue.Queue(maxsize=100)
        with _subscribers_lock:
            _subscribers.append(q)
        try:
            self.wfile.write(b": connected\n\n")
            self.wfile.flush()
            while True:
                try:
                    msg = q.get(timeout=20)
                    self.wfile.write(msg)
                    self.wfile.flush()
                except queue.Empty:
                    self.wfile.write(b": ping\n\n")
                    self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError):
            pass
        finally:
            with _subscribers_lock:
                if q in _subscribers:
                    _subscribers.remove(q)


def main():
    global _config_mtime
    os.chdir(DIRECTORY)

    # Bootstrap config ────────────────────────────────
    cfg = _read_config_file() if CONFIG_FILE.exists() else {}
    if not cfg.get('token'):
        cfg['token'] = secrets.token_urlsafe(32)
    _apply_config(cfg, broadcast=False)
    _save_config()
    _config_mtime = CONFIG_FILE.stat().st_mtime
    with _token_lock:
        token_display = _api_token

    # Start file watcher ──────────────────────────────
    threading.Thread(target=_watch_config, daemon=True, name="config-watcher").start()

    print("=" * 60)
    print("  🗺  GeoTrack – Interaktive Kartenserver")
    print("=" * 60)
    print(f"  Server:        http://localhost:{PORT}")
    print(f"  Verzeichnis:   {DIRECTORY}")
    print(f"  Konfiguration: {CONFIG_FILE.name}  (live-reload aktiv)")
    print(f"  Beenden:       Ctrl+C")
    print()
    print(f"  API-Token:     {token_display}")
    print(f"  (auch in {CONFIG_FILE.name} – Token ändern = Datei bearbeiten)")
    print()
    print("  Auth-Header:   Authorization: Bearer <token>")
    print("  Zonen-API:     GET/POST  /api/zones")
    print("                 GET/PUT/DELETE  /api/zones/{{id}}")
    print("  Fahr.-API:     POST  /api/vehicles")
    print("  Konfig-API:    GET/POST  /api/theme")
    print("=" * 60)

    server = socketserver.ThreadingTCPServer(("", PORT), Handler)
    server.allow_reuse_address = True
    server.daemon_threads = True

    try:
        webbrowser.open(f"http://localhost:{PORT}")
        print(f"\n  Browser wurde automatisch geöffnet.\n")
    except Exception:
        print(f"\n  Öffne manuell: http://localhost:{PORT}\n")

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n\n  Server gestoppt. Auf Wiedersehen! 👋")


if __name__ == "__main__":
    main()
