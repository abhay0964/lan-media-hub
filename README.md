# LAN Media Hub

<p align="center">
  <strong>A fast, self-hosted personal media library for your home Wi-Fi / LAN — zero cloud, zero subscriptions, zero external CDNs.</strong>
</p>

<p align="center">
  <img src="https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white" alt="Python 3.10+">
  <img src="https://img.shields.io/badge/Flask-3.x-000000?logo=flask&logoColor=white" alt="Flask 3.x">
  <img src="https://img.shields.io/badge/Database-SQLite%20(WAL)-003B57?logo=sqlite&logoColor=white" alt="SQLite">
  <img src="https://img.shields.io/badge/PDF%20Reader-PDF.js%20(Offline)-EC1C24" alt="PDF.js Offline">
  <img src="https://img.shields.io/badge/Platform-Windows%2010%2F11-0078D6?logo=windows&logoColor=white" alt="Windows 10/11">
  <img src="https://img.shields.io/badge/License-MIT-green.svg" alt="MIT License">
</p>

---

**LAN Media Hub** turns any Windows PC (or Python host) into a private, browser-accessible media server for your home network. Drop in videos, music, PDFs, photos, or ZIP archives, and stream them instantly to phones, tablets, laptops, and Smart TVs over your local Wi-Fi using HTTP byte-range requests.

No cloud accounts. No telemetry. No internet required after setup.

---

## Key Features

- **Direct HTTP Byte-Range Streaming** — Streams video, audio, and PDFs directly from disk in chunks with full seek support (`206 Partial Content`), without loading whole files into RAM.
- **Drag-and-Drop Multi-File Upload** — Upload multiple files at once with automatic categorization, extension validation, and duplicate filename numbering (`video (1).mp4`).
- **Remote URL Download & Proxy Streaming** — Paste a direct public HTTP/HTTPS media link to either **download it into your library** (up to 20 GB) or **stream it without saving** via an expiring proxy token.
- **Built-in Offline PDF.js Reader** — View PDFs directly in the browser with page navigation, zoom, fullscreen, and on-demand range loading. PDF.js is bundled locally under `frontend/static/vendor/pdfjs/`.
- **Continue Watching, Favorites & Playlists** — Tracks playback position automatically (marks completed at 95%), supports favorites, and includes audio playlists with next/previous, shuffle, and repeat.
- **Live Server Dashboard & Logs** — Monitor uptime, active HTTP requests, file count, storage usage, LAN URL, and the latest rotating server logs (`logs/server.log`).
- **Safe Bulk Deletion** — Delete a single item, a whole category, or a specific extension from Settings. Full-library deletion is guarded by a confirmation PIN (`1171`).
- **One-Click Windows Controls** — Launch with `start.bat`, shut down cleanly with `stop.bat`, and optionally toggle Windows login autostart from Settings.

---

## How It Works (Step-by-Step)

```mermaid
flowchart LR
    A["Host PC\n(main.py / start.bat)"] --> B["Flask Server\n0.0.0.0:8080"]
    B --> C["SQLite Database\n(media, playback, playlists, settings)"]
    B --> D["Local Storage\n(video, audio, documents, images, archives)"]
    B --> E["Remote Fetch Proxy\n(SSRF-checked public URLs)"]
    B <-->|"HTTP Range Streaming\n& REST API"| F["LAN Devices\n(Phone, TV, Laptop)"]
```

1. **Startup** — `start.bat` (or `python main.py`) creates a `.venv` if needed, installs Flask, initializes SQLite (`database/media_hub.sqlite3`) in WAL mode, ensures storage folders exist, and binds to `0.0.0.0:<port>` (default `8080`).
2. **LAN Discovery** — `backend/network.py` detects your host computer's LAN IPv4 address and prints both your **Local URL** (`http://127.0.0.1:8080`) and **Network URL** (`http://192.168.x.x:8080`).
3. **Adding Media** —
   - **Local upload:** Files are validated by extension, written safely to a temporary file, atomically moved into `storage/<category>/`, and indexed in SQLite.
   - **Remote URL download:** Public HTTP/HTTPS URLs are validated (blocking private IPs, credentials, custom ports, and HTTPS-to-HTTP redirects), streamed to disk in 1 MB chunks, and indexed.
   - **Remote stream without saving:** Creates an in-memory 4-hour token (`/api/remote/stream/<token>`) that proxies byte-range requests without storing the file or URL in the database.
4. **Playback & Progress** — Client browsers open the web UI and request `/api/media/<id>/stream`. Flask responds with `Accept-Ranges: bytes` and conditional ETags so seeking is instantaneous. While playing, the frontend periodically saves playback position to `/api/media/<id>/progress`.
5. **Clean Shutdown / Restart** — Pressing `Ctrl+C`, running `stop.bat`, or clicking **Restart server** from the host browser shuts down the server gracefully. Stop, restart, and autostart endpoints are restricted to loopback (`127.0.0.1` / `::1`).

---

## Supported Formats

| Category | Extensions | Viewing Experience |
| :--- | :--- | :--- |
| **Video** | `.mp4`, `.mkv`, `.avi`, `.mov`, `.webm` | HTML5 streaming player with seek & resume (H.264/AAC MP4 recommended for widest device support) |
| **Audio** | `.mp3`, `.wav`, `.aac`, `.flac`, `.ogg` | Built-in player with playlists, shuffle, repeat, and next/previous |
| **Documents** | `.pdf`, `.txt` | Offline PDF.js reader (zoom, page nav, fullscreen) & inline text viewer |
| **Images** | `.jpg`, `.jpeg`, `.png`, `.webp` | Fullscreen in-app image preview modal |
| **Archives** | `.zip` | Direct download |

> **Note:** The server does not transcode media. Playback of containers/codecs like MKV, AVI, MOV, or FLAC depends on the client browser/device.

---

## Quick Start

### Prerequisites

- **Windows 10/11** (recommended for `.bat` scripts and autostart; Python app itself runs cross-platform)
- **Python 3.10+** (with the `py` launcher on Windows)
- Devices connected to the **same Wi-Fi / Ethernet LAN**

### Option 1: One-Click Start (Windows)

Double-click **`start.bat`**. It automatically:
1. Creates `.venv` (on first run)
2. Installs `Flask` from `requirements.txt`
3. Starts the server and prints your **Local URL** and **Network URL**

To stop cleanly, press **`Ctrl+C`** in the terminal window or double-click **`stop.bat`**.

### Option 2: Manual CLI Setup

```bash
git clone https://github.com/abhay0964/lan-media-hub.git
cd lan-media-hub

python -m venv .venv
# Windows:
.venv\Scripts\activate
# macOS / Linux:
source .venv/bin/activate

pip install -r requirements.txt
python main.py
```

To request a graceful local shutdown from another terminal:

```bash
python main.py --stop
```

---

## Connecting Your Phone, Tablet, Laptop, or TV

1. Ensure the host computer and client device are on the **same home Wi-Fi or LAN**.
2. Start the server and copy the printed **Network URL** (e.g. `http://192.168.1.42:8080`).
3. Open that URL in any modern browser on your phone, tablet, laptop, or Smart TV.
4. **If other devices cannot connect:**
   - Allow Python through **Windows Defender Firewall** on **Private networks only**.
   - Or add an inbound TCP rule for port `8080` (or your custom port) on the **Private** profile.
   - Do **not** enable the Public profile and do **not** configure router port forwarding.

---

## Keyboard Shortcuts

While a media player modal is open:

| Key | Action |
| :--- | :--- |
| `Space` | Play / Pause |
| `←` / `→` | Seek backward / forward 10 seconds |
| `M` | Mute / Unmute |
| `F` | Toggle fullscreen |

---

## API Reference

| Method | Endpoint | Description |
| :--- | :--- | :--- |
| `GET` | `/api/health` | Health check and active port |
| `GET` | `/api/media` | List media (`?category=`, `?q=`, `?sort=`, `?favorite=1`) |
| `GET` | `/api/media/counts` | File counts and total sizes per category and extension |
| `POST` | `/api/upload` | Multi-file upload (`multipart/form-data`, field: `files`) |
| `GET` | `/api/media/<id>/stream` | Stream media with HTTP byte-range support |
| `GET` | `/api/media/<id>/download` | Download media file as an attachment |
| `PATCH` | `/api/media/<id>` | Rename a media file on disk and in SQLite |
| `DELETE` | `/api/media/<id>` | Delete a single media file and its metadata |
| `POST` | `/api/media/bulk-delete` | Bulk delete by `all` (PIN required), `category:<name>`, or `extension:<ext>` |
| `POST` | `/api/media/<id>/favorite` | Toggle favorite status |
| `PUT` | `/api/media/<id>/progress` | Save playback position and duration |
| `GET` | `/api/recently-played` | List recently played items (up to 50) |
| `GET` | `/api/playlists` | List all playlists |
| `POST` | `/api/playlists` | Create a new playlist |
| `GET` | `/api/playlists/<id>/items` | List items inside a playlist |
| `POST` | `/api/playlists/<id>/items` | Add a media item to a playlist |
| `DELETE` | `/api/playlists/<id>` | Delete a playlist |
| `POST` | `/api/remote/download` | Download a validated public URL into the library (max 20 GB) |
| `POST` | `/api/remote/stream-token` | Create a temporary 4-hour proxy stream link |
| `GET` | `/api/remote/stream/<token>` | Proxy-stream a remote media link with byte-range support |
| `GET` | `/api/server/status` | Server uptime, LAN URL, storage used, file count, active requests |
| `GET` | `/api/server/logs` | Tail the last 200 lines of `logs/server.log` |
| `POST` | `/api/server/stop` | Graceful shutdown (**loopback only**) |
| `POST` | `/api/server/restart` | Restart server process (**loopback only**) |
| `GET` / `PUT` | `/api/settings` | Read or update `port`, `storage_dir`, and Windows `autostart` |

---

## Project Structure

```text
lan-media-hub/
├── backend/
│   ├── __init__.py
│   ├── database.py         # SQLite connection manager, WAL schema & settings
│   ├── media_manager.py    # Uploads, remote downloads, atomic rename/delete, stats
│   ├── network.py          # Host LAN IPv4 detection
│   ├── remote_fetch.py     # SSRF-safe public URL validation & pinned HTTP/HTTPS client
│   ├── server.py           # Flask app factory, REST API, logging & lifecycle
│   └── streaming.py        # Local byte-range streaming & remote proxy streaming
├── frontend/
│   ├── static/
│   │   ├── css/app.css
│   │   ├── js/app.js
│   │   └── vendor/pdfjs/   # Locally bundled PDF.js runtime + Apache 2.0 license
│   └── templates/
│       └── index.html
├── database/               # SQLite database (auto-created, gitignored)
├── logs/                   # Rotating server logs (auto-created, gitignored)
├── storage/                # Categorized media files (gitignored)
├── .github/workflows/ci.yml
├── main.py                 # Entrypoint & --stop CLI flag
├── requirements.txt        # Python dependency (Flask)
├── package.json            # Build-time source metadata for pdfjs-dist
├── start.bat               # Windows one-click setup & launcher
├── stop.bat                # Windows clean shutdown script
├── CONTRIBUTING.md
└── LICENSE
```

---

## Storage, Settings & Backups

- **Media folder:** `storage/` by default (subfolders: `video`, `audio`, `documents`, `images`, `archives`, `other`). Changing it in Settings applies to **future uploads only**; existing files stay where they are.
- **Database:** `database/media_hub.sqlite3` (WAL mode). Back up `database/` and `storage/` together.
- **Logs:** `logs/server.log` (rotating, 2 MB max × 3 backups).
- **Port:** Configurable in Settings (`1024–65535`). Restart the server to apply. `stop.bat` reads the saved port automatically.
- **Autostart (Windows):** Toggling in Settings creates or removes `LAN-Media-Hub-Autostart.bat` in your user Startup folder.

---

## Security & Trust Model

- **Intended for trusted home LANs only.** There is currently **no user login or authentication**. Do not expose this port to the public internet or forward it on your router.
- **SSRF Protection on Remote URLs:** `backend/remote_fetch.py` resolves DNS once, pins the socket connection to that IP, rejects private/loopback/reserved addresses, blocks URL credentials and non-standard ports, and forbids HTTPS-to-HTTP redirects.
- **Host-Only Admin Actions:** Stopping, restarting, and toggling Windows autostart are only allowed from loopback (`127.0.0.1` / `::1`).
- **Delete-All PIN (`1171`):** Exists strictly as an accidental-deletion safeguard, **not** as access control against other users on the same LAN.

---

## Contributing

Contributions, bug reports, and feature ideas are welcome! See [CONTRIBUTING.md](CONTRIBUTING.md) for setup details and guidelines.

## License

This project is licensed under the [MIT License](LICENSE).  
The bundled PDF.js viewer under `frontend/static/vendor/pdfjs/` is licensed under the Apache License 2.0 (see `frontend/static/vendor/pdfjs/LICENSE`).
