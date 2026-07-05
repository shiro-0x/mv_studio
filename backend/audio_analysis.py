"""楽曲解析。

外部の重い依存(librosa 等)を使わず、ffmpeg で PCM にデコードして
RMS エネルギー曲線を計算し、盛り上がり/静かな区間をセクションとして抽出する。
librosa が導入されている環境では BPM とビート位置も追加で解析する。
"""
from __future__ import annotations

import array
import math
import subprocess
from pathlib import Path

from .media import MediaError, probe_duration

SAMPLE_RATE = 8000
WINDOW_SECONDS = 0.5
SMOOTH_WINDOWS = 5          # 移動平均の幅(±2 窓)
MIN_SECTION_SECONDS = 6.0   # これより短いセクションは隣へ併合

LOW_THRESHOLD = 0.35
HIGH_THRESHOLD = 0.65


def _decode_pcm(path: str | Path) -> array.array:
    """ffmpeg でモノラル 8kHz s16le に変換して生サンプルを得る。"""
    cmd = [
        "ffmpeg", "-v", "error", "-i", str(path),
        "-ac", "1", "-ar", str(SAMPLE_RATE), "-f", "s16le", "-",
    ]
    proc = subprocess.run(cmd, capture_output=True)
    if proc.returncode != 0:
        raise MediaError(f"audio decode failed: {proc.stderr.decode(errors='replace')}")
    samples = array.array("h")
    usable = len(proc.stdout) - (len(proc.stdout) % 2)
    samples.frombytes(proc.stdout[:usable])
    return samples


def _energy_curve(samples: array.array) -> list[float]:
    """0.5 秒窓ごとの RMS を計算し、平滑化して 0〜1 に正規化する。"""
    win = int(SAMPLE_RATE * WINDOW_SECONDS)
    rms: list[float] = []
    for i in range(0, max(len(samples) - win + 1, 1), win):
        chunk = samples[i:i + win]
        if not chunk:
            break
        acc = 0.0
        for s in chunk:
            acc += s * s
        rms.append(math.sqrt(acc / len(chunk)))
    if not rms:
        return []

    half = SMOOTH_WINDOWS // 2
    smoothed = []
    for i in range(len(rms)):
        lo, hi = max(0, i - half), min(len(rms), i + half + 1)
        smoothed.append(sum(rms[lo:hi]) / (hi - lo))

    peak = max(smoothed)
    if peak <= 0:
        return [0.0] * len(smoothed)
    return [v / peak for v in smoothed]


def _band(energy: float) -> str:
    if energy < LOW_THRESHOLD:
        return "low"
    if energy < HIGH_THRESHOLD:
        return "mid"
    return "high"


def _build_sections(curve: list[float], duration: float) -> list[dict]:
    """エネルギー帯域の連続区間をセクションにまとめる。"""
    if not curve:
        return [{"type": "verse", "start": 0.0, "end": duration, "energy": 0.5}]

    # 窓ごとの帯域 → 連続区間へ
    runs: list[dict] = []
    for i, e in enumerate(curve):
        band = _band(e)
        t = i * WINDOW_SECONDS
        if runs and runs[-1]["band"] == band:
            runs[-1]["end"] = t + WINDOW_SECONDS
            runs[-1]["energies"].append(e)
        else:
            runs.append({
                "band": band,
                "start": t,
                "end": t + WINDOW_SECONDS,
                "energies": [e],
            })

    # 短すぎる区間は前の区間へ併合
    merged: list[dict] = []
    for run in runs:
        if merged and (run["end"] - run["start"]) < MIN_SECTION_SECONDS:
            merged[-1]["end"] = run["end"]
            merged[-1]["energies"].extend(run["energies"])
        else:
            merged.append(run)
    # 先頭区間が短い場合は次の区間へ吸収
    if len(merged) >= 2 and (merged[0]["end"] - merged[0]["start"]) < MIN_SECTION_SECONDS:
        merged[1]["start"] = merged[0]["start"]
        merged[1]["energies"] = merged[0]["energies"] + merged[1]["energies"]
        merged.pop(0)

    sections = []
    for idx, run in enumerate(merged):
        avg = sum(run["energies"]) / len(run["energies"])
        band = _band(avg)
        if band == "high":
            stype = "chorus"
        elif band == "mid":
            stype = "verse"
        else:
            if idx == 0:
                stype = "intro"
            elif idx == len(merged) - 1:
                stype = "outro"
            else:
                stype = "break"
        sections.append({
            "type": stype,
            "start": round(run["start"], 3),
            "end": round(run["end"], 3),
            "energy": round(avg, 3),
        })

    # 末尾を楽曲の実尺にそろえる
    sections[-1]["end"] = round(duration, 3)
    sections[0]["start"] = 0.0
    return sections


def _try_librosa(path: str | Path) -> dict:
    """librosa がある場合のみ BPM / ビート位置を解析する(任意機能)。"""
    try:
        import librosa  # type: ignore
    except ImportError:
        return {"bpm": None, "beats": []}
    try:
        y, sr = librosa.load(str(path), sr=22050, mono=True)
        tempo, frames = librosa.beat.beat_track(y=y, sr=sr)
        beats = librosa.frames_to_time(frames, sr=sr).tolist()
        return {"bpm": round(float(tempo), 1), "beats": [round(b, 3) for b in beats]}
    except Exception:
        return {"bpm": None, "beats": []}


def analyze_music(path: str | Path) -> dict:
    """楽曲ファイルを解析し、尺・エネルギー曲線・セクションを返す。"""
    duration = probe_duration(path)
    samples = _decode_pcm(path)
    curve = _energy_curve(samples)
    sections = _build_sections(curve, duration)
    result = {
        "duration": round(duration, 3),
        "sections": sections,
        "energy_window_seconds": WINDOW_SECONDS,
        "energy_curve": [round(v, 4) for v in curve],
    }
    result.update(_try_librosa(path))
    return result
