"""スレッドベースの簡易バックグラウンドジョブ管理。

MVP ではプロジェクトごとに同時 1 ジョブとし、進捗をメモリ上で追跡する。
(将来 Celery / Redis Queue に置き換える想定の薄いインターフェース)
"""
from __future__ import annotations

import threading
import traceback
from typing import Callable

_jobs: dict[str, dict] = {}
_lock = threading.Lock()


def get_job(project_id: str) -> dict | None:
    with _lock:
        job = _jobs.get(project_id)
        return dict(job) if job else None


def is_running(project_id: str) -> bool:
    job = get_job(project_id)
    return bool(job and job["status"] == "running")


def start_job(project_id: str, kind: str,
              target: Callable[[Callable[[float, str], None]], None]) -> dict:
    """ジョブを開始する。target には progress(ratio, message) が渡される。"""
    with _lock:
        existing = _jobs.get(project_id)
        if existing and existing["status"] == "running":
            raise RuntimeError("このプロジェクトでは既にジョブが実行中です")
        job = {
            "project_id": project_id,
            "kind": kind,
            "status": "running",
            "progress": 0.0,
            "message": "開始しました",
            "error": None,
        }
        _jobs[project_id] = job

    def _progress(ratio: float, message: str) -> None:
        with _lock:
            j = _jobs.get(project_id)
            if j:
                j["progress"] = max(0.0, min(1.0, ratio))
                j["message"] = message

    def _run() -> None:
        try:
            target(_progress)
            with _lock:
                _jobs[project_id]["status"] = "done"
                _jobs[project_id]["progress"] = 1.0
                _jobs[project_id]["message"] = "完了"
        except Exception as exc:  # noqa: BLE001 - ジョブ失敗はステータスへ集約
            traceback.print_exc()
            with _lock:
                _jobs[project_id]["status"] = "error"
                _jobs[project_id]["error"] = str(exc)
                _jobs[project_id]["message"] = "エラーが発生しました"

    threading.Thread(target=_run, daemon=True).start()
    return get_job(project_id)  # type: ignore[return-value]
