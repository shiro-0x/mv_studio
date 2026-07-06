"""FFmpeg によるレンダリング。

タイムラインのクリップを 1 本ずつ尺付きラベルに変換し、
filter_complex の xfade フィルタで連結してトランジションをかけ、
最後に暗転フェード + 楽曲合成で MP4 を出力する。
"""
from __future__ import annotations

import shlex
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
            "ffmpeg failed: " + " ".join(shlex.quote(c) for c in cmd)
            + "\n" + proc.stderr[-2000:]
        )


def _even(n: int) -> int:
    return n if n % 2 == 0 else n + 1


def _clip_input_args(clip: dict, asset: dict, fps: int) -> tuple[list[str], float]:
    """クリップ 1 本ぶんの ffmpeg input 引数と、入力尺を返す。

    入力尺: 動画はその cut_len、画像は入力がループしているので cut_len。
    """
    dur = clip["end"] - clip["start"]
    src = asset["path"]
    if asset["kind"] == "image":
        # -framerate を明示しないと画像入力は 25fps 扱いになり尺がずれる
        return (
            ["-loop", "1", "-framerate", str(fps), "-t", f"{dur:.3f}", "-i", src],
            dur,
        )
    if clip.get("loop"):
        # 素材がカット長より短い場合は無限ループ入力にして出力側で切る
        return (["-stream_loop", "-1", "-i", src], dur)
    return (["-ss", f"{clip['source_start']:.3f}", "-t", f"{dur:.3f}", "-i", src], dur)


def _clip_filter_chain(clip: dict, asset: dict, width: int, height: int,
                       fps: int) -> str:
    """クリップ 1 本ぶんの video filter を組み立てる。"""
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


def _parse_fade_seconds(timeline: dict) -> float:
    """タイムラインから一律のフェード秒数を取得(0 なら従来挙動)。"""
    val = timeline.get("transition_seconds")
    if val is None:
        return 0.0
    try:
        return max(0.0, float(val))
    except (TypeError, ValueError):
        return 0.0


def _clip_fade_duration(clip: dict) -> float:
    """クリップに紐づくフェード秒数(最後のクリップは 0)。"""
    t = clip.get("transition")
    if not t:
        return 0.0
    if t.get("type") != "xfade":
        return 0.0
    try:
        return max(0.0, float(t.get("duration", 0.0)))
    except (TypeError, ValueError):
        return 0.0


def render_timeline(timeline: dict, assets_by_id: dict[str, dict],
                    music_path: str | Path, out_path: str | Path,
                    work_dir: str | Path, preview: bool = False,
                    progress: ProgressCallback | None = None) -> None:
    """タイムラインを MP4 にレンダリングする。

    assets_by_id: asset_id → {kind, path, ...}

    アルゴリズム:
      - 各クリップを ffmpeg の input として登録し、scale/fps/setsar/format を通してラベル化
      - クリップ i と i+1 を xfade で重ねる
        offset = (クリップ i の end) - (フェード秒数)
      - 最終的に ending.fade_to_black_* で暗転をかけて楽曲と合成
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
    if not clips:
        raise RenderError("タイムラインにクリップが 1 つも入っていません")
    duration = float(timeline["music_duration"])
    fade = _parse_fade_seconds(timeline)
    ending = timeline["ending"]

    # ------------------------------------------------------------------
    # ffmpeg コマンド組み立て
    #   inputs:   music + 各クリップの素材 (asset を重複排除しつつ)
    #   出力:     MP4, h264+aac, 尺 = music_duration
    # ------------------------------------------------------------------
    cmd: list[str] = ["ffmpeg", "-y", "-v", "error"]
    cmd += ["-i", str(music_path)]

    # 素材 input を asset_id でユニーク化
    # asset_id → ffmpeg input index
    input_index: dict[str, int] = {}
    # クリップ i → input index
    clip_input_idx: list[int] = []

    # まず input を全て登録(同じ asset を複数クリップで使う場合は再登録しない)
    for clip in clips:
        asset = assets_by_id.get(clip["asset_id"])
        if asset is None:
            raise RenderError(f"asset not found: {clip['asset_id']}")
        if asset["id"] not in input_index:
            idx = 1 + len(input_index)  # 0 が music なので 1 始まり
            input_index[asset["id"]] = idx
            extra, _ = _clip_input_args(clip, asset, fps)
            cmd += extra
        clip_input_idx.append(input_index[asset["id"]])

    # filter_complex 文字列を組み立てる
    fc_parts: list[str] = []

    # 各クリップを「正規化済み映像ラベル v<i>」に加工
    chain = _clip_filter_chain(clips[0], assets_by_id[clips[0]["asset_id"]],
                               width, height, fps)
    fc_parts.append(f"[{clip_input_idx[0]}:v]{chain},setpts=PTS-STARTPTS[v0]")
    for i in range(1, len(clips)):
        chain = _clip_filter_chain(clips[i], assets_by_id[clips[i]["asset_id"]],
                                   width, height, fps)
        fc_parts.append(f"[{clip_input_idx[i]}:v]{chain},setpts=PTS-STARTPTS[v{i}]")

    # xfade 連鎖
    if fade > 0.0 and len(clips) > 1:
        prev_label = "v0"
        running_end = clips[0]["end"]
        for i in range(1, len(clips)):
            cur_label = f"v{i}"
            out_label = f"x{i}" if i < len(clips) - 1 else "vfinal"
            offset = running_end - fade
            # オフセットが負になると xfade が失敗するのでクランプ
            offset = max(offset, 0.0)
            fc_parts.append(
                f"[{prev_label}][{cur_label}]xfade=transition=fade:"
                f"duration={fade:.3f}:offset={offset:.3f}[{out_label}]"
            )
            prev_label = out_label
            running_end = clips[i]["end"] - (fade if i < len(clips) - 1 else 0.0)
        final_label = prev_label
    else:
        # フェードなし: concat で並べる
        concat_inputs = "".join(f"[v{i}]" for i in range(len(clips)))
        fc_parts.append(
            f"{concat_inputs}concat=n={len(clips)}:v=1:a=0[vfinal]"
        )
        final_label = "vfinal"

    # 暗転(ending)+ setsar/format
    fade_filter = (
        f"[{final_label}]tpad=stop_duration=2:color=black,"
        f"fade=t=out:st={ending['fade_to_black_start']:.3f}:"
        f"d={ending['fade_to_black_duration']:.3f},"
        "setsar=1,format=yuv420p[v]"
    )
    fc_parts.append(fade_filter)

    filter_complex = ";\n".join(fc_parts)
    cmd += ["-filter_complex", filter_complex]
    cmd += ["-map", "[v]", "-map", "0:a"]

    # 出力オプション
    cmd += [
        "-c:v", "libx264", "-preset", preset, "-crf", str(crf),
        "-c:a", "aac", "-b:a", "192k",
        "-t", f"{duration:.3f}",
        "-movflags", "+faststart",
        str(out_path),
    ]

    if progress:
        progress(0.0, "ffmpeg で書き出し中…")

    _run(cmd)

    if progress:
        progress(1.0, "完了")
