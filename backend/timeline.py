"""タイムライン生成エンジン。

楽曲解析結果と素材一覧から、設計書 12 章の形式のタイムライン JSON を生成する。
- 楽曲セクションのエネルギーに応じてカット長を決める(編集スタイル別)
- スコアリングで素材を選び、同一素材の連続使用を防ぐ
- 短い素材は必要な長さまでループさせる
- 最後は暗転フェードで楽曲終了と同時に終わる
"""
from __future__ import annotations

import random

from .config import FADE_OUT_SECONDS

# 編集スタイルごとの、エネルギー帯域別カット長(秒)の範囲
STYLE_PRESETS: dict[str, dict] = {
    "chill": {
        "label": "チル",
        "cuts": {"low": (5.0, 10.0), "mid": (4.0, 8.0), "high": (3.0, 6.0)},
    },
    "lofi": {
        "label": "LOFI",
        "cuts": {"low": (4.0, 9.0), "mid": (3.5, 7.0), "high": (3.0, 6.0)},
    },
    "anime": {
        "label": "アニメMV",
        "cuts": {"low": (2.0, 5.0), "mid": (1.5, 4.0), "high": (1.0, 2.5)},
    },
    "edm": {
        "label": "EDM",
        "cuts": {"low": (1.5, 4.0), "mid": (1.0, 2.5), "high": (0.5, 1.5)},
    },
    "cinematic": {
        "label": "シネマティック",
        "cuts": {"low": (4.0, 8.0), "mid": (3.0, 7.0), "high": (3.0, 6.0)},
    },
    "fast_cut": {
        "label": "激しいカット割り",
        "cuts": {"low": (1.0, 3.0), "mid": (0.7, 2.0), "high": (0.5, 1.2)},
    },
    "slow_tempo": {
        "label": "スローテンポ",
        "cuts": {"low": (5.0, 10.0), "mid": (4.0, 9.0), "high": (4.0, 8.0)},
    },
}
DEFAULT_STYLE = "chill"

MIN_CLIP_SECONDS = 0.4

# タグとエネルギー帯域の対応(スコアリング用)
HIGH_ENERGY_TAGS = {"盛り上がり", "ダンス", "高エネルギー", "激しい", "動きが大きい"}
LOW_ENERGY_TAGS = {"静か", "背景", "低エネルギー", "抽象映像", "動きが少ない", "余韻"}

# ループ素材の機械的な繰り返しを隠すためのバリエーション演出
LOOP_VARIATION_EFFECTS = ["none", "hflip", "brighten", "darken"]

RECENT_PENALTY = [60.0, 30.0, 15.0]  # 直前 / 2 つ前 / 3 つ前に使った素材への減点


def _band(energy: float) -> str:
    if energy < 0.35:
        return "low"
    if energy < 0.65:
        return "mid"
    return "high"


def _section_at(sections: list[dict], t: float) -> dict:
    for sec in sections:
        if sec["start"] <= t < sec["end"]:
            return sec
    return sections[-1]


def _score_asset(asset: dict, band: str, recent_ids: list[str],
                 use_counts: dict[str, int], rng: random.Random) -> float:
    """楽曲セクションとの相性スコア。大きいほど採用されやすい。"""
    score = rng.uniform(0.0, 10.0)

    # 連続使用・直近使用のペナルティ
    for i, rid in enumerate(recent_ids[:len(RECENT_PENALTY)]):
        if asset["id"] == rid:
            score -= RECENT_PENALTY[i]

    # 未使用ボーナス
    if use_counts.get(asset["id"], 0) == 0:
        score += 25.0

    # タグ一致度
    tags = set(asset.get("tags", []))
    if band == "high":
        if tags & HIGH_ENERGY_TAGS:
            score += 30.0
        if tags & LOW_ENERGY_TAGS:
            score -= 20.0
    elif band == "low":
        if tags & LOW_ENERGY_TAGS:
            score += 30.0
        if tags & HIGH_ENERGY_TAGS:
            score -= 20.0

    # 盛り上がり区間で静止画ばかりになるのを避ける
    if asset["kind"] == "image":
        score += 5.0 if band == "low" else (-25.0 if band == "high" else -5.0)

    return score


def _pick_asset(assets: list[dict], band: str, recent_ids: list[str],
                use_counts: dict[str, int], rng: random.Random) -> dict:
    scored = [
        (_score_asset(a, band, recent_ids, use_counts, rng), a) for a in assets
    ]
    scored.sort(key=lambda x: x[0], reverse=True)
    best = scored[0][1]
    # 素材が 2 つ以上あれば直前と同じ素材は採用しない
    if len(assets) > 1 and recent_ids and best["id"] == recent_ids[0]:
        best = scored[1][1]
    return best


def _plan_source(asset: dict, cut_len: float, rng: random.Random) -> dict:
    """カット長に対する素材の使い方(切り出し位置・ループ)を決める。"""
    if asset["kind"] == "image":
        return {
            "source_start": 0.0,
            "source_end": round(cut_len, 3),
            "loop": False,
            "effect": "slow_zoom_in",
        }

    src_dur = float(asset.get("duration") or 0.0)
    if src_dur >= cut_len + 0.05:
        max_start = max(src_dur - cut_len - 0.05, 0.0)
        start = rng.uniform(0.0, max_start)
        return {
            "source_start": round(start, 3),
            "source_end": round(start + cut_len, 3),
            "loop": False,
            "effect": "none",
        }

    # 素材が足りない場合はループで埋め、バリエーション演出を加える
    return {
        "source_start": 0.0,
        "source_end": round(cut_len, 3),
        "loop": True,
        "effect": rng.choice(LOOP_VARIATION_EFFECTS),
    }


def generate_timeline(music: dict, assets: list[dict], settings: dict,
                      seed: int | None = None) -> dict:
    """タイムライン JSON を生成する。

    music: audio_analysis.analyze_music() の結果
    assets: store のアセット一覧(id / kind / duration / tags)
    settings: style / width / height / fps
    """
    if not assets:
        raise ValueError("素材が 1 つもアップロードされていません")

    rng = random.Random(seed)
    duration = float(music["duration"])
    sections = music.get("sections") or [
        {"type": "verse", "start": 0.0, "end": duration, "energy": 0.5}
    ]
    style_key = settings.get("style", DEFAULT_STYLE)
    style = STYLE_PRESETS.get(style_key, STYLE_PRESETS[DEFAULT_STYLE])

    fade_dur = min(FADE_OUT_SECONDS, max(duration * 0.25, 1.0))
    fade_start = max(duration - fade_dur, 0.0)

    clips: list[dict] = []
    recent_ids: list[str] = []
    use_counts: dict[str, int] = {}
    cursor = 0.0

    while cursor < duration - 1e-6:
        section = _section_at(sections, cursor)
        band = _band(section["energy"])
        lo, hi = style["cuts"][band]
        cut_len = rng.uniform(lo, hi)

        # セクション境界・楽曲終端に合わせて調整
        remaining_in_section = section["end"] - cursor
        remaining_total = duration - cursor
        cut_len = min(cut_len, remaining_total)
        if 0 < remaining_in_section < cut_len + MIN_CLIP_SECONDS:
            cut_len = min(remaining_in_section, remaining_total)
        # 終端に極端に短い端切れが残らないようにする
        if remaining_total - cut_len < MIN_CLIP_SECONDS:
            cut_len = remaining_total
        cut_len = max(cut_len, min(MIN_CLIP_SECONDS, remaining_total))

        asset = _pick_asset(assets, band, recent_ids, use_counts, rng)
        source = _plan_source(asset, cut_len, rng)

        clips.append({
            "asset_id": asset["id"],
            "start": round(cursor, 3),
            "end": round(cursor + cut_len, 3),
            "section": section["type"],
            **source,
        })

        use_counts[asset["id"]] = use_counts.get(asset["id"], 0) + 1
        recent_ids.insert(0, asset["id"])
        del recent_ids[len(RECENT_PENALTY):]
        cursor += cut_len

    # 丸め誤差の補正: 最後のクリップを楽曲終端ちょうどに合わせる
    last = clips[-1]
    delta = round(duration - last["end"], 3)
    if delta != 0:
        last["end"] = round(duration, 3)
        last["source_end"] = round(last["source_end"] + delta, 3)

    return {
        "music_duration": round(duration, 3),
        "style": style_key,
        "resolution": f"{settings['width']}x{settings['height']}",
        "fps": settings.get("fps", 30),
        "bpm": music.get("bpm"),
        "clips": clips,
        "ending": {
            "fade_to_black_start": round(fade_start, 3),
            "fade_to_black_duration": round(fade_dur, 3),
        },
    }
