"""FFmpeg によるレンダリング。

タイムラインのクリップを 1 本ずつ MPEG-TS セグメントに変換し、
concat した映像に暗転フェードをかけ、楽曲と合成して MP4 を出力する。
"""
from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Callable

ProgressCallback = Callable[[float, str], None]


class RenderError(RuntimeError):
    pass


def _run(cmd: list[str]) -> None:
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0:
        raise RenderError(
            "ffmpeg failed: " + " ".join(cmd) + "\n" + proc.stderr[-2000:]
        )


def _even(n: int) -> int:
    return n if n % 2 == 0 else n + 1


def _clip_filter(clip: dict, asset: dict, width: int, height: int, fps: int) -> str:
    """クリップ 1 本分の video filter を組み立てる。"""
    cover = (
        f"scale={width}:{height}:force_original_aspect_ratio=increase,"
        f"crop={width}:{height}"
    )
    chain: list[str] = []

    if asset["kind"] == "image":
        # 静止画は少し大きめに引き伸ばしてからゆっくりズームイン(Ken Burns)
        zw, zh = _even(int(width * 1.3)), _even(int(height * 1.3))
        chain.append(
            f"scale={zw}:{zh}:force_original_aspect_ratio=increase,"
            f"crop={zw}:{zh}"
        )
        chain.append(
            "zoompan=z='min(1+0.0012*in,1.25)':d=1:"
            "x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':"
            f"s={width}x{height}:fps={fps}"
        )
    else:
        chain.append(cover)
        chain.append(f"fps={fps}")

    effect = clip.get("effect", "none")
    if effect == "hflip":
        chain.append("hflip")
    elif effect == "brighten":
        chain.append("eq=brightness=0.04")
    elif effect == "darken":
        chain.append("eq=brightness=-0.04")

    chain.append("setsar=1")
    chain.append("format=yuv420p")
    return ",".join(chain)


def _render_segment(clip: dict, asset: dict, seg_path: Path,
                    width: int, height: int, fps: int, preset: str, crf: int) -> None:
    dur = clip["end"] - clip["start"]
    src = asset["path"]
    cmd = ["ffmpeg", "-y", "-v", "error"]

    if asset["kind"] == "image":
        # -framerate を明示しないと画像入力は 25fps 扱いになり尺がずれる
        cmd += ["-loop", "1", "-framerate", str(fps), "-t", f"{dur:.3f}", "-i", src]
    elif clip.get("loop"):
        # 素材がカット長より短い場合は無限ループ入力にして出力側で切る
        cmd += ["-stream_loop", "-1", "-i", src]
    else:
        cmd += ["-ss", f"{clip['source_start']:.3f}", "-t", f"{dur:.3f}", "-i", src]

    cmd += [
        "-vf", _clip_filter(clip, asset, width, height, fps),
        "-t", f"{dur:.3f}",
        "-an",
        "-c:v", "libx264", "-preset", preset, "-crf", str(crf),
        "-f", "mpegts", str(seg_path),
    ]
    _run(cmd)


def render_timeline(timeline: dict, assets_by_id: dict[str, dict],
                    music_path: str | Path, out_path: str | Path,
                    work_dir: str | Path, preview: bool = False,
                    progress: ProgressCallback | None = None) -> None:
    """タイムラインを MP4 にレンダリングする。

    assets_by_id: asset_id → {kind, path, ...}
    """
    work = Path(work_dir)
    work.mkdir(parents=True, exist_ok=True)

    width, height = (int(v) for v in timeline["resolution"].split("x"))
    fps = int(timeline["fps"])
    if preview:
        width, height = _even(width // 3), _even(height // 3)
        preset, crf = "ultrafast", 30
    else:
        preset, crf = "medium", 20

    clips = timeline["clips"]
    total_steps = len(clips) + 1
    segment_files: list[Path] = []

    for i, clip in enumerate(clips):
        asset = assets_by_id.get(clip["asset_id"])
        if asset is None:
            raise RenderError(f"asset not found: {clip['asset_id']}")
        seg = work / f"seg_{i:04d}.ts"
        _render_segment(clip, asset, seg, width, height, fps, preset, crf)
        segment_files.append(seg)
        if progress:
            progress((i + 1) / total_steps, f"クリップをレンダリング中 ({i + 1}/{len(clips)})")

    # concat リスト
    list_file = work / "segments.txt"
    list_file.write_text(
        "".join(f"file '{p.as_posix()}'\n" for p in segment_files),
        encoding="utf-8",
    )

    ending = timeline["ending"]
    duration = float(timeline["music_duration"])
    # セグメントはフレーム境界で丸められ楽曲よりわずかに短くなり得るため、
    # 黒フレームで延長してから暗転をかけ、終端まで完全な黒を保証する
    fade = (
        "tpad=stop_duration=2:color=black,"
        f"fade=t=out:st={ending['fade_to_black_start']}:"
        f"d={ending['fade_to_black_duration']}"
    )

    if progress:
        progress(len(clips) / total_steps, "楽曲と合成して書き出し中")

    cmd = [
        "ffmpeg", "-y", "-v", "error",
        "-f", "concat", "-safe", "0", "-i", str(list_file),
        "-i", str(music_path),
        "-filter_complex", f"[0:v]{fade},format=yuv420p[v]",
        "-map", "[v]", "-map", "1:a",
        "-c:v", "libx264", "-preset", preset, "-crf", str(crf),
        "-c:a", "aac", "-b:a", "192k",
        "-t", f"{duration:.3f}",
        "-movflags", "+faststart",
        str(out_path),
    ]
    _run(cmd)

    for p in segment_files:
        p.unlink(missing_ok=True)
    list_file.unlink(missing_ok=True)

    if progress:
        progress(1.0, "完了")
