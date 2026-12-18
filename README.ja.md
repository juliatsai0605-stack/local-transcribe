<div align="center">

<img src="icon.png" width="96" alt="local-transcribe アイコン">

# local-transcribe（錄音轉稿工具）

**授業・会議・多言語会議の録音を、自分の Windows パソコンで文字起こし。音声は外部に送信しません。**

[繁體中文](README.md) ｜ [English](README.en.md) ｜ 日本語

</div>

![メイン画面（簡易モード）](docs/images/simple-mode.png)

> 画面表示は繁体字中国語です。台湾華語、中国語と英語の混在、英語に対応し、「跨國會議（国際会議）」モードでは他の言語も自動判別します（日本語・韓国語・ベトナム語・インドネシア語・タイ語でテスト済み）。

## 概要

Windows 用のデスクトップツールです。録音するか音声ファイルを入れると、文字起こし、字幕、要約、「聞き直しリスト」を作成します。

- **台湾華語に強い**：中国語と中英混在は MediaTek Research の [Breeze-ASR-25](https://huggingface.co/MediaTek-Research/Breeze-ASR-25)、英語は OpenAI Whisper large-v3。
- **2 モデル照合**（品質優先）：2 つのモデルで書き起こし、食い違う箇所をタイムスタンプ付きの聞き直しリストにまとめます。
- **リアルタイム字幕**：話してから約 1〜2 秒で表示。
- **3 つの場面**：授業、会議（話者 A・B・C の区別）、国際会議（文ごとの言語判別、繁体字中国語への翻訳も可）。
- **AI に質問・要約**：既定はローカルの [LM Studio](https://lmstudio.ai/) なので文字も外に出ません。ログイン済みの Claude Code などの CLI も選べます。
- **公務モード**：ワンクリックでクラウド AI をすべて無効にします。
- **出力**：Word（.docx）、テキスト、SRT 字幕。

## 動作環境

| 項目 | 最低 | 推奨 |
|---|---|---|
| OS | Windows 10／11（64 ビット） | Windows 11 |
| メモリ | 16 GB | 32 GB |
| GPU | なくても可（CPU は 5〜10 倍遅い） | NVIDIA GPU、VRAM 6 GB 以上 |
| ディスク | 空き約 15 GB（インストール後は約 10 GB） | SSD |
| ソフト | [Python 3.12](https://www.python.org/downloads/) | 要約・翻訳・AI 質問には [LM Studio](https://lmstudio.ai/) と `qwen/qwen3.5-9b` |
| ネット | インストール時のみ | — |

作者環境（RTX 5060 Ti 16GB、RAM 32 GB）での実測：28 分 46 秒の録音（要約込み）で、速度優先 109 秒、品質優先 297 秒。

## インストール時にダウンロードするもの

このリポジトリには**モデルファイルを含みません**。インストーラーが各モデルの公式または元のページから固定バージョンをダウンロードし、SHA-256 を照合します。

| 内容 | 入手元 | サイズ | ライセンス |
|---|---|---|---|
| Breeze-ASR-25（お使いの PC で faster-whisper 形式に変換） | [MediaTek-Research/Breeze-ASR-25](https://huggingface.co/MediaTek-Research/Breeze-ASR-25) | 3.1 GB | Apache-2.0 |
| Whisper large-v3（faster-whisper 形式） | [Systran/faster-whisper-large-v3](https://huggingface.co/Systran/faster-whisper-large-v3) | 3.1 GB | MIT |
| Whisper large-v3-turbo（リアルタイム字幕・速度優先） | [mobiuslabsgmbh/faster-whisper-large-v3-turbo](https://huggingface.co/mobiuslabsgmbh/faster-whisper-large-v3-turbo) | 1.6 GB | MIT |
| 3D-Speaker 話者モデル（ONNX） | [csukuangfj/speaker-embedding-models](https://huggingface.co/csukuangfj/speaker-embedding-models)（原作：[ModelScope 3D-Speaker](https://github.com/modelscope/3D-Speaker)） | 40 MB | Apache-2.0 |
| Python パッケージ | PyPI（`requirements.txt`） | 約 300 MB | [第三方授權.md](第三方授權.md) を参照 |
| CUDA ライブラリ（NVIDIA GPU のみ） | PyPI（NVIDIA） | 約 1.9 GB | NVIDIA ライセンス |
| Breeze 変換用の CPU 版 PyTorch（変換後に削除） | PyPI／pytorch.org | 約 1 GB（一時的） | BSD-3-Clause |

## ワンクリックインストール

1. [Python 3.12](https://www.python.org/downloads/) をインストールします。
2. 緑の **Code** ボタン →「Download ZIP」でダウンロードし、`D:\local-transcribe` などの短いパスに展開します。
3. フォルダー内で右クリック →「ターミナルで開く」を選び、次を実行します。
   ```powershell
   powershell -ExecutionPolicy Bypass -File .\install.ps1
   ```
   初回は回線速度により約 20〜60 分かかります。途中で止まったら再実行してください。ダウンロード済みのファイルは再取得しません。
4. デスクトップの「**錄音轉稿工具**」をダブルクリックします。

オフラインの PC：インストール済みの PC で `打包給同事.ps1 -To "F:\local-transcribe"` を実行し、フォルダーごと（モデル込み）コピーしてから `install.ps1 -SkipModels` を実行します。

## プライバシー

- 音声認識はすべてローカルで行います。実行中は localhost 以外への通信をすべて遮断し、処理ログに通信の有無を記録します。
- テレメトリーはありません。
- AI 設定でクラウド AI を選んだ場合のみ、**文字起こしのテキスト**がその事業者に送信されます。音声は送信しません。
- 録音の前に参加者の同意を得てください。授業の録音の著作権は講師にあります。

## テスト状況と制限

- Windows 11 と NVIDIA GPU で、各場面のテスト音声により検証済みです。
- AI バックエンド：ローカル LM Studio と Claude Code は検証済み。**Codex の回答機能はテストで未成功、Gemini は未検証**です（各 CLI を自分でインストールする方のために選択肢は残しています）。
- 未検証：実際のマイクでの長時間録音、1 時間を超える録音。
- Windows 専用。画面表示は繁体字中国語です。

## 謝辞

- WizerdBaChe 氏の [local-transcript-kit](https://github.com/WizerdBaChe/local-transcript-kit) に着想を得ました。コードや文章は複製していません。
- リアルタイム字幕や編集機能のアイデアは「拾音 Shiyin」と Editkin の公開されている機能紹介を参考にしました。コード、文章、アイコンは使用していません。
- MediaTek Research、OpenAI、SYSTRAN、Mobius Labs、ModelScope 3D-Speaker、sherpa-onnx コミュニティ、すべてのオープンソース作者に感謝します。一覧は [第三方授權.md](第三方授權.md) をご覧ください。

## AI による作成について

コードとドキュメントは主に AI（Anthropic Claude Code）が作成し、作者が要件定義・レビュー・実機テストを行いました。

## ライセンス

コードは [MIT ライセンス](LICENSE)です。モデルとパッケージはそれぞれのライセンスに従います（[第三方授權.md](第三方授權.md)）。
