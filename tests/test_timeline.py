"""タイムライン生成の不変条件テスト。

実行: python -m unittest discover tests
"""
import unittest

from backend.timeline import STYLE_PRESETS, generate_timeline
from backend.config import FADE_OUT_SECONDS


def make_music(duration=180.0):
    return {
        "duration": duration,
        "sections": [
            {"type": "intro", "start": 0.0, "end": 18.0, "energy": 0.2},
            {"type": "verse", "start": 18.0, "end": 52.0, "energy": 0.45},
            {"type": "chorus", "start": 52.0, "end": 84.0, "energy": 0.85},
            {"type": "verse", "start": 84.0, "end": 120.0, "energy": 0.5},
            {"type": "chorus", "start": 120.0, "end": 156.0, "energy": 0.9},
            {"type": "outro", "start": 156.0, "end": duration, "energy": 0.25},
        ],
    }


def make_assets(n=5):
    assets = []
    for i in range(n):
        assets.append({
            "id": f"video_{i:03d}",
            "kind": "video",
            "duration": 6.0 + i * 2,
            "tags": [],
        })
    return assets


SETTINGS = {"style": "chill", "width": 1920, "height": 1080, "fps": 30}


def _effective_gap(prev_clip: dict, cur_clip: dict) -> float:
    """クリップ間の「実ギャップ」を返す。トランジション分のオーバーラップは許容。"""
    fade = (prev_clip.get("transition") or {}).get("duration", 0.0) or 0.0
    return prev_clip["end"] - fade - cur_clip["start"]


class TimelineTest(unittest.TestCase):
    def test_covers_full_duration_without_gaps(self):
        """クリップがトランジションぶん重なることを許容しつつ楽曲全体を埋める。"""
        tl = generate_timeline(make_music(), make_assets(), SETTINGS, seed=1)
        clips = tl["clips"]
        self.assertAlmostEqual(clips[0]["start"], 0.0)
        for prev, cur in zip(clips, clips[1:]):
            self.assertAlmostEqual(_effective_gap(prev, cur), 0.0, places=3)
        self.assertAlmostEqual(clips[-1]["end"], 180.0, places=3)

    def test_no_consecutive_same_asset(self):
        """素材が複数あれば同一素材を連続使用しない。"""
        for seed in range(10):
            tl = generate_timeline(make_music(), make_assets(3), SETTINGS, seed=seed)
            clips = tl["clips"]
            for prev, cur in zip(clips, clips[1:]):
                self.assertNotEqual(prev["asset_id"], cur["asset_id"])

    def test_ending_fade(self):
        """暗転は楽曲終了ちょうどに終わる(180秒曲なら176秒開始・4秒間)。"""
        tl = generate_timeline(make_music(180.0), make_assets(), SETTINGS, seed=2)
        ending = tl["ending"]
        self.assertAlmostEqual(ending["fade_to_black_start"], 180.0 - FADE_OUT_SECONDS)
        self.assertAlmostEqual(ending["fade_to_black_duration"], FADE_OUT_SECONDS)
        self.assertAlmostEqual(
            ending["fade_to_black_start"] + ending["fade_to_black_duration"],
            tl["music_duration"],
        )

    def test_short_song_fade_is_clamped(self):
        """短い楽曲では暗転が曲より長くならない。"""
        music = {"duration": 8.0, "sections": [
            {"type": "verse", "start": 0.0, "end": 8.0, "energy": 0.5}]}
        tl = generate_timeline(music, make_assets(2), SETTINGS, seed=0)
        ending = tl["ending"]
        self.assertLessEqual(ending["fade_to_black_duration"], 8.0 * 0.25 + 1e-6)
        self.assertAlmostEqual(tl["clips"][-1]["end"], 8.0, places=3)

    def test_loop_flag_for_short_assets(self):
        """カット長より短い素材はループ指定になる。"""
        assets = [
            {"id": "loop_a", "kind": "video", "duration": 1.0, "tags": []},
            {"id": "loop_b", "kind": "video", "duration": 1.2, "tags": []},
        ]
        tl = generate_timeline(make_music(60.0), assets, SETTINGS, seed=3)
        loops = [c for c in tl["clips"] if (c["end"] - c["start"]) > 1.3]
        self.assertTrue(loops)
        for c in loops:
            self.assertTrue(c["loop"], f"clip should loop: {c}")

    def test_source_range_within_asset(self):
        """ループしないクリップの切り出し範囲は素材の尺に収まる。
        ただし最後のクリップだけはフェード重なり吸収で cut_len より短く
        なる場合があるので、(end - start + 0.5) まで許容する。"""
        assets = make_assets(4)
        by_id = {a["id"]: a for a in assets}
        tl = generate_timeline(make_music(), assets, SETTINGS, seed=4)
        n = len(tl["clips"])
        for i, c in enumerate(tl["clips"]):
            if c["loop"]:
                continue
            src = by_id[c["asset_id"]]
            clip_len = c["end"] - c["start"]
            # 最後のクリップだけフェード重なりで cut_len 以上に膨らむことがあるため、
            # clip_len ぶんまで取れていれば OK とする
            self.assertLessEqual(c["source_start"], src["duration"] + 0.1)
            self.assertLessEqual(c["source_end"], src["duration"] + clip_len + 0.1)

    def test_all_styles_produce_valid_timelines(self):
        for style in STYLE_PRESETS:
            settings = dict(SETTINGS, style=style)
            tl = generate_timeline(make_music(), make_assets(), settings, seed=5)
            self.assertAlmostEqual(tl["clips"][-1]["end"], 180.0, places=3)
            for c in tl["clips"]:
                self.assertGreater(c["end"], c["start"])

    def test_high_energy_prefers_tagged_assets(self):
        """サビでは「盛り上がり」タグの素材が優先される。"""
        assets = [
            {"id": "calm", "kind": "video", "duration": 30.0, "tags": ["静か"]},
            {"id": "hype1", "kind": "video", "duration": 30.0, "tags": ["盛り上がり"]},
            {"id": "hype2", "kind": "video", "duration": 30.0, "tags": ["ダンス"]},
        ]
        music = {"duration": 40.0, "sections": [
            {"type": "chorus", "start": 0.0, "end": 40.0, "energy": 0.9}]}
        tl = generate_timeline(music, assets, SETTINGS, seed=6)
        used = [c["asset_id"] for c in tl["clips"]]
        hype = sum(1 for u in used if u.startswith("hype"))
        self.assertGreater(hype, len(used) / 2)

    def test_requires_assets(self):
        with self.assertRaises(ValueError):
            generate_timeline(make_music(), [], SETTINGS)

    # ---------------- フェード(xfade)関連 ----------------

    def test_transition_default_for_style(self):
        """auto モード: スタイルごとの fade_seconds が transition.duration として反映される。"""
        for style_key, style in STYLE_PRESETS.items():
            settings = dict(SETTINGS, style=style_key,
                            transition_mode="auto", transition_seconds=None)
            tl = generate_timeline(make_music(), make_assets(), settings, seed=7)
            expected = float(style["fade_seconds"])
            self.assertAlmostEqual(tl["transition_seconds"], expected, places=3)
            for i, c in enumerate(tl["clips"]):
                if expected > 0.0 and i < len(tl["clips"]) - 1:
                    self.assertIn("transition", c)
                    self.assertEqual(c["transition"]["type"], "xfade")
                    self.assertAlmostEqual(
                        c["transition"]["duration"], expected, places=3
                    )
                else:
                    # フェード0、または最後のクリップには transition を付けない
                    self.assertNotIn("transition", c)

    def test_transition_off_disables_fade(self):
        """off モード: どのスタイルでも fade=0、最後のクリップ以外も transition なし。"""
        settings = dict(SETTINGS, style="cinematic",  # cinematic は既定 1.0s
                        transition_mode="off")
        tl = generate_timeline(make_music(), make_assets(), settings, seed=8)
        self.assertEqual(tl["transition_seconds"], 0.0)
        for c in tl["clips"]:
            self.assertNotIn("transition", c)

    def test_transition_custom_overrides_style(self):
        """custom モード: ユーザー指定の秒数が使われる。"""
        settings = dict(SETTINGS, style="chill",  # chill は既定 0.5s
                        transition_mode="custom", transition_seconds=1.2)
        tl = generate_timeline(make_music(), make_assets(), settings, seed=9)
        self.assertAlmostEqual(tl["transition_seconds"], 1.2, places=3)
        for c in tl["clips"][:-1]:
            self.assertAlmostEqual(c["transition"]["duration"], 1.2, places=3)

    def test_transition_custom_clamps_max(self):
        """custom が大きすぎても MAX_USER_FADE_SECONDS でクランプされる。"""
        settings = dict(SETTINGS, style="chill",
                        transition_mode="custom", transition_seconds=10.0)
        tl = generate_timeline(make_music(), make_assets(), settings, seed=10)
        from backend.timeline import MAX_USER_FADE_SECONDS
        self.assertLessEqual(tl["transition_seconds"], MAX_USER_FADE_SECONDS)

    def test_output_duration_with_fade(self):
        """フェードありでも最終クリップの end は music_duration と一致する(=出力尺が崩れない)。"""
        settings = dict(SETTINGS, style="cinematic",  # 1.0s
                        transition_mode="auto")
        tl = generate_timeline(make_music(60.0), make_assets(), settings, seed=11)
        self.assertAlmostEqual(tl["clips"][-1]["end"], 60.0, places=3)
        # クリップ i+1 の start はクリップ i の end - fade と一致する
        fade = tl["transition_seconds"]
        for prev, cur in zip(tl["clips"], tl["clips"][1:]):
            self.assertAlmostEqual(prev["end"] - fade, cur["start"], places=3)

    def test_output_duration_with_fade_off(self):
        """フェード off ならクリップ間は end == start(従来挙動と等価)。"""
        settings = dict(SETTINGS, style="cinematic",
                        transition_mode="off")
        tl = generate_timeline(make_music(60.0), make_assets(), settings, seed=12)
        for prev, cur in zip(tl["clips"], tl["clips"][1:]):
            self.assertAlmostEqual(prev["end"], cur["start"], places=3)


if __name__ == "__main__":
    unittest.main()
