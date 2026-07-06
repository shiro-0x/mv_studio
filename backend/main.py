"""AI素材自動MV編集システム — FastAPI バックエンド。

起動方法:
    uvicorn backend.main:app --host 127.0.0.1 --port 8000
ブラウザで http://127.0.0.1:8000 を開く。
"""
from __future__ import annotations

import json
import shutil
from pathlib import Path

from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import jobs, store
from .audio_analysis import analyze_music
from .config import (
    ASPECT_RESOLUTIONS,
    AUDIO_EXTS,
    DEFAULT_FPS,
    FRONTEND_DIR,
    IMAGE_EXTS,
    VIDEO_EXTS,
)
from .media import MediaError, make_thumbnail, probe_image, probe_video
from .renderer import render_timeline
from .timeline import STYLE_PRESETS, generate_timeline

app = FastAPI(title="AI素材自動MV編集システム")


# ---------------------------------------------------------------- helpers

def _get_project_or_404(project_id: str) -> dict:
    project = store.load_project(project_id)
    if project is None:
        raise HTTPException(status_code=404, detail="プロジェクトが見つかりません")
    return project


def _save_upload(upload: UploadFile, dst: Path) -> None:
    with dst.open("wb") as f:
        shutil.copyfileobj(upload.file, f)


def _resolve_resolution(settings: dict) -> tuple[int, int]:
    res = settings.get("resolution")
    if res:
        try:
            w, h = (int(v) for v in str(res).lower().split("x"))
            if w > 0 and h > 0:
                return w, h
        except ValueError:
            pass
    return ASPECT_RESOLUTIONS.get(settings.get("aspect", "16:9"), ASPECT_RESOLUTIONS["16:9"])


# ---------------------------------------------------------------- schemas

class ProjectCreate(BaseModel):
    name: str = ""


class TagsUpdate(BaseModel):
    tags: list[str]


class SettingsUpdate(BaseModel):
    style: str | None = None
    aspect: str | None = None
    resolution: str | None = None
    fps: int | None = None
    transition_mode: str | None = None
    transition_seconds: float | None = None


class GenerateRequest(BaseModel):
    quality: str = "final"  # "preview" | "final"
    seed: int | None = None


# ---------------------------------------------------------------- meta

@app.get("/api/styles")
def get_styles() -> list[dict]:
    return [
        {
            "key": k,
            "label": v["label"],
            "fade_seconds": v.get("fade_seconds", 0.0),
        }
        for k, v in STYLE_PRESETS.items()
    ]


# ---------------------------------------------------------------- projects

@app.post("/api/projects")
def create_project(body: ProjectCreate) -> dict:
    return store.create_project(body.name)


@app.get("/api/projects")
def list_projects() -> list[dict]:
    return [
        {"id": p["id"], "name": p["name"], "created_at": p["created_at"]}
        for p in store.list_projects()
    ]


@app.get("/api/projects/{project_id}")
def get_project(project_id: str) -> dict:
    return _get_project_or_404(project_id)


# ---------------------------------------------------------------- uploads

@app.post("/api/projects/{project_id}/music")
def upload_music(project_id: str, file: UploadFile = File(...)) -> dict:
    project = _get_project_or_404(project_id)
    ext = Path(file.filename or "").suffix.lower()
    if ext not in AUDIO_EXTS:
        raise HTTPException(400, f"未対応の音声形式です: {ext}(MP3 / WAV / M4A に対応)")

    paths = store.project_paths(project_id)
    dst = paths["music"] / f"music{ext}"
    for old in paths["music"].glob("music.*"):
        old.unlink()
    _save_upload(file, dst)

    try:
        analysis = analyze_music(dst)
    except MediaError as exc:
        dst.unlink(missing_ok=True)
        raise HTTPException(400, f"楽曲を解析できませんでした: {exc}") from exc

    project["music"] = {
        "filename": file.filename,
        "path": str(dst),
        "duration": analysis["duration"],
        "analysis": analysis,
    }
    store.save_project(project)
    return {
        "filename": file.filename,
        "duration": analysis["duration"],
        "sections": analysis["sections"],
        "bpm": analysis.get("bpm"),
    }


@app.post("/api/projects/{project_id}/assets")
def upload_assets(project_id: str, files: list[UploadFile] = File(...)) -> dict:
    project = _get_project_or_404(project_id)
    paths = store.project_paths(project_id)
    added, errors = [], []

    for upload in files:
        name = upload.filename or "unknown"
        ext = Path(name).suffix.lower()
        if ext in VIDEO_EXTS:
            kind = "video"
        elif ext in IMAGE_EXTS:
            kind = "image"
        else:
            errors.append(f"{name}: 未対応の形式です")
            continue

        asset_id = store.new_id("ast")
        dst = paths["assets"] / f"{asset_id}{ext}"
        _save_upload(upload, dst)

        try:
            info = probe_video(dst) if kind == "video" else probe_image(dst)
        except MediaError:
            dst.unlink(missing_ok=True)
            errors.append(f"{name}: メディア情報を取得できませんでした")
            continue

        thumb = paths["thumbs"] / f"{asset_id}.jpg"
        has_thumb = make_thumbnail(dst, thumb, is_image=(kind == "image"))

        asset = {
            "id": asset_id,
            "filename": name,
            "path": str(dst),
            "kind": kind,
            "duration": round(info["duration"], 3),
            "width": info["width"],
            "height": info["height"],
            "tags": [],
            "thumb": f"/api/projects/{project_id}/thumbs/{asset_id}.jpg" if has_thumb else None,
        }
        project["assets"].append(asset)
        added.append(asset)

    store.save_project(project)
    return {"added": added, "errors": errors}


@app.get("/api/projects/{project_id}/thumbs/{name}")
def get_thumbnail(project_id: str, name: str) -> FileResponse:
    _get_project_or_404(project_id)
    path = store.project_paths(project_id)["thumbs"] / Path(name).name
    if not path.exists():
        raise HTTPException(404, "サムネイルが見つかりません")
    return FileResponse(path, media_type="image/jpeg")


@app.patch("/api/projects/{project_id}/assets/{asset_id}")
def update_asset_tags(project_id: str, asset_id: str, body: TagsUpdate) -> dict:
    project = _get_project_or_404(project_id)
    for asset in project["assets"]:
        if asset["id"] == asset_id:
            asset["tags"] = [t.strip() for t in body.tags if t.strip()]
            store.save_project(project)
            return asset
    raise HTTPException(404, "素材が見つかりません")


@app.delete("/api/projects/{project_id}/assets/{asset_id}")
def delete_asset(project_id: str, asset_id: str) -> dict:
    project = _get_project_or_404(project_id)
    for i, asset in enumerate(project["assets"]):
        if asset["id"] == asset_id:
            Path(asset["path"]).unlink(missing_ok=True)
            paths = store.project_paths(project_id)
            (paths["thumbs"] / f"{asset_id}.jpg").unlink(missing_ok=True)
            project["assets"].pop(i)
            store.save_project(project)
            return {"deleted": asset_id}
    raise HTTPException(404, "素材が見つかりません")


# ---------------------------------------------------------------- settings

@app.patch("/api/projects/{project_id}/settings")
def update_settings(project_id: str, body: SettingsUpdate) -> dict:
    project = _get_project_or_404(project_id)
    settings = project["settings"]
    if body.style is not None:
        if body.style not in STYLE_PRESETS:
            raise HTTPException(400, f"未対応のスタイルです: {body.style}")
        settings["style"] = body.style
    if body.aspect is not None:
        if body.aspect not in ASPECT_RESOLUTIONS:
            raise HTTPException(400, f"未対応のアスペクト比です: {body.aspect}")
        settings["aspect"] = body.aspect
        settings.pop("resolution", None)
    if body.resolution is not None:
        settings["resolution"] = body.resolution
    if body.fps is not None:
        if body.fps not in (24, 30, 60):
            raise HTTPException(400, "fps は 24 / 30 / 60 のいずれかを指定してください")
        settings["fps"] = body.fps
    if body.transition_mode is not None:
        if body.transition_mode not in ("auto", "off", "custom"):
            raise HTTPException(400, "transition_mode は auto / off / custom のいずれかを指定してください")
        settings["transition_mode"] = body.transition_mode
    if body.transition_seconds is not None:
        if body.transition_seconds < 0 or body.transition_seconds > 2.0:
            raise HTTPException(400, "transition_seconds は 0.0 〜 2.0 の範囲で指定してください")
        settings["transition_seconds"] = float(body.transition_seconds)
    store.save_project(project)
    return settings


# ---------------------------------------------------------------- generate

@app.post("/api/projects/{project_id}/generate")
def generate(project_id: str, body: GenerateRequest) -> dict:
    project = _get_project_or_404(project_id)
    if not project.get("music"):
        raise HTTPException(400, "先に楽曲をアップロードしてください")
    if not project["assets"]:
        raise HTTPException(400, "先に素材をアップロードしてください")
    if body.quality not in ("preview", "final"):
        raise HTTPException(400, "quality は preview または final を指定してください")
    if jobs.is_running(project_id):
        raise HTTPException(409, "既にレンダリングが実行中です")

    paths = store.project_paths(project_id)
    width, height = _resolve_resolution(project["settings"])
    ps = project["settings"]
    settings = {
        "style": ps.get("style", "chill"),
        "width": width,
        "height": height,
        "fps": ps.get("fps", DEFAULT_FPS),
        "transition_mode": ps.get("transition_mode", "auto"),
        "transition_seconds": ps.get("transition_seconds"),
    }
    music = project["music"]
    assets = list(project["assets"])
    assets_by_id = {a["id"]: a for a in assets}
    quality = body.quality
    out_path = paths["output"] / f"{quality}.mp4"

    def _task(progress) -> None:
        progress(0.0, "タイムラインを生成中")
        timeline = generate_timeline(music["analysis"], assets, settings, seed=body.seed)
        (paths["output"] / "timeline.json").write_text(
            json.dumps(timeline, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        render_timeline(
            timeline, assets_by_id, music["path"], out_path,
            work_dir=paths["work"], preview=(quality == "preview"),
            progress=progress,
        )

    return jobs.start_job(project_id, quality, _task)


@app.get("/api/projects/{project_id}/job")
def get_job(project_id: str) -> dict:
    job = jobs.get_job(project_id)
    if job is None:
        return {"status": "idle", "progress": 0.0, "message": ""}
    return job


@app.get("/api/projects/{project_id}/timeline")
def get_timeline(project_id: str) -> dict:
    _get_project_or_404(project_id)
    path = store.project_paths(project_id)["output"] / "timeline.json"
    if not path.exists():
        raise HTTPException(404, "タイムラインはまだ生成されていません")
    return json.loads(path.read_text(encoding="utf-8"))


@app.get("/api/projects/{project_id}/output/{quality}.mp4")
def get_output(project_id: str, quality: str) -> FileResponse:
    _get_project_or_404(project_id)
    if quality not in ("preview", "final"):
        raise HTTPException(404, "not found")
    path = store.project_paths(project_id)["output"] / f"{quality}.mp4"
    if not path.exists():
        raise HTTPException(404, "動画はまだ生成されていません")
    return FileResponse(path, media_type="video/mp4", filename=f"mv_{quality}.mp4")


# フロントエンド(最後にマウントして API を優先させる)
app.mount("/", StaticFiles(directory=str(FRONTEND_DIR), html=True), name="frontend")
