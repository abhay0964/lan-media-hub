from __future__ import annotations

import argparse
import urllib.error
import urllib.request

from backend.database import get_setting, init_database
from backend.network import get_lan_ip
from backend.server import create_app, run_server


def stop_server() -> int:
    init_database()
    port = int(get_setting("port", "8080"))
    request = urllib.request.Request(
        f"http://127.0.0.1:{port}/api/server/stop",
        data=b"{}",
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=3) as response:
            print(response.read().decode("utf-8"))
        return 0
    except urllib.error.URLError as exc:
        print(f"Could not contact LAN Media Hub on port {port}: {exc}")
        return 1


def main() -> int:
    parser = argparse.ArgumentParser(description="LAN Media Hub server")
    parser.add_argument("--stop", action="store_true", help="request a graceful local shutdown")
    args = parser.parse_args()
    if args.stop:
        return stop_server()

    app = create_app()
    port = int(app.config["PORT"])
    lan_ip = get_lan_ip()

    def show_ready():
        print("\n======================================")
        print("         LAN MEDIA HUB")
        print("======================================\n")
        print("Status: RUNNING")
        print(f"\nLocal URL:\nhttp://127.0.0.1:{port}")
        print(f"\nNetwork URL:\nhttp://{lan_ip}:{port}")
        print("\nServer is ready!")
        print(f"Listening on 0.0.0.0:{port}")
        print("\nPress CTRL+C to stop the server.\n")

    try:
        run_server(app, on_ready=show_ready)
    except OSError as exc:
        print(f"Unable to start server on port {port}: {exc}")
        return 1
    except KeyboardInterrupt:
        pass
    finally:
        print("\nLAN Media Hub stopped.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
