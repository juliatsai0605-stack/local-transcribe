<div align="center">

<img src="icon.png" width="96" alt="local-transcribe icon">

# local-transcribe (錄音轉稿工具)

**Turn lectures, meetings and multilingual calls into transcripts on your own Windows PC. Audio never leaves your computer.**

[繁體中文](README.md) ｜ English ｜ [日本語](README.ja.md)

</div>

![Main window (simple mode)](docs/images/simple-mode.png)

> The app's interface is in Traditional Chinese. It transcribes Taiwanese Mandarin, Mandarin–English code-switching and English, and in "international meeting" mode detects other languages (tested with Japanese, Korean, Vietnamese, Indonesian and Thai).

## What it does

A Windows desktop tool: record, or drop in an audio file, and get a transcript, subtitles, a summary and a "please re-listen" list.

- **Accurate Taiwanese Mandarin**: [Breeze-ASR-25](https://huggingface.co/MediaTek-Research/Breeze-ASR-25) by MediaTek Research for Mandarin and code-switching; OpenAI Whisper large-v3 for English.
- **Two-model cross-check** (quality mode): both models transcribe, and every place they disagree goes into a re-listen list with timestamps.
- **Live captions** while recording, about 1–2 seconds behind speech.
- **Three scenarios**: lecture, meeting (speaker labels A/B/C), international meeting (per-sentence language detection, optional translation into Traditional Chinese).
- **Ask AI and summaries**: local [LM Studio](https://lmstudio.ai/) by default, so text stays local too; optionally your own logged-in Claude Code CLI.
- **Official mode**: one click locks out every cloud AI.
- **Outputs**: Word (.docx), plain text and SRT subtitles.

## Requirements

| | Minimum | Recommended |
|---|---|---|
| OS | Windows 10/11, 64-bit | Windows 11 |
| RAM | 16 GB | 32 GB |
| GPU | Optional (CPU works, 5–10× slower) | NVIDIA GPU with 6 GB+ VRAM |
| Disk | About 15 GB free (about 10 GB after install) | SSD |
| Software | [Python 3.12](https://www.python.org/downloads/) | [LM Studio](https://lmstudio.ai/) with `qwen/qwen3.5-9b` for summaries, translation and Ask AI |
| Network | Only during installation | — |

Measured on the author's RTX 5060 Ti 16GB / 32 GB RAM: a 28 min 46 s recording with summary took 109 s in speed mode and 297 s in quality mode.

## What the installer downloads

This repository **contains no model files**. The installer downloads pinned revisions from each model's official or original page and verifies SHA-256 hashes.

| Download | Source | Size | License |
|---|---|---|---|
| Breeze-ASR-25 (converted to faster-whisper format on your PC) | [MediaTek-Research/Breeze-ASR-25](https://huggingface.co/MediaTek-Research/Breeze-ASR-25) | 3.1 GB | Apache-2.0 |
| Whisper large-v3 (faster-whisper format) | [Systran/faster-whisper-large-v3](https://huggingface.co/Systran/faster-whisper-large-v3) | 3.1 GB | MIT |
| Whisper large-v3-turbo (live captions, speed mode) | [mobiuslabsgmbh/faster-whisper-large-v3-turbo](https://huggingface.co/mobiuslabsgmbh/faster-whisper-large-v3-turbo) | 1.6 GB | MIT |
| 3D-Speaker speaker model (ONNX) | [csukuangfj/speaker-embedding-models](https://huggingface.co/csukuangfj/speaker-embedding-models) (original: [ModelScope 3D-Speaker](https://github.com/modelscope/3D-Speaker)) | 40 MB | Apache-2.0 |
| Python packages | PyPI (`requirements.txt`) | ~300 MB | see [第三方授權.md](第三方授權.md) |
| CUDA libraries (NVIDIA GPUs only) | PyPI (NVIDIA) | ~1.9 GB | NVIDIA license |
| CPU PyTorch for the one-time Breeze conversion (deleted afterwards) | PyPI / pytorch.org | ~1 GB (temporary) | BSD-3-Clause |

## One-click install

1. Install [Python 3.12](https://www.python.org/downloads/).
2. Download this repo (green **Code** button → **Download ZIP**) and unzip it to a short path such as `D:\local-transcribe`.
3. Right-click inside the folder → **Open in Terminal**, then run:
   ```powershell
   powershell -ExecutionPolicy Bypass -File .\install.ps1
   ```
   The first run takes about 20–60 minutes depending on your connection. If it stops, run it again; finished downloads are kept.
4. Double-click **錄音轉稿工具** on your desktop.

Offline PCs: on an installed PC run `打包給同事.ps1 -To "F:\local-transcribe"`, copy the folder (models included), then run `install.ps1 -SkipModels`.

## Privacy

- Speech recognition runs entirely on your PC. At runtime the app blocks all outbound connections except localhost, and every processing log states whether the network was used.
- No telemetry.
- Transcript **text** is sent to a cloud provider only if you pick a cloud AI in AI settings. Audio is never sent.
- Get consent before recording people. Lecture recordings belong to the speaker.

## Test status and limits

- Tested on Windows 11 with an NVIDIA GPU, using test recordings for every scenario.
- AI backends: local LM Studio and Claude Code are tested. **Codex answering is not yet working in tests, and Gemini is untested** (the options are kept for users who install those CLIs themselves).
- Not yet verified: long live-microphone sessions and recordings over 1 hour.
- Windows only. The interface is Traditional Chinese.

## Acknowledgements

- Inspired by [local-transcript-kit](https://github.com/WizerdBaChe/local-transcript-kit) by WizerdBaChe. No code or text was copied.
- Ideas for live captions and editing came from the public feature descriptions of Shiyin and Editkin; none of their code, text or icons were used.
- Thanks to MediaTek Research, OpenAI, SYSTRAN, Mobius Labs, ModelScope 3D-Speaker, the sherpa-onnx community and all open-source package authors. Full list: [第三方授權.md](第三方授權.md).

## Written with AI

The code and documentation were written mainly by AI (Anthropic Claude Code). The author set the requirements, reviewed and tested them.

## License

Code: [MIT](LICENSE). Models and packages keep their own licenses; see [第三方授權.md](第三方授權.md).
