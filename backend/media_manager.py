from __future__ import annotations

import os
import threading
from email.message import Message
from pathlib import Path
from uuid import uuid4
from urllib.parse import unquote, urlsplit
from pathlib import PurePosixPath
from werkzeug.utils import secure_filename

from backend.database import connect, get_setting
from backend.remote_fetch import RemoteFetchError, open_public_url

MAX_REMOTE_FILE_BYTES = 20 * 1024 * 1024 * 1024

ALLOWED = {
    "video": {".mp4", ".mkv", ".avi", ".mov", ".webm"},
    "audio": {".mp3", ".wav", ".aac", ".flac", ".ogg"},
    "documents": {".pdf", ".txt"},
    "images": {".jpg", ".jpeg", ".png", ".webp"},
    "archives": {".zip"},
}
EXTENSION_CATEGORY = {
    extension: category for category, extensions in ALLOWED.items() for extension in extensions
}
_file_operation_lock = threading.Lock()


class MediaError(ValueError):
    pass


def category_for(filename: str) -> str:
    category = EXTENSION_CATEGORY.get(Path(filename).suffix.lower())
    if not category:
        raise MediaError("This file type is not supported.")
    return category


def safe_stem(name: str) -> str:
    cleaned = secure_filename(Path(name).stem).strip(" .")
    if not cleaned:
        cleaned = "media"
    return cleaned[:180]


def destination_for(upload_name: str, category: str) -> tuple[Path, str]:
    extension = Path(upload_name).suffix.lower()
    folder = Path(get_setting("storage_dir", "storage")).expanduser().resolve() / category
    folder.mkdir(parents=True, exist_ok=True)
    stem = safe_stem(upload_name)
    target = folder / f"{stem}{extension}"
    index = 1
    while target.exists():
        target = folder / f"{stem} ({index}){extension}"
        index += 1
    return target, target.name


def save_upload(file_storage) -> dict:
    with _file_operation_lock:
        return _save_upload(file_storage)


def _save_upload(file_storage) -> dict:
    original_name = file_storage.filename or ""
    category = category_for(original_name)
    target, stored_name = destination_for(original_name, category)
    temporary = target.with_name(f".{target.name}.{uuid4().hex}.uploading")
    reservation = False
    try:
        descriptor = os.open(str(target), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        os.close(descriptor)
        reservation = True
        file_storage.save(str(temporary))
        size = temporary.stat().st_size
        if size == 0:
            raise MediaError("Empty files cannot be added.")
        os.replace(temporary, target)
        reservation = False
        try:
            with connect() as db:
                cursor = db.execute(
                    """INSERT INTO media(name, filename, path, extension, category, size)
                       VALUES(?, ?, ?, ?, ?, ?)""",
                    (
                        Path(stored_name).stem,
                        stored_name,
                        str(target.resolve()),
                        target.suffix.lower(),
                        category,
                        size,
                    ),
                )
                media_id = cursor.lastrowid
        except Exception:
            target.unlink(missing_ok=True)
            raise
        return {
            "id": media_id,
            "name": Path(stored_name).stem,
            "filename": stored_name,
            "category": category,
            "size": size,
        }
    except Exception:
        temporary.unlink(missing_ok=True)
        if reservation:
            target.unlink(missing_ok=True)
        raise


def download_remote_file(url: str) -> dict:
    with _file_operation_lock:
        response, connection, final_url = open_public_url(url)
        target = temporary = None
        reservation = installed = False
        try:
            if response.status != 200:
                raise RemoteFetchError(f"The remote server returned HTTP {response.status}.")
            disposition = Message()
            disposition["content-disposition"] = response.getheader("Content-Disposition", "")
            filename = disposition.get_filename()
            if not filename:
                filename = PurePosixPath(unquote(urlsplit(final_url).path)).name
            if not filename:
                raise MediaError("The link must provide a filename with a supported extension.")
            category = category_for(filename)
            content_length = response.getheader("Content-Length")
            if content_length:
                try:
                    if int(content_length) > MAX_REMOTE_FILE_BYTES:
                        raise MediaError("Remote files larger than 20 GB are not supported.")
                except ValueError:
                    pass
            target, stored_name = destination_for(filename, category)
            temporary = target.with_name(f".{target.name}.{uuid4().hex}.downloading")
            descriptor = os.open(str(target), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            os.close(descriptor)
            reservation = True
            size = 0
            with temporary.open("wb") as output:
                while True:
                    chunk = response.read(1024 * 1024)
                    if not chunk:
                        break
                    size += len(chunk)
                    if size > MAX_REMOTE_FILE_BYTES:
                        raise MediaError("Remote files larger than 20 GB are not supported.")
                    output.write(chunk)
            if size == 0:
                raise MediaError("The remote server returned an empty file.")
            os.replace(temporary, target)
            reservation = False
            installed = True
            with connect() as db:
                cursor = db.execute(
                    """INSERT INTO media(name, filename, path, extension, category, size)
                       VALUES(?, ?, ?, ?, ?, ?)""",
                    (
                        Path(stored_name).stem,
                        stored_name,
                        str(target.resolve()),
                        target.suffix.lower(),
                        category,
                        size,
                    ),
                )
                media_id = cursor.lastrowid
            return {
                "id": media_id,
                "name": Path(stored_name).stem,
                "filename": stored_name,
                "category": category,
                "size": size,
            }
        except Exception:
            if temporary is not None:
                temporary.unlink(missing_ok=True)
            if target is not None and (reservation or installed):
                target.unlink(missing_ok=True)
            raise
        finally:
            response.close()
            connection.close()


def row_to_dict(row) -> dict:
    return {
        "id": row["id"],
        "name": row["name"],
        "filename": row["filename"],
        "extension": row["extension"],
        "category": row["category"],
        "size": row["size"],
        "added_at": row["added_at"],
        "favorite": bool(row["favorite"]),
        "position": row["position"] if "position" in row.keys() else 0,
        "duration": row["duration"] if "duration" in row.keys() else 0,
        "completed": bool(row["completed"]) if "completed" in row.keys() else False,
    }


def list_media(category: str = "", query: str = "", sort: str = "newest",
               favorite: bool = False, limit: int = 500) -> list[dict]:
    clauses = []
    params: list = []
    if category and category != "all":
        clauses.append("m.category = ?")
        params.append(category)
    if query:
        clauses.append("(m.name LIKE ? OR m.filename LIKE ?)")
        params.extend([f"%{query}%", f"%{query}%"])
    if favorite:
        clauses.append("m.favorite = 1")
    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    ordering = {
        "newest": "m.added_at DESC",
        "oldest": "m.added_at ASC",
        "name": "m.name COLLATE NOCASE ASC",
        "largest": "m.size DESC",
    }.get(sort, "m.added_at DESC")
    with connect() as db:
        rows = db.execute(
            f"""SELECT m.*, COALESCE(p.position, 0) AS position,
                       COALESCE(p.duration, 0) AS duration,
                       COALESCE(p.completed, 0) AS completed
                FROM media m LEFT JOIN playback p ON p.media_id = m.id
                {where} ORDER BY {ordering} LIMIT ?""",
            (*params, max(1, min(limit, 1000))),
        ).fetchall()
    return [row_to_dict(row) for row in rows]


def get_media(media_id: int):
    with connect() as db:
        return db.execute("SELECT * FROM media WHERE id = ?", (media_id,)).fetchone()


def remove_media(media_id: int) -> bool:
    with _file_operation_lock:
        with connect() as db:
            row = db.execute("SELECT path FROM media WHERE id = ?", (media_id,)).fetchone()
            if not row:
                return False
            path = Path(row["path"]).resolve()
            tombstone = path.with_name(f".{path.name}.{uuid4().hex}.deleting")
            moved = path.exists()
            if moved:
                os.replace(path, tombstone)
            try:
                db.execute("DELETE FROM media WHERE id = ?", (media_id,))
            except Exception:
                if moved and tombstone.exists():
                    os.replace(tombstone, path)
                raise
        if moved:
            tombstone.unlink(missing_ok=True)
    return True


def delete_media_scope(scope: str) -> dict:
    category = None
    extension = None
    if scope.startswith("category:"):
        category = scope.split(":", 1)[1]
        if category not in ALLOWED:
            raise MediaError("Unknown media category.")
    elif scope.startswith("extension:"):
        extension = scope.split(":", 1)[1].lower()
        if not extension.startswith("."):
            extension = f".{extension}"
        if extension not in EXTENSION_CATEGORY:
            raise MediaError("Unsupported file extension.")
    elif scope != "all":
        raise MediaError("Choose all files, a category, or a supported extension.")

    clauses, params = [], []
    if category:
        clauses.append("category = ?")
        params.append(category)
    if extension:
        clauses.append("extension = ?")
        params.append(extension)
    where = f" WHERE {' AND '.join(clauses)}" if clauses else ""
    moved: list[tuple[Path, Path]] = []

    with _file_operation_lock:
        try:
            with connect() as db:
                db.execute("BEGIN IMMEDIATE")
                rows = db.execute(f"SELECT id, path, size FROM media{where}", params).fetchall()
                for row in rows:
                    path = Path(row["path"]).resolve()
                    if not path.exists():
                        continue
                    if not path.is_file():
                        raise OSError(f"Media path is not a file: {path}")
                    tombstone = path.with_name(f".{path.name}.{uuid4().hex}.deleting")
                    os.replace(path, tombstone)
                    moved.append((path, tombstone))
                if rows:
                    db.executemany("DELETE FROM media WHERE id = ?", [(row["id"],) for row in rows])
                if scope == "all":
                    db.execute("DELETE FROM playlists")
        except Exception:
            for path, tombstone in reversed(moved):
                if tombstone.exists():
                    os.replace(tombstone, path)
            raise

        cleanup_errors = []
        for _path, tombstone in moved:
            try:
                tombstone.unlink(missing_ok=True)
            except OSError:
                cleanup_errors.append(tombstone.name)

    return {
        "deleted_count": len(rows),
        "deleted_size": sum(int(row["size"]) for row in rows),
        "cleanup_errors": cleanup_errors,
    }


def media_counts() -> dict:
    with connect() as db:
        category_rows = db.execute(
            "SELECT category, COUNT(*) AS count, COALESCE(SUM(size), 0) AS size "
            "FROM media GROUP BY category"
        ).fetchall()
        extension_rows = db.execute(
            "SELECT extension, COUNT(*) AS count, COALESCE(SUM(size), 0) AS size "
            "FROM media GROUP BY extension"
        ).fetchall()
    return {
        "total": sum(int(row["count"]) for row in category_rows),
        "categories": {
            row["category"]: {"count": int(row["count"]), "size": int(row["size"])}
            for row in category_rows
        },
        "extensions": {
            row["extension"]: {"count": int(row["count"]), "size": int(row["size"])}
            for row in extension_rows
        },
    }


def rename_media(media_id: int, requested_name: str) -> dict:
    with _file_operation_lock:
        with connect() as db:
            row = db.execute("SELECT * FROM media WHERE id = ?", (media_id,)).fetchone()
            if row is None:
                raise MediaError("Media item not found.")
            old_path = Path(row["path"]).resolve()
            if not old_path.is_file():
                raise MediaError("The media file is missing from storage.")
            new_name = f"{safe_stem(requested_name)}{row['extension']}"
            new_path = old_path.with_name(new_name)
            if new_path == old_path:
                return {"id": media_id, "filename": new_name, "name": Path(new_name).stem}
            if new_path.exists():
                raise MediaError("A file with that name already exists.")
            os.replace(old_path, new_path)
            try:
                db.execute(
                    "UPDATE media SET name=?, filename=?, path=? WHERE id=?",
                    (Path(new_name).stem, new_name, str(new_path), media_id),
                )
            except Exception:
                os.replace(new_path, old_path)
                raise
    return {"id": media_id, "filename": new_name, "name": Path(new_name).stem}


def storage_stats() -> tuple[int, int]:
    with connect() as db:
        count = db.execute("SELECT COUNT(*) FROM media").fetchone()[0]
        rows = db.execute("SELECT path, size FROM media").fetchall()
    used = 0
    for row in rows:
        try:
            used += Path(row["path"]).stat().st_size
        except OSError:
            used += int(row["size"])
    return used, count


def ensure_directories() -> None:
    root = Path(get_setting("storage_dir", "storage")).expanduser().resolve()
    for category in ALLOWED:
        (root / category).mkdir(parents=True, exist_ok=True)
    (root / "other").mkdir(parents=True, exist_ok=True)
