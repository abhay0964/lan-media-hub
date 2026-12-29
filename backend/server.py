from __future__ import annotations

import logging
import hashlib
import hmac
import mimetypes
import os
import sqlite3
import secrets
import subprocess
import sys
import threading
import time
from logging.handlers import RotatingFileHandler
from pathlib import Path

from flask import Flask, abort, jsonify, render_template, request, send_file
from werkzeug.serving import make_server

from backend.database import connect, get_setting, init_database, set_settings
from backend.media_manager import (
    ALLOWED, MediaError, delete_media_scope, download_remote_file, ensure_directories,
    get_media, list_media, media_counts, remove_media, rename_media, save_upload, storage_stats,
)
from backend.network import get_lan_ip
from backend.remote_fetch import RemoteFetchError, validate_public_url
from backend.streaming import stream_media, stream_remote

ROOT = Path(__file__).resolve().parent.parent
STARTED_AT = time.time()
_active_requests = 0
_active_lock = threading.Lock()
HTTP_SERVER = None
_DELETE_ALL_PIN_HASH = hashlib.sha256(b"1171").digest()
_REMOTE_STREAM_TTL = 4 * 60 * 60
_remote_streams = {}
_remote_streams_lock = threading.Lock()


def run_server(app: Flask, on_ready=None) -> None:
    global HTTP_SERVER
    HTTP_SERVER = make_server("0.0.0.0", app.config["PORT"], app, threaded=True)
    try:
        if on_ready:
            on_ready()
        HTTP_SERVER.serve_forever()
    finally:
        HTTP_SERVER.server_close()
        HTTP_SERVER = None


def _json_error(message: str, status: int):
    return jsonify({"error": message}), status


def _local_request() -> bool:
    return request.remote_addr in {"127.0.0.1", "::1"}


def create_app() -> Flask:
    global _active_requests
    init_database()
    ensure_directories()
    log_dir = ROOT / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    app = Flask(
        __name__,
        template_folder=str(ROOT / "frontend" / "templates"),
        static_folder=str(ROOT / "frontend" / "static"),
    )
    mimetypes.add_type("text/javascript", ".mjs")
    app.config["MAX_CONTENT_LENGTH"] = 20 * 1024 * 1024 * 1024
    app.config["PORT"] = int(get_setting("port", "8080"))
    handler = RotatingFileHandler(log_dir / "server.log", maxBytes=2_000_000, backupCount=3,
                                  encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    app.logger.addHandler(handler)
    app.logger.setLevel(logging.INFO)

    @app.before_request
    def request_started():
        global _active_requests
        with _active_lock:
            _active_requests += 1

    @app.after_request
    def request_finished(response):
        global _active_requests
        with _active_lock:
            _active_requests = max(0, _active_requests - 1)
        return response

    @app.errorhandler(413)
    def too_large(_error):
        return _json_error("The request exceeds the configured 20 GB upload limit.", 413)

    @app.errorhandler(404)
    def not_found(error):
        if request.path.startswith("/api/"):
            return _json_error(getattr(error, "description", "Not found."), 404)
        return error.get_response()

    @app.errorhandler(500)
    def server_error(error):
        app.logger.exception("Unhandled server error: %s", error)
        return _json_error("An internal server error occurred. Check logs/server.log.", 500)

    @app.get("/")
    def home():
        return render_template("index.html")

    @app.get("/api/health")
    def health():
        return jsonify({"status": "running", "port": app.config["PORT"]})

    @app.get("/api/media")
    def media_list():
        category = request.args.get("category", "all").lower()
        allowed_categories = set(ALLOWED) | {"all"}
        if category not in allowed_categories:
            return _json_error("Unknown media category.", 400)
        items = list_media(
            category=category,
            query=request.args.get("q", "").strip()[:200],
            sort=request.args.get("sort", "newest"),
            favorite=request.args.get("favorite") == "1",
        )
        return jsonify({"items": items})

    @app.get("/api/media/counts")
    def media_count_summary():
        return jsonify(media_counts())

    @app.post("/api/media/bulk-delete")
    def bulk_delete_media():
        payload = request.get_json(silent=True) or {}
        scope = str(payload.get("scope", ""))
        if scope == "all":
            password = payload.get("password")
            if not isinstance(password, str) or not hmac.compare_digest(
                hashlib.sha256(password.encode("utf-8")).digest(), _DELETE_ALL_PIN_HASH
            ):
                return _json_error("The delete-all password is incorrect.", 403)
        try:
            result = delete_media_scope(scope)
        except MediaError as exc:
            return _json_error(str(exc), 400)
        except OSError as exc:
            app.logger.exception("Bulk media deletion failed for scope %r", scope)
            return _json_error(f"Could not remove all selected files: {exc}", 500)
        except sqlite3.Error:
            app.logger.exception("Database error during bulk media deletion for scope %r", scope)
            return _json_error("Could not update the media database.", 500)
        return jsonify({"scope": scope, **result})

    @app.post("/api/upload")
    def upload():
        files = request.files.getlist("files")
        if not files:
            return _json_error("Choose one or more files to upload.", 400)
        results, errors = [], []
        for item in files:
            try:
                results.append(save_upload(item))
            except MediaError as exc:
                errors.append({"filename": item.filename or "", "error": str(exc)})
            except OSError as exc:
                app.logger.exception("Upload failed for %r", item.filename)
                errors.append({"filename": item.filename or "", "error": f"Storage error: {exc}"})
            except sqlite3.Error:
                app.logger.exception("Database error while saving upload %r", item.filename)
                errors.append({"filename": item.filename or "", "error": "Could not save file metadata."})
        status = 207 if errors and results else (400 if errors else 201)
        return jsonify({"uploaded": results, "errors": errors}), status

    @app.post("/api/remote/download")
    def remote_download():
        payload = request.get_json(silent=True) or {}
        url = payload.get("url")
        if not isinstance(url, str):
            return _json_error("Provide a direct public HTTP or HTTPS file URL.", 400)
        try:
            return jsonify(download_remote_file(url)), 201
        except MediaError as exc:
            return _json_error(str(exc), 400)
        except RemoteFetchError as exc:
            return _json_error(str(exc), 502)
        except OSError as exc:
            app.logger.exception("Remote file download failed")
            return _json_error(f"Could not store the downloaded file: {exc}", 500)
        except sqlite3.Error:
            app.logger.exception("Database error while saving a remote download")
            return _json_error("Could not save downloaded file metadata.", 500)

    @app.post("/api/remote/stream-token")
    def create_remote_stream_token():
        payload = request.get_json(silent=True) or {}
        url = payload.get("url")
        if not isinstance(url, str):
            return _json_error("Provide a direct public HTTP or HTTPS file URL.", 400)
        try:
            validate_public_url(url)
        except RemoteFetchError as exc:
            return _json_error(str(exc), 400)
        now = time.time()
        token = secrets.token_urlsafe(24)
        with _remote_streams_lock:
            expired = [key for key, (_url, expires) in _remote_streams.items() if expires <= now]
            for key in expired:
                _remote_streams.pop(key, None)
            if len(_remote_streams) >= 256:
                _remote_streams.pop(next(iter(_remote_streams)))
            _remote_streams[token] = (url, now + _REMOTE_STREAM_TTL)
        return jsonify({"stream_url": f"/api/remote/stream/{token}"})

    @app.get("/api/remote/stream/<token>")
    def remote_stream(token: str):
        now = time.time()
        with _remote_streams_lock:
            entry = _remote_streams.get(token)
            if entry is None or entry[1] <= now:
                _remote_streams.pop(token, None)
                return _json_error("This remote stream link expired. Paste the URL again.", 404)
            url = entry[0]
            _remote_streams[token] = (url, now + _REMOTE_STREAM_TTL)
        try:
            return stream_remote(url)
        except RemoteFetchError as exc:
            return _json_error(str(exc), 502)

    @app.get("/api/media/<int:media_id>/stream")
    def stream(media_id: int):
        return stream_media(media_id)

    @app.get("/api/media/<int:media_id>/download")
    def download(media_id: int):
        row = get_media(media_id)
        if not row:
            abort(404, description="Media item not found.")
        path = Path(row["path"]).resolve()
        if not path.is_file():
            abort(404, description="The media file is missing from storage.")
        return send_file(path, as_attachment=True, download_name=row["filename"], conditional=True)

    @app.delete("/api/media/<int:media_id>")
    def delete_media(media_id: int):
        try:
            if not remove_media(media_id):
                return _json_error("Media item not found.", 404)
        except OSError:
            app.logger.exception("Could not remove media file %s", media_id)
            return _json_error("The file could not be removed from storage.", 500)
        return jsonify({"deleted": True})

    @app.patch("/api/media/<int:media_id>")
    def rename(media_id: int):
        payload = request.get_json(silent=True) or {}
        name = str(payload.get("name", "")).strip()
        if not name or len(name) > 240:
            return _json_error("Provide a new name (up to 240 characters).", 400)
        try:
            return jsonify(rename_media(media_id, name))
        except MediaError as exc:
            return _json_error(str(exc), 404 if str(exc) == "Media item not found." else 400)
        except OSError as exc:
            app.logger.exception("Could not rename media %s", media_id)
            return _json_error(f"Could not rename the file: {exc}", 500)
        except sqlite3.IntegrityError:
            return _json_error("A library item already uses that filename.", 409)

    @app.post("/api/media/<int:media_id>/favorite")
    def favorite_media(media_id: int):
        with connect() as db:
            row = db.execute("SELECT favorite FROM media WHERE id = ?", (media_id,)).fetchone()
            if row is None:
                return _json_error("Media item not found.", 404)
            favorite = 0 if row["favorite"] else 1
            db.execute("UPDATE media SET favorite = ? WHERE id = ?", (favorite, media_id))
        return jsonify({"favorite": bool(favorite)})

    @app.put("/api/media/<int:media_id>/progress")
    def progress(media_id: int):
        payload = request.get_json(silent=True) or {}
        try:
            position = max(0, float(payload.get("position", 0)))
            duration = max(0, float(payload.get("duration", 0)))
        except (TypeError, ValueError):
            return _json_error("Position and duration must be numbers.", 400)
        with connect() as db:
            if db.execute("SELECT 1 FROM media WHERE id = ?", (media_id,)).fetchone() is None:
                return _json_error("Media item not found.", 404)
            completed = int(duration > 0 and position >= duration * 0.95)
            db.execute(
                """INSERT INTO playback(media_id, position, duration, completed)
                   VALUES(?, ?, ?, ?)
                   ON CONFLICT(media_id) DO UPDATE SET position=excluded.position,
                     duration=excluded.duration, played_at=strftime('%Y-%m-%dT%H:%M:%fZ','now'),
                     completed=excluded.completed""",
                (media_id, position, duration, completed),
            )
        return jsonify({"saved": True, "completed": bool(completed)})

    @app.get("/api/recently-played")
    def recently_played():
        with connect() as db:
            rows = db.execute(
                """SELECT m.*, p.position, p.duration, p.completed FROM playback p
                   JOIN media m ON m.id=p.media_id ORDER BY p.played_at DESC LIMIT 50"""
            ).fetchall()
        from backend.media_manager import row_to_dict
        return jsonify({"items": [row_to_dict(row) for row in rows]})

    @app.get("/api/playlists")
    def playlists():
        with connect() as db:
            rows = db.execute("SELECT * FROM playlists ORDER BY name COLLATE NOCASE").fetchall()
        return jsonify({"items": [dict(row) for row in rows]})

    @app.post("/api/playlists")
    def create_playlist():
        payload = request.get_json(silent=True) or {}
        name = str(payload.get("name", "")).strip()[:80]
        if not name:
            return _json_error("Playlist name is required.", 400)
        try:
            with connect() as db:
                cursor = db.execute("INSERT INTO playlists(name) VALUES(?)", (name,))
                playlist_id = cursor.lastrowid
        except sqlite3.IntegrityError:
            return _json_error("A playlist with that name already exists.", 409)
        return jsonify({"id": playlist_id, "name": name}), 201

    @app.get("/api/playlists/<int:playlist_id>/items")
    def playlist_items(playlist_id: int):
        with connect() as db:
            rows = db.execute(
                """SELECT m.*, COALESCE(p.position,0) position, COALESCE(p.duration,0) duration,
                          COALESCE(p.completed,0) completed
                   FROM playlist_items pi JOIN media m ON m.id=pi.media_id
                   LEFT JOIN playback p ON p.media_id=m.id
                   WHERE pi.playlist_id=? ORDER BY pi.position""",
                (playlist_id,),
            ).fetchall()
        from backend.media_manager import row_to_dict
        return jsonify({"items": [row_to_dict(row) for row in rows]})

    @app.post("/api/playlists/<int:playlist_id>/items")
    def add_playlist_item(playlist_id: int):
        payload = request.get_json(silent=True) or {}
        try:
            media_id = int(payload.get("media_id"))
        except (TypeError, ValueError):
            return _json_error("A valid media_id is required.", 400)
        with connect() as db:
            if db.execute("SELECT 1 FROM playlists WHERE id=?", (playlist_id,)).fetchone() is None:
                return _json_error("Playlist not found.", 404)
            if db.execute("SELECT 1 FROM media WHERE id=?", (media_id,)).fetchone() is None:
                return _json_error("Media item not found.", 404)
            next_position = db.execute(
                "SELECT COALESCE(MAX(position),-1)+1 FROM playlist_items WHERE playlist_id=?",
                (playlist_id,),
            ).fetchone()[0]
            db.execute(
                "INSERT OR IGNORE INTO playlist_items(playlist_id,media_id,position) VALUES(?,?,?)",
                (playlist_id, media_id, next_position),
            )
        return jsonify({"added": True})

    @app.delete("/api/playlists/<int:playlist_id>")
    def delete_playlist(playlist_id: int):
        with connect() as db:
            cursor = db.execute("DELETE FROM playlists WHERE id=?", (playlist_id,))
        if cursor.rowcount == 0:
            return _json_error("Playlist not found.", 404)
        return jsonify({"deleted": True})

    @app.get("/api/server/status")
    def server_status():
        used, count = storage_stats()
        with _active_lock:
            active = _active_requests
        return jsonify({
            "status": "running",
            "port": app.config["PORT"],
            "local_url": f"http://127.0.0.1:{app.config['PORT']}",
            "lan_url": f"http://{get_lan_ip()}:{app.config['PORT']}",
            "lan_ip": get_lan_ip(),
            "storage_used": used,
            "file_count": count,
            "active_requests": active,
            "uptime_seconds": int(time.time() - STARTED_AT),
            "storage_dir": get_setting("storage_dir"),
            "categories": list(ALLOWED),
        })

    @app.get("/api/settings")
    def settings():
        return jsonify({
            "port": int(get_setting("port", "8080")),
            "storage_dir": get_setting("storage_dir"),
            "autostart": get_setting("autostart", "0") == "1",
            "port_in_use": app.config["PORT"],
        })

    @app.put("/api/settings")
    def update_settings():
        payload = request.get_json(silent=True) or {}
        updates = {}
        if "port" in payload:
            try:
                port = int(payload["port"])
            except (TypeError, ValueError):
                return _json_error("Port must be an integer from 1024 to 65535.", 400)
            if not 1024 <= port <= 65535:
                return _json_error("Port must be between 1024 and 65535.", 400)
            updates["port"] = port
        if "storage_dir" in payload:
            raw_path = str(payload["storage_dir"]).strip()
            if not raw_path:
                return _json_error("Storage directory cannot be empty.", 400)
            try:
                storage_path = Path(raw_path).expanduser().resolve()
                storage_path.mkdir(parents=True, exist_ok=True)
                if not storage_path.is_dir():
                    raise OSError("Path is not a directory.")
            except OSError as exc:
                return _json_error(f"Storage directory is not writable: {exc}", 400)
            updates["storage_dir"] = str(storage_path)
        if "autostart" in payload:
            if os.name != "nt":
                return _json_error("Automatic login startup is available on Windows only.", 400)
            desired_autostart = payload["autostart"]
            if not isinstance(desired_autostart, bool):
                return _json_error("autostart must be a boolean.", 400)
            current_autostart = get_setting("autostart", "0") == "1"
            if desired_autostart != current_autostart and not _local_request():
                return _json_error("Automatic startup can only be changed from the host computer.", 403)
            startup_folder = Path(os.environ.get("APPDATA", "")) / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Startup"
            startup_file = startup_folder / "LAN-Media-Hub-Autostart.bat"
            try:
                if desired_autostart:
                    if not os.environ.get("APPDATA"):
                        return _json_error("The current Windows user's Startup folder could not be located.", 500)
                    startup_folder.mkdir(parents=True, exist_ok=True)
                    if startup_file.exists() and "LAN_MEDIA_HUB_AUTOSTART" not in startup_file.read_text(encoding="utf-8", errors="replace"):
                        return _json_error("A different file already uses the LAN Media Hub Startup filename.", 409)
                    project_path = str(ROOT)
                    escaped = project_path.replace("%", "%%")
                    startup_file.write_text(
                        f'rem LAN_MEDIA_HUB_AUTOSTART\n@echo off\ncd /d "{escaped}"\ncall "{escaped}\\start.bat"\n',
                        encoding="utf-8",
                    )
                else:
                    if startup_file.exists() and "LAN_MEDIA_HUB_AUTOSTART" in startup_file.read_text(encoding="utf-8", errors="replace"):
                        startup_file.unlink()
            except OSError as exc:
                return _json_error(f"Could not configure Windows login startup: {exc}", 500)
            updates["autostart"] = "1" if desired_autostart else "0"
        set_settings(updates)
        return jsonify({
            "saved": True,
            "restart_required": "port" in updates and int(updates["port"]) != app.config["PORT"],
            "settings": {
                "port": int(get_setting("port", "8080")),
                "storage_dir": get_setting("storage_dir"),
                "autostart": get_setting("autostart", "0") == "1",
            },
        })

    @app.get("/api/server/logs")
    def server_logs():
        log_file = ROOT / "logs" / "server.log"
        if not log_file.exists():
            return jsonify({"lines": []})
        with log_file.open("r", encoding="utf-8", errors="replace") as handle:
            lines = handle.readlines()[-200:]
        return jsonify({"lines": [line.rstrip() for line in lines]})

    @app.post("/api/server/stop")
    def stop():
        if not _local_request():
            return _json_error("Server shutdown is only available from the host computer.", 403)
        server = HTTP_SERVER
        if server is None:
            return _json_error("The server is not running.", 503)
        threading.Thread(target=lambda: (time.sleep(0.25), server.shutdown()), daemon=True).start()
        return jsonify({"stopping": True})

    @app.post("/api/server/restart")
    def restart():
        if not _local_request():
            return _json_error("Server restart is only available from the host computer.", 403)
        server = HTTP_SERVER
        if server is None:
            return _json_error("The server is not running.", 503)

        def restart_process():
            time.sleep(0.5)
            server.shutdown()
            time.sleep(0.5)
            subprocess.Popen(
                [sys.executable, str(ROOT / "main.py")],
                cwd=str(ROOT),
                close_fds=True,
                creationflags=getattr(subprocess, "CREATE_NEW_CONSOLE", 0),
            )

        threading.Thread(target=restart_process, daemon=True).start()
        return jsonify({"restarting": True})

    return app
