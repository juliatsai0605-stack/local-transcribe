<div align="center">

<img src="icon.png" width="96" alt="錄音轉稿工具圖示">

# 錄音轉稿工具 local-transcribe

**上課、會議、跨國會議的錄音，在你自己的 Windows 電腦上轉成逐字稿。聲音不上傳。**

繁體中文 ｜ [English](README.en.md) ｜ [日本語](README.ja.md)

</div>

![簡易模式主畫面](docs/images/simple-mode.png)

## 這是什麼

一個 Windows 桌面工具：錄音或丟進錄音檔，就產生逐字稿、字幕、重點摘要和「請回聽清單」。

- **臺灣華語準**：中文與中英夾雜用聯發科 [Breeze-ASR-25](https://huggingface.co/MediaTek-Research/Breeze-ASR-25)，英文用 OpenAI Whisper large-v3。
- **兩稿比對**（品質優先）：兩個模型各轉一次，把對不上的地方列成「請回聽清單」，附時間點，不用整段重聽。
- **即時出字**：邊錄邊出字，講完約一兩秒就看得到。
- **三種情境**：上課、會議（區分發言人 A、B、C）、跨國會議（每句自動判斷語言，可翻成繁體中文）。
- **問 AI、重點摘要**：預設用本機 [LM Studio](https://lmstudio.ai/)，文字也不上傳；也可以改用你自己已登入的 Claude Code 等指令列工具。
- **公務模式**：一鍵鎖住所有雲端 AI，只用本機。
- **輸出**：Word（逐字稿、乾淨版、重點摘要）、純文字、SRT 字幕。

| 會議：區分發言人 | 跨國會議：自動判斷語言＋翻譯 |
|---|---|
| ![會議](docs/images/meeting-speakers.png) | ![跨國會議](docs/images/intl-meeting.png) |

## 配備需求

| 項目 | 最低 | 建議 |
|---|---|---|
| 作業系統 | Windows 10／11（64 位元） | Windows 11 |
| 記憶體 | 16 GB | 32 GB |
| 顯示卡 | 可以沒有，會用 CPU 轉（慢 5～10 倍） | NVIDIA 顯示卡，顯示記憶體 6 GB 以上 |
| 硬碟空間 | 約 15 GB 可用空間（安裝完約占 10 GB） | 固態硬碟（SSD），模型載入比較快 |
| 軟體 | [Python 3.12](https://www.python.org/downloads/) | 想用摘要、翻譯、問 AI：再裝 [LM Studio](https://lmstudio.ai/) 並載入 `qwen/qwen3.5-9b` |
| 網路 | 只有安裝時需要 | — |

作者在 RTX 5060 Ti 16GB、32 GB RAM 實測：28 分 46 秒的錄音（含摘要），速度優先 109 秒，品質優先 297 秒。

## 安裝會下載什麼

本專案**不附任何模型檔**。安裝程式會從各模型的官方或原始頁面下載固定版本，並核對 SHA-256。

| 下載內容 | 來源 | 大小 | 授權 |
|---|---|---|---|
| Breeze-ASR-25（下載後在你的電腦上轉成 faster-whisper 格式） | [MediaTek-Research/Breeze-ASR-25](https://huggingface.co/MediaTek-Research/Breeze-ASR-25) | 3.1 GB | Apache-2.0 |
| Whisper large-v3（faster-whisper 格式） | [Systran/faster-whisper-large-v3](https://huggingface.co/Systran/faster-whisper-large-v3) | 3.1 GB | MIT |
| Whisper large-v3-turbo（即時出字、速度優先） | [mobiuslabsgmbh/faster-whisper-large-v3-turbo](https://huggingface.co/mobiuslabsgmbh/faster-whisper-large-v3-turbo) | 1.6 GB | MIT |
| 3D-Speaker 發言人模型（ONNX） | [csukuangfj/speaker-embedding-models](https://huggingface.co/csukuangfj/speaker-embedding-models)（原作者 [ModelScope 3D-Speaker](https://github.com/modelscope/3D-Speaker)） | 40 MB | Apache-2.0 |
| Python 套件 | PyPI（見 `requirements.txt`） | 約 300 MB | 見 [第三方授權.md](第三方授權.md) |
| CUDA 函式庫（只有 NVIDIA 顯示卡才裝） | PyPI（NVIDIA） | 約 1.9 GB | NVIDIA 授權 |
| 轉檔用的 CPU 版 PyTorch（轉完 Breeze 就刪） | PyPI／pytorch.org | 約 1 GB（暫時） | BSD-3-Clause |

## 一鍵安裝

1. 安裝 [Python 3.12](https://www.python.org/downloads/)。
2. 下載本專案：按綠色 **Code** → **Download ZIP**，解壓縮到簡單的路徑，例如 `D:\local-transcribe`。
3. 在資料夾空白處按右鍵 →「在終端機中開啟」，貼上這行後按 Enter：
   ```powershell
   powershell -ExecutionPolicy Bypass -File .\install.ps1
   ```
   第一次大約 20～60 分鐘，看網速。中途斷線就再執行一次，已下載的不會重抓。
4. 雙擊桌面的「**錄音轉稿工具**」。

沒有網路的電腦：在已裝好的電腦執行 `打包給同事.ps1 -To "F:\錄音轉稿工具"`，整包（含模型）複製過去，再執行 `install.ps1 -SkipModels`。

## 怎麼用

三步驟：選情境 → 按「錄音並轉稿」或「選錄音檔轉稿」→ 按「開啟結果」。先看「重點摘要」，再看「請回聽清單」，最後改「逐字稿.docx」。

詳細說明在 [使用說明.md](使用說明.md)，工具右上角「？ 使用說明」也看得到。

## 隱私

- 語音辨識全程在本機。程式執行時會擋下所有對外連線，只允許連到本機（127.0.0.1），每份「處理紀錄.txt」都會寫明有沒有連網。
- 沒有遙測，不收集任何資料。
- 只有你在「AI 設定」選了雲端 AI（例如 Claude Code）時，**逐字稿文字**才會送到那家公司；聲音檔永遠不會送出。公務、個資內容請勾「公務模式」。
- 錄音前請依規定告知並取得同意；上課錄音的著作權屬於講者，逐字稿請只供自己學習。

## 測試狀況與限制

- 已實測：Windows 11、NVIDIA GPU；上課、會議、跨國會議（中、英、日、韓、越、印尼、泰語）測試音檔。
- AI 後端：本機 LM Studio 與 Claude Code 已實測；**Codex 的回答功能尚未測成功，Gemini 未經測試**（選項保留，要用請自行安裝並登入對應的指令列工具）。
- 尚未驗證：真麥克風長時間錄音、超過 1 小時的錄音，作者會在實際上課使用時再驗。
- 只支援 Windows。介面是繁體中文。

## 致謝

- 構想受巴哲（WizerdBaChe）的 [local-transcript-kit](https://github.com/WizerdBaChe/local-transcript-kit) 啟發；本工具沒有複製它的程式碼或文字。
- 即時出字、編輯等功能的構想參考「拾音 Shiyin」與 Editkin 的功能介紹，沒有取用它們的程式碼、文字或圖示。
- 感謝 MediaTek Research、OpenAI、SYSTRAN、Mobius Labs、ModelScope 3D-Speaker、sherpa-onnx 社群與所有開源套件作者。完整清單見 [第三方授權.md](第三方授權.md)。

## AI 撰寫聲明

本工具的程式碼與文件主要由 AI（Anthropic Claude Code）撰寫，作者負責需求、審閱與實測。

## 授權

程式碼採 [MIT 授權](LICENSE)。各模型與套件依其原授權，見 [第三方授權.md](第三方授權.md)。
