"""アプリケーション全体の設定値。"""
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"
PROJECTS_DIR = DATA_DIR / "projects"
FRONTEND_DIR = BASE_DIR / "frontend"

# アップロードを受け付ける拡張子
AUDIO_EXTS = {".mp3", ".wav", ".m4a"}
VIDEO_EXTS = {".mp4", ".mov", ".webm"}
IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp"}

# 終了演出(暗転)の長さ(秒)。楽曲が短い場合は自動で縮める。
FADE_OUT_SECONDS = 4.0

# アスペクト比ごとの本番解像度
ASPECT_RESOLUTIONS = {
    "16:9": (1920, 1080),
    "9:16": (1080, 1920),
    "1:1": (1080, 1080),
}

# プレビュー時の縮小率
PREVIEW_SCALE = 3

DEFAULT_FPS = 30

PROJECTS_DIR.mkdir(parents=True, exist_ok=True)
