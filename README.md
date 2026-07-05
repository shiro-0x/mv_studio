# 🎬 AI素材自動MV編集システム

AI生成した動画・画像素材と楽曲をブラウザからアップロードするだけで、
楽曲の長さ・盛り上がりを解析し、自動的にMV形式へ編集して MP4 を出力するシステム。

## 特徴(MVP)

- 楽曲アップロード(MP3 / WAV / M4A)と尺・エネルギー解析
- 複数の動画(MP4 / MOV / WebM)・画像(PNG / JPG / WebP)素材アップロード
- 素材ごとのタグ設定(静か / 盛り上がり / ダンス など)
- 編集スタイルプリセット(チル / LOFI / アニメMV / EDM / シネマティック / 激しいカット割り / スローテンポ)
- 楽曲の盛り上がり(エネルギー)に応じたカット長の自動調整
- スコアリングによる素材選択(同一素材の連続使用防止・未使用ボーナス・タグ一致)
- 短い素材の自動ループ(反転・明暗のバリエーション演出つき)
- 静止画は Ken Burns(スローズーム)で動画化
- 最後 4 秒の暗転フェードで楽曲終了と同時に終了(尺は楽曲と完全一致)
- 16:9 / 9:16 / 1:1、解像度・フレームレート指定
- 低解像度プレビュー生成と高画質本番レンダリング
- 編集タイムライン JSON の出力

## 必要環境

- Python 3.10+
- FFmpeg(`ffmpeg` / `ffprobe` が PATH にあること)

```bash
# Ubuntu / Debian
sudo apt install ffmpeg
# macOS
brew install ffmpeg
```

## セットアップと起動

```bash
pip install -r requirements.txt
uvicorn backend.main:app --host 127.0.0.1 --port 8000
```

ブラウザで <http://127.0.0.1:8000> を開く。

### 使い方

1. 楽曲ファイルをドロップ(尺・構成が自動解析される)
2. 動画・画像素材をまとめてドロップ
3. 必要なら素材にタグを付ける(サビで使いたい素材に「盛り上がり」など)
4. 編集スタイル・アスペクト比・解像度・fps を選択
5. 「プレビュー生成」で確認 → 「本番レンダリング」で高画質MP4を出力

## テスト

```bash
python -m unittest discover tests -v
```

## アーキテクチャ

```
frontend/          ブラウザUI(静的HTML/JS、FastAPIが配信)
backend/
  main.py          FastAPI ルート(アップロード/設定/生成/進捗/ダウンロード)
  audio_analysis.py 楽曲解析(ffmpegでPCMデコード→RMSエネルギー→セクション抽出)
  timeline.py      タイムライン生成エンジン(スタイル別カット長・素材スコアリング)
  renderer.py      FFmpegレンダリング(クリップ→TSセグメント→concat→暗転→楽曲合成)
  store.py         プロジェクト永続化(data/projects/ 以下にJSON+ファイル)
  jobs.py          スレッドベースのバックグラウンドジョブ・進捗管理
data/projects/<id>/  アップロード素材・タイムラインJSON・出力MP4
```

### 楽曲解析について

外部の重い依存を避けるため、ffmpeg で PCM にデコードして 0.5 秒窓の RMS
エネルギー曲線を計算し、盛り上がり(chorus)/静か(intro・break・outro)/
通常(verse)のセクションを抽出しています。
`librosa` をインストールすると BPM・ビート位置の解析が自動で有効になります
(将来のビート同期カットの布石)。

### タイムライン JSON(出力例)

```json
{
  "music_duration": 180.0,
  "resolution": "1920x1080",
  "fps": 30,
  "clips": [
    {"asset_id": "ast_xxx", "start": 0.0, "end": 8.0,
     "source_start": 0.0, "source_end": 8.0, "loop": false, "effect": "none"}
  ],
  "ending": {"fade_to_black_start": 176.0, "fade_to_black_duration": 4.0}
}
```

## 今後の拡張(設計書 14 章)

- ビート同期カット(librosa のビート位置にカットをスナップ)
- サビ検出の高度化、歌詞表示・自動字幕
- CLIP / YOLO による素材の自動タグ付け
- タイムライン手動編集UI、素材の固定・除外
- 横MVと縦ショートの同時生成
- Celery / Redis Queue・PostgreSQL・S3 への置き換え(jobs.py / store.py が差し替えポイント)
