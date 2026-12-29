# Contributing to LAN Media Hub

Thanks for your interest in improving **LAN Media Hub**!

## Local Development Setup

1. Fork the repository and clone your fork:
   ```bash
   git clone https://github.com/<your-username>/lan-media-hub.git
   cd lan-media-hub
   ```
2. Create a virtual environment and install dependencies:
   ```bash
   python -m venv .venv
   # Windows:
   .venv\Scripts\activate
   # macOS / Linux:
   source .venv/bin/activate
   pip install -r requirements.txt
   ```
3. Run the server:
   ```bash
   python main.py
   ```

## Guidelines

- Keep external dependencies minimal (currently Flask only on the backend).
- Do not commit local media files, SQLite databases, logs, or virtual environments.
- Preserve SSRF protections in `backend/remote_fetch.py` when touching remote URL logic.
- Run a quick syntax check before opening a PR:
  ```bash
  python -m compileall main.py backend
  ```

## Pull Request Workflow

1. Create a feature branch (`git checkout -b feat/your-feature`).
2. Make focused, well-scoped commits.
3. Push your branch and open a Pull Request against `main`.
