"""ffprobe / ffmpeg を使ったメディア情報取得ユーティリティ。"""
from __future__ import annotations

import json
import subprocess
from pathlib import Path


class MediaError(RuntimeError):
    pass


def ffprobe(path: str | Path) -> dict:
    """ffprobe でメディア情報を JSON として取得する。"""
    cmd = [
        "ffprobe", "-v", "error",
        "-show_format", "-show_streams",
        "-of", "json", str(path),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0:
        raise MediaError(f"ffprobe failed for {path}: {proc.stderr.strip()}")
    return json.loads(proc.stdout)


def probe_duration(path: str | Path) -> float:
    """メディアの長さ(秒)を返す。"""
    info = ffprobe(path)
    fmt = info.get("format", {})
    if "duration" in fmt:
        return float(fmt["duration"])
    for st in info.get("streams", []):
        if "duration" in st:
            return float(st["duration"])
    raise MediaError(f"duration not found: {path}")


def probe_video(path: str | Path) -> dict:
    """動画素材の基本情報(長さ・解像度)を返す。"""
    info = ffprobe(path)
    vstream = next(
        (s for s in info.get("streams", []) if s.get("codec_type") == "video"),
        None,
    )
    if vstream is None:
        raise MediaError(f"video stream not found: {path}")
    duration = 0.0
    fmt = info.get("format", {})
    if "duration" in fmt:
        duration = float(fmt["duration"])
    elif "duration" in vstream:
        duration = float(vstream["duration"])
    return {
        "duration": duration,
        "width": int(vstream.get("width", 0)),
        "height": int(vstream.get("height", 0)),
    }


def probe_image(path: str | Path) -> dict:
    """画像素材の解像度を返す。"""
    info = ffprobe(path)
    vstream = next(
        (s for s in info.get("streams", []) if s.get("codec_type") == "video"),
        None,
    )
    if vstream is None:
        raise MediaError(f"image stream not found: {path}")
    return {
        "duration": 0.0,
        "width": int(vstream.get("width", 0)),
        "height": int(vstream.get("height", 0)),
    }


def make_thumbnail(src: str | Path, dst: str | Path, is_image: bool, at: float = 1.0) -> bool:
    """一覧表示用のサムネイル JPEG を生成する。"""
    if is_image:
        cmd = ["ffmpeg", "-y", "-i", str(src)]
    else:
        cmd = ["ffmpeg", "-y", "-ss", str(at), "-i", str(src)]
    cmd += [
        "-frames:v", "1",
        "-vf", "scale=320:-2",
        "-q:v", "5",
        str(dst),
    ]
    proc = subprocess.run(cmd, capture_output=True)
    if proc.returncode != 0 and not is_image:
        # 冒頭 1 秒未満の動画では -ss 1 が失敗するため先頭フレームで再試行
        cmd = [
            "ffmpeg", "-y", "-i", str(src),
            "-frames:v", "1", "-vf", "scale=320:-2", "-q:v", "5", str(dst),
        ]
        proc = subprocess.run(cmd, capture_output=True)
    return proc.returncode == 0
