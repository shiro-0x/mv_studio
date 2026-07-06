"""プロジェクト・素材のローカルファイル永続化。

data/projects/<project_id>/
    project.json   … プロジェクトメタデータ(素材一覧・楽曲情報・設定)
    music/         … 楽曲ファイル
    assets/        … 素材ファイル
    thumbs/        … サムネイル
    work/          … レンダリング中間ファイル
    output/        … 完成 MP4・タイムライン JSON
"""
from __future__ import annotations

import json
import threading
import time
import uuid
from pathlib import Path

from .config import PROJECTS_DIR

_lock = threading.Lock()


def _project_dir(project_id: str) -> Path:
    return PROJECTS_DIR / project_id


def _meta_path(project_id: str) -> Path:
    return _project_dir(project_id) / "project.json"


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:10]}"


def create_project(name: str = "") -> dict:
    project_id = new_id("prj")
    pdir = _project_dir(project_id)
    for sub in ("music", "assets", "thumbs", "work", "output"):
        (pdir / sub).mkdir(parents=True, exist_ok=True)
    project = {
        "id": project_id,
        "name": name or f"MVプロジェクト {time.strftime('%Y-%m-%d %H:%M')}",
        "created_at": time.time(),
        "music": None,      # {filename, path, analysis}
        "assets": [],       # [{id, filename, path, kind, duration, width, height, tags, thumb}]
        "settings": {
            "style": "chill",
            "aspect": "16:9",
            "fps": 30,
            "transition_mode": "auto",   # "auto" | "off" | "custom"
            "transition_seconds": None,  # custom 時の秒数(None ならスタイル既定)
        },
    }
    save_project(project)
    return project


def save_project(project: dict) -> None:
    with _lock:
        _meta_path(project["id"]).write_text(
            json.dumps(project, ensure_ascii=False, indent=2), encoding="utf-8"
        )


def load_project(project_id: str) -> dict | None:
    path = _meta_path(project_id)
    if not path.exists():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def list_projects() -> list[dict]:
    projects = []
    if PROJECTS_DIR.exists():
        for meta in PROJECTS_DIR.glob("*/project.json"):
            try:
                projects.append(json.loads(meta.read_text(encoding="utf-8")))
            except (json.JSONDecodeError, OSError):
                continue
    projects.sort(key=lambda p: p.get("created_at", 0), reverse=True)
    return projects


def project_paths(project_id: str) -> dict[str, Path]:
    pdir = _project_dir(project_id)
    return {
        "root": pdir,
        "music": pdir / "music",
        "assets": pdir / "assets",
        "thumbs": pdir / "thumbs",
        "work": pdir / "work",
        "output": pdir / "output",
    }
