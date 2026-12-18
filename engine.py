"""錄音轉稿工具 v1 的轉稿核心。2026-12-11 Claude Code 建立。

全程本機：程式啟動時封鎖所有對外網路連線（只允許 127.0.0.1／localhost，供 LM Studio 翻譯用），
並在處理紀錄寫明嘗試連外的次數。模型都從本機資料夾讀取。

指令列（測試用）：
  python engine.py --scenario class|meeting|intl --lang zh|mixed|en [--diarize] [--translate] 錄音檔...
"""
import difflib
import gc
import json
import os
import re
import socket
import sys
import time
from pathlib import Path

import ai

TOOL = Path(__file__).resolve().parent
VERSION = "3.0（2026-12-17）"

# ---------------- 離線保護 ----------------
NET = {"blocked": 0, "local": 0}
_LOCAL = {"127.0.0.1", "localhost", "::1"}
_orig_connect = socket.socket.connect


def _guarded_connect(self, address):
    host = address[0] if isinstance(address, tuple) else str(address)
    if host in _LOCAL:
        NET["local"] += 1
        return _orig_connect(self, address)
    NET["blocked"] += 1
    raise ConnectionRefusedError(f"錄音轉稿工具禁止對外連線：{host}")


socket.socket.connect = _guarded_connect
os.environ["HF_HUB_OFFLINE"] = "1"
os.environ["HF_HUB_DISABLE_TELEMETRY"] = "1"

# ---------------- 設定 ----------------
DEFAULTS = {
    "breeze_model": ["models/breeze-asr-25-ct2"],
    "whisper_model": ["models/faster-whisper-large-v3"],
    "turbo_model": ["models/faster-whisper-large-v3-turbo"],
    "speaker_model": ["models/3dspeaker_speech_eres2net_base_sv_zh-cn_3dspeaker_16k.onnx"],
    "cuda_dll_dirs": [".venv/Lib/site-packages/nvidia"],
    "lmstudio_url": "http://127.0.0.1:1234",
    "translate_model": "qwen/qwen3.5-9b",
    "speaker_threshold": 0.55,
    "recordings_dir": "~/Documents/錄音轉稿",
}


def load_config():
    cfg = dict(DEFAULTS)
    f = TOOL / "設定.json"
    if f.exists():
        try:
            cfg.update(json.loads(f.read_text(encoding="utf-8-sig")))  # 記事本存檔會加 BOM，要用 utf-8-sig
        except Exception:
            pass
    return cfg


CFG = load_config()


def first_existing(paths):
    for p in paths if isinstance(paths, list) else [paths]:
        q = Path(os.path.expanduser(p))
        q = q if q.is_absolute() else TOOL / q
        if "*" in q.name:  # 模型下載資料夾的版本編號不固定
            q = next((x for x in sorted(q.parent.glob(q.name)) if (x / "model.bin").exists()), q)
        if "*" not in q.name and q.exists():
            return q
    return None


def setup_cuda():
    for base in CFG["cuda_dll_dirs"]:
        b = first_existing([base])
        if not b:
            continue
        for sub in ("cublas", "cudnn", "cuda_nvrtc"):
            d = b / sub / "bin"
            if d.exists():
                os.add_dll_directory(str(d))
                os.environ["PATH"] = str(d) + os.pathsep + os.environ["PATH"]
        return str(b)
    return None


CUDA_DIR = setup_cuda()

SCENARIOS = {"class": "上課", "meeting": "會議", "intl": "跨國會議"}
LANGS = {"zh": "中文為主", "mixed": "中英夾雜", "en": "英文為主"}


# ---------------- 文字工具 ----------------
_CC = None


def s2tw(text):
    global _CC
    if _CC is None:
        import opencc
        _CC = opencc.OpenCC("s2twp")
    t = _CC.convert(text).replace("賬", "帳")
    # Whisper 中文常用半形標點，改成全形（只換緊接在中文後面的）
    return re.sub(r"(?<=[一-鿿])([,?!:;])",
                  lambda m: {",": "，", "?": "？", "!": "！", ":": "：", ";": "；"}[m.group(1)], t)


VARIANTS = str.maketrans({"賬": "帳", "裏": "裡", "綫": "線", "着": "著", "台": "臺"})
_CC_CHARS = None


def s2t_chars(text):
    """只轉字形（簡→繁），不改用詞。翻譯結果用這個，避免 s2twp 把「通過」改成「透過」這類改到意思的情況。"""
    global _CC_CHARS
    if _CC_CHARS is None:
        import opencc
        _CC_CHARS = opencc.OpenCC("s2tw")
    return _CC_CHARS.convert(text).replace("賬", "帳")


def hms(sec):
    sec = int(sec)
    return f"{sec // 3600:02d}:{sec % 3600 // 60:02d}:{sec % 60:02d}"


def srt_time(sec):
    ms = int(round(sec * 1000))
    return f"{ms // 3600000:02d}:{ms % 3600000 // 60000:02d}:{ms % 60000 // 1000:02d},{ms % 1000:03d}"


def load_terms():
    f = TOOL / "術語表.txt"
    if not f.exists():
        return []
    return [x.strip() for x in f.read_text(encoding="utf-8").splitlines() if x.strip() and not x.strip().startswith("#")]


# ---------------- 模型 ----------------
_CHECK = {}
MODEL_LABEL = {"breeze": "Breeze-ASR-25", "whisper": "Whisper large-v3", "turbo": "Whisper large-v3-turbo"}


def check_model(name):
    """實際讀模型檔的開頭和結尾幾個位元組，確認讀得到（不只看檔案在不在）。回傳 (可用, 說明)。"""
    if name in _CHECK:
        return _CHECK[name]
    path = first_existing(CFG[name + "_model"])
    label = MODEL_LABEL[name]
    if not path:
        r = (False, f"找不到 {label} 模型資料夾")
    else:
        f = path / "model.bin"
        try:
            size = f.stat().st_size
            with open(f, "rb") as fh:
                head = fh.read(4)
                fh.seek(max(0, size - 4096))
                tail = fh.read(4096)
            r = (True, f"{label} 正常") if len(head) == 4 and tail else (False, f"{label} 模型檔不完整")
        except OSError as e:
            drive = (path.drive or str(path)).rstrip(":")
            r = (False, f"{label} 模型檔讀不到（{drive} 槽讀取錯誤，硬碟可能沒接好或故障：{e.strerror or e}）")
    _CHECK[name] = r
    return r


def model_status():
    """給介面用：兩個模型的狀態，以及一句白話說明。"""
    b, w = check_model("breeze"), check_model("whisper")
    if b[0] and w[0]:
        return "ok", "兩個語音模型都正常。"
    if w[0]:
        return "warn", ("Breeze 模型讀不到，這次改用 Whisper 轉稿，仍可使用，但不會做兩稿比對。"
                        f"原因：{b[1]}")
    if b[0]:
        return "warn", f"Whisper 模型讀不到，只用 Breeze 轉稿，不做兩稿比對。原因：{w[1]}"
    return "bad", f"兩個語音模型都讀不到，無法轉稿（錄音仍可正常存檔）。{b[1]}；{w[1]}"


def free_vram():
    """顯示卡剩餘記憶體（MB）；讀不到就回傳 None。"""
    import subprocess
    try:
        r = subprocess.run(["nvidia-smi", "--query-gpu=memory.free", "--format=csv,noheader,nounits"], capture_output=True,
                           text=True, timeout=10, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        return int(r.stdout.split()[0])
    except Exception:
        return None


class Models:
    """一次只放一個語音模型在顯示卡上，用完就釋放，避免和 LM Studio 搶記憶體。"""

    def __init__(self, say):
        self.say = say
        self.name = None
        self.model = None
        self.device = None

    def get(self, name, prefer=("float16", "int8_float16")):
        # 2026-12-15：E 槽硬碟讀不到時 Breeze 整個載入失敗。改成 Breeze 不能用就自動改用 Whisper。
        if name == "breeze" and not check_model("breeze")[0]:
            name = "whisper"
        if name == "turbo" and not check_model("turbo")[0]:
            name = "whisper"
        if self.name == name:
            return self.model
        self.free()
        from faster_whisper import WhisperModel
        path = first_existing(CFG[name + "_model"])
        if not path:
            raise RuntimeError(f"找不到模型「{name}」，請重新執行 install.ps1 下載模型。")
        # 2026-12-17 實測：LM Studio 和語音輸入已佔住顯示卡時，用 float16 會塞爆記憶體，28 分鐘錄音要 198 秒；改 int8 就不會
        free = free_vram() if prefer[0] == "float16" else None
        if free is not None and free < 6000:
            prefer = ("int8_float16",) + tuple(c for c in prefer if c != "int8_float16")
        tries = [("cuda", c) for c in prefer] + [("cpu", "int8")]
        last = None
        for dev, ct in tries:
            try:
                self.model = WhisperModel(str(path), device=dev, compute_type=ct)
                self.name, self.device = name, f"{'GPU' if dev == 'cuda' else 'CPU'} {ct}"
                return self.model
            except Exception as e:  # 顯示卡不能用或記憶體不足，往下一個選項退
                last = e
        raise RuntimeError(f"模型「{name}」載入失敗：{last}")

    def free(self):
        self.model = None
        self.name = None
        gc.collect()


def run_asr(model, audio, lang, hotwords=None, multilingual=False, words=False):
    segs, info = model.transcribe(audio, language=lang, vad_filter=True, beam_size=5,
                                  condition_on_previous_text=False, hotwords=hotwords,
                                  multilingual=multilingual, word_timestamps=words)
    out = []
    for s in segs:
        t = s.text.strip()
        if t:
            u = {"start": s.start, "end": s.end, "text": t, "lang": lang or info.language}
            if words and s.words:
                # 模型自己沒把握的詞（機率 < 0.3、2 個字以上）
                u["low"] = [(w.start, w.word.strip()) for w in s.words if w.probability < 0.3 and len(w.word.strip()) >= 2]
            out.append(u)
    return out


def run_fast(model, audio, lang, hotwords=None, multilingual=False):
    """速度優先：把錄音切成多段同時轉寫（批次）。2026-12-17 實測 5 分鐘錄音：一般 21.5 秒、批次 6.2 秒。"""
    from faster_whisper import BatchedInferencePipeline
    segs, info = BatchedInferencePipeline(model=model).transcribe(
        audio, language=lang, beam_size=5, batch_size=8, without_timestamps=False, hotwords=hotwords,
        multilingual=multilingual, condition_on_previous_text=False)
    out = []
    for s in segs:
        t = s.text.strip()
        if t:
            out.append({"start": s.start, "end": s.end, "text": t, "lang": lang or info.language,
                        "unsure": s.avg_logprob < -0.8})
    return out


def cn_num(n):
    """0–99 的阿拉伯數字轉中文（六、十五、二十），用來確認譯文有沒有保留數字。"""
    d = "零一二三四五六七八九"
    if not n.isdigit() or int(n) > 99:
        return n
    v = int(n)
    if v < 10:
        return d[v]
    return ("" if v // 10 == 1 else d[v // 10]) + "十" + ("" if v % 10 == 0 else d[v % 10])


def low_conf_items(units):
    items = []
    for u in units:
        if u.get("unsure"):
            items.append({"t": u["start"], "level": 3, "why": "整句模型沒把握", "main": u["text"], "comp": "", "low": True})
        for t, w in u.get("low", []):
            w2 = s2tw(w) if u.get("lang") == "zh" else w
            if FILLER_RE.fullmatch(w2):
                continue
            items.append({"t": t, "level": 3, "why": f"模型沒把握的詞：「{w2}」", "main": u["text"], "comp": "", "low": True})
    return items


def detect_lang(model, audio, s, e):
    a = audio[int(s * 16000): int(e * 16000)]
    if len(a) < 16000:
        pad = (16000 - len(a)) // 2 + 1
        import numpy as np
        a = np.pad(a, (pad, pad))
    try:
        lang, prob, _ = model.detect_language(a)
        return lang, prob
    except Exception:
        return None, 0.0


def lang_runs(model, audio, win=2.0):
    """VAD 切出講話片段 → 每 2 秒判斷語言 → 孤立的單一窗口跟隨前後 → 同語言連續窗口合併成一段。"""
    from faster_whisper.vad import VadOptions, get_speech_timestamps
    sr = 16000
    spans = get_speech_timestamps(audio, VadOptions(min_silence_duration_ms=300, speech_pad_ms=200))
    wins = []
    for sp in spans:
        s, e = sp["start"] / sr, sp["end"] / sr
        t = s
        while t < e - 0.3:
            u = min(t + win, e)
            if e - u < 0.8:  # 最後一小截併進這個窗口
                u = e
            lang, _ = detect_lang(model, audio, t, u)
            wins.append({"start": t, "end": u, "lang": lang or "zh"})
            t = u
    for k in range(1, len(wins) - 1):  # 平滑：前後一致而自己不同，視為誤判
        if wins[k - 1]["lang"] == wins[k + 1]["lang"] != wins[k]["lang"] and wins[k]["start"] - wins[k - 1]["end"] < 0.5:
            wins[k]["lang"] = wins[k - 1]["lang"]
    runs = []
    for w in wins:
        if runs and runs[-1]["lang"] == w["lang"] and w["start"] - runs[-1]["end"] < 1.0 and w["end"] - runs[-1]["start"] < 28:
            runs[-1]["end"] = w["end"]
        else:
            runs.append(dict(w))
    # 2026-12-14：很短（2.5 秒以內）而且緊貼前後的片段，常是一個外來詞（如越南語句首的 Springboks），
    # 單獨判斷會判錯語言，改跟著相鄰的較長片段。
    k = 0
    while len(runs) > 1 and k < len(runs):
        r = runs[k]
        if r["end"] - r["start"] <= 2.5:
            nb = []
            if k > 0 and r["start"] - runs[k - 1]["end"] < 1.0:
                nb.append(k - 1)
            if k + 1 < len(runs) and runs[k + 1]["start"] - r["end"] < 1.0:
                nb.append(k + 1)
            if nb:
                j = max(nb, key=lambda i: runs[i]["end"] - runs[i]["start"])
                o = runs[j]
                if o["end"] - o["start"] > r["end"] - r["start"]:
                    o["start"], o["end"] = min(o["start"], r["start"]), max(o["end"], r["end"])
                    runs.pop(k)
                    k = max(0, k - 1)
                    continue
        k += 1
    merged = []
    for r in runs:
        if merged and merged[-1]["lang"] == r["lang"] and r["start"] - merged[-1]["end"] < 1.0 and r["end"] - merged[-1]["start"] < 28:
            merged[-1]["end"] = r["end"]
        else:
            merged.append(r)
    return merged


# ---------------- 發言人 ----------------
def _fbank(wav):
    import numpy as np
    x = wav.astype(np.float64) * 32768.0
    flen, fshift, nfft = 400, 160, 512
    if len(x) < flen:
        x = np.pad(x, (0, flen - len(x)))
    n = 1 + (len(x) - flen) // fshift
    idx = np.arange(flen)[None, :] + fshift * np.arange(n)[:, None]
    fr = x[idx]
    fr = fr - fr.mean(axis=1, keepdims=True)
    fr = np.concatenate([fr[:, :1] - 0.97 * fr[:, :1], fr[:, 1:] - 0.97 * fr[:, :-1]], axis=1)
    win = (0.5 - 0.5 * np.cos(2 * np.pi * np.arange(flen) / (flen - 1))) ** 0.85
    spec = np.abs(np.fft.rfft(fr * win, nfft)) ** 2
    mel = lambda f: 1127.0 * np.log(1 + f / 700.0)
    lo, hi = mel(20.0), mel(8000.0)
    centers = np.linspace(lo, hi, 82)
    fmel = mel(np.arange(nfft // 2 + 1) * 16000 / nfft)
    bank = np.zeros((80, nfft // 2 + 1))
    for m in range(80):
        l, c, r = centers[m], centers[m + 1], centers[m + 2]
        up = (fmel - l) / (c - l)
        down = (r - fmel) / (r - c)
        bank[m] = np.maximum(0, np.minimum(up, down))
    feat = np.log(np.maximum(spec @ bank.T, np.finfo(float).eps))
    return (feat - feat.mean(axis=0)).astype(np.float32)


def diarize(audio, units, say):
    import numpy as np
    import onnxruntime as ort
    mp = first_existing(CFG["speaker_model"])
    if not mp:
        say("找不到發言人模型，略過區分發言人。")
        return None
    sess = ort.InferenceSession(str(mp), providers=["CPUExecutionProvider"])
    embs, ok = [], []
    for u in units:
        a = audio[int(u["start"] * 16000): int(u["end"] * 16000)]
        if len(a) < 16000 * 0.4:
            embs.append(None)
            continue
        e = sess.run(None, {"x": _fbank(a)[None]})[0][0]
        embs.append(e / (np.linalg.norm(e) + 1e-9))
        ok.append(len(embs) - 1)
    if not ok:
        return None
    # 由長到短逐句歸類：與既有發言人平均聲紋的餘弦相似度高於門檻就併入，否則新增一位
    th = float(CFG["speaker_threshold"])
    centers, members, label = [], [], {}
    for i in sorted(ok, key=lambda k: -(units[k]["end"] - units[k]["start"])):
        sims = [float(embs[i] @ (c / np.linalg.norm(c))) for c in centers]
        if sims and max(sims) >= th:
            k = int(np.argmax(sims))
            centers[k] = centers[k] + embs[i]
            members[k].append(i)
        else:
            k = len(centers)
            centers.append(embs[i].copy())
            members.append([i])
        label[i] = k
    # 只有一句、總長不到 1.5 秒的「發言人」多半是誤判，併入聲音最像的那一位
    dur = lambda k: sum(units[i]["end"] - units[i]["start"] for i in members[k])
    for k in range(len(centers)):
        others = [j for j in range(len(centers)) if j != k and members[j]]
        if members[k] and len(members[k]) == 1 and dur(k) < 1.5 and others:
            i = members[k][0]
            j = max(others, key=lambda j: float(embs[i] @ (centers[j] / np.linalg.norm(centers[j]))))
            members[j].append(i)
            members[k] = []
            label[i] = j
    keep = [k for k in range(len(centers)) if members[k]]
    centers = [centers[k] for k in keep]
    remap = {k: n for n, k in enumerate(keep)}
    members = [members[k] for k in keep]
    label = {i: remap[k] for i, k in label.items()}
    # 依第一次出現的順序命名 A、B、C…；太短的句子沿用前一句的發言人
    order = sorted(range(len(centers)), key=lambda k: min(members[k]))
    name = {k: "發言人" + chr(65 + n) for n, k in enumerate(order)}
    out, prev = [], name[label[ok[0]]]
    for i in range(len(units)):
        prev = name[label[i]] if i in label else prev
        out.append(prev)
    return out


# ---------------- 翻譯（LM Studio，本機） ----------------
def _local_open(req, timeout):
    """直接連本機，不經過 Windows 的 Proxy 設定（否則會被當成對外連線）。"""
    import urllib.request
    return urllib.request.build_opener(urllib.request.ProxyHandler({})).open(req, timeout=timeout)


def lmstudio_ready(tries=3):
    # 2026-12-14 東南亞語實測：LM Studio 正忙著回上一句時，3 秒逾時會被誤判成「沒開」而略過翻譯。
    # 改成 15 秒逾時、最多試 3 次。
    for k in range(tries):
        try:
            with _local_open(CFG["lmstudio_url"] + "/api/v0/models", timeout=15) as r:
                data = json.loads(r.read().decode("utf-8"))["data"]
            return any(m["id"] == CFG["translate_model"] and m.get("state") == "loaded" for m in data)
        except Exception as e:
            if isinstance(getattr(e, "reason", e), ConnectionRefusedError):
                return False  # 程式根本沒開，不必再等
            if k < tries - 1:
                time.sleep(5)
    return False


def is_foreign_text(t):
    """整句是外語（要翻譯）：有假名、韓文、泰文等字母；或完全沒有中文字、而且至少 3 個拉丁字母的單字。"""
    if re.search(r"[\u3040-\u30ff\uac00-\ud7af\u0e00-\u0e7f\u0400-\u04ff\u0600-\u06ff\u1000-\u109f\u1780-\u17ff]", t):
        return True
    return not re.search(r"[\u4e00-\u9fff]", t) and len(re.findall(r"[^\W\d_]+", t)) >= 3


def ask_local(system, text, max_tokens=1500, schema=None, timeout=300):
    """問 LM Studio 已載入的模型（只連本機）。失敗會丟出例外，由呼叫的地方決定怎麼略過。"""
    import urllib.request
    body = {"model": CFG["translate_model"], "temperature": 0.2, "max_tokens": max_tokens, "stream": False,
            "reasoning_effort": "none",
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": text}]}
    if schema:
        body["response_format"] = {"type": "json_schema", "json_schema": {"name": "r", "strict": True, "schema": schema}}
    req = urllib.request.Request(CFG["lmstudio_url"] + "/v1/chat/completions", data=json.dumps(body).encode("utf-8"),
                                 headers={"Content-Type": "application/json"})
    with _local_open(req, timeout=timeout) as r:
        ans = json.loads(r.read().decode("utf-8"))["choices"][0]["message"]["content"] or ""
    ans = re.sub(r"<think>.*?</think>", "", ans, flags=re.S).strip()
    return json.loads(ans) if schema else ans


def ask_ai(system, text, max_tokens=1500, schema=None, timeout=300, official=False, say=None):
    """依「AI 設定」選的後端回答；公務逐字稿一律本機（在 ai.py 統一擋）。"""
    return ai.ask(ask_local, system, text, max_tokens, schema, timeout, official, say)


def ai_ready(official=False):
    b = ai.backend(official)
    return lmstudio_ready() if b == "lmstudio" else bool(ai.find_cli(b)) or lmstudio_ready()


def ai_off_reason(official=False):
    if ai.backend(official) == "lmstudio":
        return f"LM Studio 沒有開，或 {CFG['translate_model']} 沒有載入"
    return f"找不到 {ai.BACKENDS[ai.backend(official)]}，LM Studio 也沒有開"


def ask_about(question, lines, official=False, say=None):
    """錄音中或轉稿後，針對逐字稿問 AI。lines 是「【時:分:秒】文字」。太長時本機只看最相關和最後的部分，並說明。"""
    limit = 12000 if ai.backend(official) == "lmstudio" else 120000
    note, use = "", list(lines)
    if sum(map(len, use)) > limit:
        key = {question[i:i + 2] for i in range(len(question) - 1)}
        score = lambda i: sum(k in lines[i] for k in key)
        tail, size = set(), 0
        for i in range(len(lines) - 1, -1, -1):  # 最後一段一定保留
            size += len(lines[i])
            if size > limit // 3:
                break
            tail.add(i)
        for i in sorted(range(len(lines)), key=score, reverse=True):
            near = [j for j in range(max(0, i - 2), min(len(lines), i + 3)) if j not in tail]
            add = sum(len(lines[j]) for j in near)
            if size + add > limit or score(i) == 0:
                break
            tail.update(near)
            size += add
        use = [lines[i] for i in sorted(tail)]
        note = "\n（錄音較長，這次只看了和問題最相關的段落與最後一段。）"
    ans = ask_ai("你是課堂與會議助理，用臺灣繁體中文簡短回答。只根據逐字稿回答，並用【時:分:秒】標出根據；逐字稿沒有提到，就說「逐字稿沒有提到」。"
                 "逐字稿是語音辨識的，可能有同音錯字。不要用 Markdown 符號。",
                 "逐字稿：\n" + "\n".join(use) + "\n\n問題：" + question, 900, timeout=120, official=official, say=say)
    return s2t_chars(ans.replace("**", "")) + note


# ---------------- 重點摘要 ----------------
SUMMARY_NOTE = "AI 草稿，請回聽確認。摘要由 AI 依逐字稿整理，逐字稿的錯字會跟著帶進來；人名、數字、結論請對照原音。"


def _schema(key, lo, hi, timed=True):
    item = ({"type": "object", "properties": {"time": {"type": "string"}, "text": {"type": "string", "maxLength": 120}},
             "required": ["time", "text"], "additionalProperties": False} if timed else {"type": "string"})
    return {"type": "object", "properties": {key: {"type": "array", "items": item, "minItems": lo, "maxItems": hi}},
            "required": [key], "additionalProperties": False}


_RULE = ("只用臺灣繁體中文，只根據上面的逐字稿，不可補充逐字稿沒有的事。逐字稿是語音辨識的，可能有同音錯字。"
         "time 填該內容在逐字稿開始的時間，照抄【】裡的 時:分:秒。")
CHUNK_CHARS = 12000


def live_points(lines, official=False, say=None):
    """錄音中用：把最近幾分鐘的草稿整理成 2–4 個重點，回傳文字；失敗丟出例外。"""
    t = ask_ai("你是課堂與會議筆記助理。把這幾分鐘的逐字稿草稿整理成 2 到 4 個重點，用臺灣繁體中文，每點一行、以「・」開頭、"
                  "不超過 40 字。只根據內容，不要補充，不要寫開頭或結語。", "\n".join(lines), 400, timeout=120, official=official, say=say)
    out = [re.sub(r"^[\s・\-*•\d\.、]+", "", x).strip() for x in t.splitlines()]
    return "\n".join("・" + s2t_chars(x) for x in out if x)


def _sec(t):
    m = re.search(r"(\d+):(\d+):(\d+)", t or "")
    return int(m[1]) * 3600 + int(m[2]) * 60 + int(m[3]) if m else None


def _grounded(text, source):
    """重點的用字有多少出現在逐字稿裡（相鄰兩字一組，0–1）。AI 憑空編的內容會很低。"""
    g = [x for w in re.findall(r"[\u4e00-\u9fff]{2,}", text) for x in (w[i:i + 2] for i in range(len(w) - 1))]
    return sum(x in source for x in g) / len(g) if g else 1.0


def _clean_timed(items, starts, source):
    """時間對到逐字稿裡真正有的句子（差 5 秒以上就不寫時間）；重點裡的數字在逐字稿找不到就加註。"""
    out = []
    for x in items:
        text = s2t_chars(str(x.get("text", "")).strip())
        if not text:
            continue
        sec, near = _sec(x.get("time")), None
        if sec is not None and starts:
            near = min(starts, key=lambda v: abs(int(v) - sec))
            if abs(int(near) - sec) > 5:
                near = None
        nums = [n for n in re.findall(r"\d+", text) if n not in source and cn_num(n) not in source]
        if nums:
            text += "（數字 " + "、".join(nums) + " 請核對）"
        if not any(o["text"][:12] == text[:12] for o in out):  # 小模型偶爾會重複同一點
            out.append({"t": near, "text": text})
    return out


def summarize(units, say, official=False):
    """整份逐字稿 → 三句話摘要、重點（附時間）、待確認。做不到就回傳 None。
    2026-12-15 實測：一次要模型填三個欄位時，它會讓重點留空、摘要整段憑空編造。
    所以改成：先抓重點（不可留空）→ 丟掉在逐字稿找不到用字的重點 → 只根據留下的重點寫三句話摘要。"""
    if not units:
        return None
    if not ai_ready(official):
        say(f"⚠ {ai_off_reason(official)}：這次略過重點摘要，逐字稿不受影響。")
        return None
    lines = [tag(u, bool(u.get("speaker"))) + u["text"] + (f"（譯：{u['zh']}）" if u.get("zh") else "") for u in units]
    source, starts = "\n".join(lines), [u["start"] for u in units]
    if len(source) < 150:
        say("錄音內容太短，不做重點摘要。")
        return None
    chinese = len(re.findall(r"[\u4e00-\u9fff]", source)) > len(source) * 0.3  # 外語錄音的摘要是翻譯過的，不能比對用字
    ask = lambda system, text, n, schema: ask_ai(system, text, n, schema, official=official, say=say)
    parts, cur = [], []
    for x in lines:
        if cur and sum(map(len, cur)) + len(x) > CHUNK_CHARS:
            parts.append(cur)
            cur = []
        cur.append(x)
    parts.append(cur)
    if len(parts) > 1 and sum(map(len, parts[-1])) < 2000:  # 最後一小截併回前一段
        parts[-2] += parts.pop()
    role = "你是課堂與會議筆記助理。"
    points, check, dropped = [], [], 0
    try:
        for n, p in enumerate(parts, 1):
            if len(parts) > 1:
                say(f"整理重點摘要 {n}/{len(parts)} 段…")
            text = "逐字稿：\n" + "\n".join(p) + "\n\n"
            size = len(text)
            lo, hi = (1, 4) if size < 1500 else (3, 8)
            got = ask(role, text + f"請依時間順序列出這段逐字稿的 {lo} 到 {hi} 個重點，涵蓋前中後各部分，"
                            "每點一句完整的話，說明講了什麼。" + _RULE, 2000, _schema("points", lo, hi))["points"]
            for x in _clean_timed(got, starts, source):
                if chinese and _grounded(x["text"], source) < 0.3:
                    dropped += 1
                else:
                    points.append(x)
            check += _clean_timed(ask(
                role, text + "請列出最需要回聽確認的地方，最多 5 處：語意不通、疑似同音錯字、或人名與數字不確定的句子。"
                "text 先用「」引用原句裡有問題的幾個字（不超過 20 字），再用一句話說明為什麼要確認。沒有就回傳空的清單。" + _RULE,
                1200, _schema("check", 0, 5))["check"], starts, source)
        if not points:
            say("⚠ AI 整理的重點在逐字稿裡找不到根據，這次不產生重點摘要，逐字稿不受影響。")
            return None
        base = "\n".join(x["text"] for x in points)
        summ = ask(role, "以下是一場錄音依時間排列的重點：\n" + base + "\n\n請只根據這些重點，用臺灣繁體中文寫三句話的整體摘要，"
                         "不可加入重點沒有提到的事。", 800, _schema("summary", 3, 3, timed=False))["summary"]
        summ = [s2t_chars(x.strip()) for x in summ if x.strip()]
        summ = [x for x in summ if _grounded(x, base + source) >= 0.3 or not chinese]
        if dropped:
            say(f"（AI 整理的重點有 {dropped} 點在逐字稿找不到根據，已捨棄）")
        return {"summary": summ, "points": points, "check": check}
    except Exception as e:
        say(f"⚠ 重點摘要沒有做成，逐字稿不受影響。原因：{e}")
        return None


def summary_text(s):
    row = lambda x: "・" + (f"【{hms(x['t'])}】" if x["t"] is not None else "") + x["text"]
    return "\n".join(["【三句話摘要】"] + [f"{i}. {x}" for i, x in enumerate(s["summary"], 1)] +
                     ["", "【重點】"] + [row(x) for x in s["points"]] +
                     ["", "【待確認】"] + ([row(x) for x in s["check"]] or ["・AI 沒有列出，仍請自行回聽重要內容"]))


def translate(lines, say, official=False):
    """把非中文句子翻成臺灣繁體中文。AI 不能用就回傳 None；不會叫 LM Studio 載入模型。"""
    if not ai_ready(official):
        say(f"{ai_off_reason(official)}：略過翻譯。")
        return None
    out = {}
    keys = list(lines)
    for b in range(0, len(keys), 20):
        chunk = keys[b:b + 20]
        src = "\n".join(f"{n + 1}. {lines[k]}" for n, k in enumerate(chunk))
        try:
            text = ask_ai("你是會議口譯。把每一行翻成自然的臺灣繁體中文，保留編號、一行對一行，只輸出譯文，不要解釋。"
                          "譯文中的人名、地名、機構名稱，請用〔〕括起來，例如〔德爾波特羅〕、〔巴黎〕。", src, 4096,
                          official=official, say=say)
        except Exception as e:
            say(f"翻譯失敗，略過：{e}")
            return out or None
        if not text.strip():
            say("（模型這次沒有給出譯文；這幾句略過翻譯）")
        for line in text.splitlines():
            m = re.match(r"\s*(\d+)[\.、:：)]\s*(.*)", line)
            if m and 0 < int(m.group(1)) <= len(chunk):
                out[chunk[int(m.group(1)) - 1]] = s2t_chars(m.group(2).strip())
    return out


PUNCT = "，。、？！：；「」『』（）—…,.?!:;\"' "


def strip_punct(t):
    return "".join(c for c in t if c not in PUNCT)


def punctuate(units, say):
    """用 LM Studio 為中文句子加標點。只接受「去掉標點後和原文一字不差」的結果；改到字的句子保留原文並列出。"""
    import urllib.request
    idx = [i for i, u in enumerate(units) if u.get("lang", "zh") == "zh" and u["text"].strip()]
    if not idx or not lmstudio_ready():
        return None, []
    done, changed = {}, []
    for b in range(0, len(idx), 40):
        chunk = idx[b:b + 40]
        src = "\n".join(f"{n + 1}. {units[i]['text']}" for n, i in enumerate(chunk))
        body = {"model": CFG["translate_model"], "temperature": 0, "max_tokens": 6000, "stream": False,
                "reasoning_effort": "none",
                "messages": [{"role": "system", "content": "你是逐字稿校對員。為每一行中文加上全形標點（，。？！、：）。"
                              "只能加標點，不可增加、刪除或更改任何一個字，也不可改英文。保留編號，一行對一行，只輸出結果。"},
                             {"role": "user", "content": src}]}
        req = urllib.request.Request(CFG["lmstudio_url"] + "/v1/chat/completions", data=json.dumps(body).encode("utf-8"),
                                     headers={"Content-Type": "application/json"})
        try:
            with _local_open(req, timeout=300) as r:
                text = json.loads(r.read().decode("utf-8"))["choices"][0]["message"]["content"] or ""
        except Exception as e:
            say(f"補標點失敗，保留原文：{e}")
            break
        for line in re.sub(r"<think>.*?</think>", "", text, flags=re.S).splitlines():
            m = re.match(r"\s*(\d+)[\.、:：)]\s*(.*)", line)
            if m and 0 < int(m.group(1)) <= len(chunk):
                i = chunk[int(m.group(1)) - 1]
                new = m.group(2).strip()
                if strip_punct(new) == strip_punct(units[i]["text"]):
                    done[i] = new
                else:
                    changed.append(i)
        say(f"補標點 {min(b + 40, len(idx))}/{len(idx)} 句…")
    return done, changed


# ---------------- 兩稿比對 ----------------
def norm_chars(text):
    return [(c.lower().translate(VARIANTS), k) for k, c in enumerate(text) if c.isalnum()]


def char_track(units):
    chars, times, where = [], [], []
    for u, x in enumerate(units):
        cs = norm_chars(x["text"])
        for k, (c, pos) in enumerate(cs):
            chars.append(c)
            times.append(x["start"] + (x["end"] - x["start"]) * k / max(len(cs), 1))
            where.append((u, pos))
    return chars, times, where


def snippet(units, where, i1, i2, pad=12):
    if not where:
        return ""
    k1 = min(i1, len(where) - 1)
    k2 = min(max(i2 - 1, i1), len(where) - 1)
    u, p = where[k1]
    text = units[u]["text"]
    q = where[k2][1] if where[k2][0] == u else len(text) - 1
    a, b = max(0, p - pad), min(len(text), q + 1 + pad)
    return ("…" if a > 0 else "") + text[a:b] + ("…" if b < len(text) else "")


def compare(main, comp):
    a, ta, wa = char_track(main)
    b, tb, wb = char_track(comp)
    ops = difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes()
    merged = []  # 只隔 1–2 個相同字的差異合併成一處
    for op in ops:
        if op[0] == "equal":
            if merged and merged[-1][0] != "equal" and op[2] - op[1] <= 2:
                merged.append(("gap",) + op[1:])
            else:
                merged.append(op)
            continue
        if len(merged) >= 2 and merged[-1][0] == "gap":
            merged.pop()
            prev = merged.pop()
            op = ("replace", prev[1], op[2], prev[3], op[4])
        merged.append(op)
    items = []
    for op in merged:
        if op[0] in ("equal", "gap"):
            continue
        _, i1, i2, j1, j2 = op
        sa, sb = "".join(a[i1:i2]), "".join(b[j1:j2])
        t = tb[j1] if j1 < len(tb) else (ta[i1] if i1 < len(ta) else 0)
        na = len(FILLER_RE.sub("", sa.translate(VARIANTS)))  # 去掉贅字後的實際字數
        nb = len(FILLER_RE.sub("", sb.translate(VARIANTS)))
        if nb - na >= 6:
            why, level = f"主稿可能漏字或漏句：對照稿多出「{sb}」", 1
        elif na - nb >= 6:
            why, level = f"對照稿沒有「{sa}」：可能是主稿多出來的，或對照稿漏掉", 2
        else:
            why, level = f"兩稿用字不同：主稿「{sa or '（無）'}」／對照稿「{sb or '（無）'}」", 3
        if level == 3 and trivial_diff(sa, sb):
            continue
        it = {"t": t, "level": level, "why": why,
              "main": snippet(main, wa, i1, i2), "comp": snippet(comp, wb, j1, j2)}
        if level == 2 and na >= 25:  # 主稿多出一大段，對照稿完全沒有：可能是幻覺或現場播放的影片
            it["why"] = f"主稿多出一大段（{na} 字），對照稿沒有：可能是模型自行編造，或現場播放影片，請優先回聽"
            it["flag"] = "幻覺"
        elif KEY_RE.search(sa + sb):
            it["key"] = True
        items.append(it)
    return group_items(items)


# 真人錄音測試（2026-12-11）：贅字（這個、那、好…）與異體字（作／做）造成大量無意義差異，先濾掉
FILLER_RE = re.compile(r"這個|那個|就是說|就是|然後|其實|所以|因為|好像|的話|那麼|那|好|呢|啊|啦|吧|喔|嗯|欸|哦|耶|也|就|我們|你|們|的|了|是|在|有")
VARIANTS = str.maketrans({"作": "做", "劃": "畫", "台": "臺", "裡": "裏", "著": "着", "得": "的", "地": "的", "妳": "你", "祂": "他", "她": "他", "它": "他"})


KEY_RE = re.compile(r"[0-9０-９A-Za-z]|[一二三四五六七八九十百千萬億兩零]")  # 數字、英文縮寫


def trivial_diff(sa, sb):
    """兩邊去掉贅字、統一異體字後相同（或都只剩 1 個字以內），就不列入請回聽清單。"""
    xa = FILLER_RE.sub("", sa.translate(VARIANTS))
    xb = FILLER_RE.sub("", sb.translate(VARIANTS))
    return xa == xb or (len(xa) <= 1 and len(xb) <= 1 and (not xa or not xb))


def group_items(items):
    """同一句附近（3 秒內）的「用字不同」合併成一筆，避免一句話拆成好幾筆。"""
    out = []
    for it in items:
        last = out[-1] if out else None
        if last and it["level"] == 3 and last["level"] == 3 and it["t"] - last["t"] <= 3 and it["main"] == last["main"]:
            last["why"] += "；" + it["why"].replace("兩稿用字不同：", "")
            last["comp"] = it["comp"] if len(it["comp"]) > len(last["comp"]) else last["comp"]
            continue
        out.append(dict(it))
    return out


def term_hits(units, terms):
    if not terms:
        return []
    from pypinyin import lazy_pinyin
    hits = []
    for term in terms:
        if not re.fullmatch(r"[\u4e00-\u9fff]+", term):
            continue
        tp, n = lazy_pinyin(term), len(term)
        for x in units:
            text = x["text"]
            for k in range(len(text) - n + 1):
                w = text[k:k + n]
                if w != term and re.fullmatch(r"[\u4e00-\u9fff]+", w) and lazy_pinyin(w) == tp:
                    hits.append({"t": x["start"], "level": 3, "why": f"術語表：「{w}」可能應為「{term}」（同音）",
                                 "main": text, "comp": ""})
    return hits


# ---------------- 輸出 ----------------
def tag(u, with_speaker):
    return f"【{hms(u['start'])} {u['speaker']}】" if with_speaker and u.get("speaker") else f"【{hms(u['start'])}】"


def clean_paragraphs(units, with_speaker):
    """乾淨版：去掉時間與標記，同一位發言人連續的句子併成一段；段落間隔超過 3 秒也分段。"""
    paras, cur, who, last_end = [], [], None, None
    for u in units:
        brk = (with_speaker and u.get("speaker") != who) or (last_end is not None and u["start"] - last_end > 3) or len(cur) >= 8
        if cur and brk:
            paras.append((who, cur))
            cur = []
        cur.append(u["text"])
        who, last_end = u.get("speaker"), u["end"]
    if cur:
        paras.append((who, cur))
    out = []
    for w, ss in paras:
        text = ""
        for s in ss:
            if not text:
                text = s
            elif re.search(r"[A-Za-z0-9.,!?]$", text) and re.match(r"[A-Za-z0-9]", s):
                text += " " + s
            elif re.search(r"[。，、！？；：,.!?]$", text):
                text += s
            else:
                text += "，" + s
        if re.search(r"[\u4e00-\u9fff]$", text):
            text += "。"
        out.append((w, text))
    return out


def write_docx(path, title, units, with_speaker, translated):
    from docx import Document
    from docx.shared import Pt, RGBColor
    from docx.oxml.ns import qn
    doc = Document()
    st = doc.styles["Normal"]
    st.font.name = "Microsoft JhengHei"
    st.font.size = Pt(11)
    st.element.rPr.rFonts.set(qn("w:eastAsia"), "Microsoft JhengHei")
    doc.add_heading(title, level=1)
    if translated:
        tbl = doc.add_table(rows=1, cols=3)
        tbl.style = "Table Grid"
        for c, h in zip(tbl.rows[0].cells, ["時間／發言人", "原文", "繁體中文翻譯"]):
            c.text = h
        for u in units:
            r = tbl.add_row().cells
            r[0].text = tag(u, with_speaker)
            r[1].text = u["text"]
            r[2].text = u.get("zh", "")
    else:
        for u in units:
            p = doc.add_paragraph()
            run = p.add_run(tag(u, with_speaker))
            run.bold = True
            run.font.color.rgb = RGBColor(0x1F, 0x3A, 0x68)
            p.add_run(u["text"])
    doc.save(path)


def write_clean_docx(path, title, units, with_speaker):
    from docx import Document
    from docx.shared import Pt
    from docx.oxml.ns import qn
    doc = Document()
    st = doc.styles["Normal"]
    st.font.name = "Microsoft JhengHei"
    st.font.size = Pt(12)
    st.element.rPr.rFonts.set(qn("w:eastAsia"), "Microsoft JhengHei")
    doc.add_heading(title, level=1)
    for who, text in clean_paragraphs(units, with_speaker):
        doc.add_paragraph(f"{who}：{text}" if with_speaker and who else text)
    doc.save(path)


def write_summary_docx(path, title, s):
    from docx import Document
    from docx.shared import Pt, RGBColor
    from docx.oxml.ns import qn
    doc = Document()
    for name in ("Normal", "Heading 1", "Heading 2", "List Bullet", "List Number"):
        st = doc.styles[name]
        st.font.name = "Microsoft JhengHei"
        st.element.get_or_add_rPr().get_or_add_rFonts().set(qn("w:eastAsia"), "Microsoft JhengHei")
    doc.styles["Normal"].font.size = Pt(12)
    doc.add_heading(title, level=1)
    run = doc.add_paragraph().add_run("⚠ " + SUMMARY_NOTE)
    run.bold = True
    run.font.color.rgb = RGBColor(0xB4, 0x23, 0x18)

    def rows(items):
        for x in items:
            p = doc.add_paragraph(style="List Bullet")
            if x["t"] is not None:
                r = p.add_run(f"【{hms(x['t'])}】")
                r.bold = True
                r.font.color.rgb = RGBColor(0x1F, 0x3A, 0x68)
            p.add_run(x["text"])

    doc.add_heading("一、三句話摘要", level=2)
    for x in s["summary"]:
        doc.add_paragraph(x, style="List Number")
    doc.add_heading("二、重點", level=2)
    rows(s["points"])
    doc.add_heading("三、待確認", level=2)
    if s["check"]:
        rows(s["check"])
    else:
        doc.add_paragraph("AI 沒有列出，仍請自行回聽重要內容。")
    doc.save(path)


def text_line(u, with_speaker):
    return tag(u, with_speaker) + u["text"] + (f"\n　　（譯）{u['zh']}" if u.get("zh") else "")


def write_transcript(out, name, units, with_speaker):
    """逐字稿的各種檔案（轉稿後、以及在工具裡改字存檔時共用）。"""
    (out / "逐字稿.txt").write_text("\n".join(text_line(u, with_speaker) for u in units) + "\n", encoding="utf-8")
    srt = []
    for i, u in enumerate(units, 1):
        who = f"{u['speaker']}：" if with_speaker and u.get("speaker") else ""
        srt += [str(i), f"{srt_time(u['start'])} --> {srt_time(u['end'])}", who + u["text"] +
                (f"\n{u['zh']}" if u.get("zh") else ""), ""]
    (out / "字幕.srt").write_text("\n".join(srt), encoding="utf-8")
    write_docx(out / "逐字稿.docx", f"逐字稿：{name}", units, with_speaker, any(u.get("zh") for u in units))
    write_clean_docx(out / "逐字稿_乾淨版.docx", f"逐字稿：{name}", units, with_speaker)


def save_data(out, audio_path, units, official):
    """給「編輯逐字稿」用的資料：每句的時間、文字、錄音檔位置。"""
    rows = [{k: u[k] for k in ("start", "end", "text", "lang", "speaker", "zh") if u.get(k) is not None} for u in units]
    d = {"version": VERSION, "audio": str(audio_path), "official": bool(official), "units": rows,
         "docx_time": (out / "逐字稿.docx").stat().st_mtime}
    (out / "資料.json").write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")


def load_data(out):
    """讀回一份轉稿結果；舊版（沒有 資料.json）就從 逐字稿.txt 讀。"""
    out = Path(out)
    f = out / "資料.json"
    if f.exists():
        return json.loads(f.read_text(encoding="utf-8"))
    units = []
    for x in (out / "逐字稿.txt").read_text(encoding="utf-8").splitlines():
        m = re.match(r"【(\d+:\d+:\d+)(?: ([^】]+))?】(.*)", x)
        if m:
            units.append({"start": float(_sec(m[1])), "text": m[3], **({"speaker": m[2]} if m[2] else {})})
        elif units and x.strip().startswith("（譯）"):
            units[-1]["zh"] = x.strip()[3:]
    for a, b in zip(units, units[1:] + [None]):
        a["end"] = b["start"] if b else a["start"] + 5
    stem = out.name[len("轉稿結果_"):]
    audio = next((p for p in sorted(out.parent.glob("*")) if p.is_file() and p.stem == stem), None)
    return {"audio": str(audio or ""), "official": "公務" in stem, "units": units}


# ---------------- 主流程 ----------------
def process(audio_path, scenario="class", lang="zh", diarize_on=False, translate_on=False, say=print,
            extra_terms=None, punct_on=False, summary_on=False, on_summary=None, fast=False, official=False):
    from faster_whisper import decode_audio
    audio_path = Path(audio_path).resolve()
    out = audio_path.parent / f"轉稿結果_{audio_path.stem}"
    out.mkdir(exist_ok=True)
    t_all = time.time()
    net0, cloud0 = dict(NET), len(ai.USED)
    # 檔名有「公務」，或這份結果以前是在公務模式下做的，就算現在沒開公務模式，也一律只用本機
    old = False
    if (out / "資料.json").exists():
        try:
            old = load_data(out).get("official", False)
        except Exception:
            old = True
    official = bool(official or ai.PREFS["official"] or old or "公務" in audio_path.name)
    log = [f"錄音轉稿工具 {VERSION}", f"錄音檔：{audio_path.name}", f"情境：{SCENARIOS[scenario]}" +
           ("" if scenario == "intl" else f"／{LANGS[lang]}"),
           f"方式：{'速度優先（轉一次，不做兩稿比對）' if fast else '品質優先（轉兩次，互相比對）'}" + ("／公務模式，只用本機" if official else ""),
           f"開始：{time.strftime('%Y-%m-%d %H:%M:%S')}", ""]
    say(f"讀取錄音：{audio_path.name}")
    audio = decode_audio(str(audio_path), sampling_rate=16000)
    dur = len(audio) / 16000
    log.append(f"錄音長度：{hms(dur)}")
    models = Models(say)
    terms = load_terms()
    extra = [x.strip() for x in re.split(r"[,，、;；\s]+", extra_terms or "") if x.strip()]
    if extra:  # 本次講者姓名、主題關鍵字：放在最前面，優先給模型參考
        terms = extra + [t for t in terms if t not in extra]
        log.append("本次講者與關鍵字：" + "、".join(extra))
    hot = "，".join(terms)[:200] if terms else None

    def timed(label, fn):
        t0 = time.time()
        r = fn()
        log.append(f"{label}：{time.time() - t0:.1f} 秒（{models.device}）")
        return r

    breeze_ok, breeze_msg = check_model("breeze")
    whisper_ok, whisper_msg = check_model("whisper")
    if not breeze_ok:
        say(f"⚠ {breeze_msg}。這次改用 Whisper large-v3 轉稿，不做兩稿比對。")
        log.append(f"⚠ {breeze_msg}：改用 Whisper 單一模型，沒有兩稿比對")
    if not whisper_ok and (scenario == "intl" or not breeze_ok):
        raise RuntimeError(f"{whisper_msg}。語音模型都讀不到，無法轉稿；錄音檔仍保留在原處。")

    if fast and scenario == "intl":
        say("1/3 切出講話片段並逐段判斷語言…")
        m = models.get("turbo")
        runs = timed("切段與語言判斷", lambda: lang_runs(m, audio))
        zh_en = breeze_ok and sum(r["lang"] in ("zh", "en") for r in runs)
        say(f"2/3 轉寫（{len(runs)} 段，速度優先）…")
        main, comp = [], []

        def part(mod, want, model_name):
            for r in runs:
                if want(r["lang"]):
                    seg = audio[int(r["start"] * 16000): int(r["end"] * 16000)]
                    for x in run_asr(mod, seg, r["lang"]):
                        main.append(dict(x, start=x["start"] + r["start"], end=x["end"] + r["start"], model=model_name,
                                         text=s2tw(x["text"]) if r["lang"] == "zh" else x["text"]))
        timed("Whisper turbo（其他語言）", lambda: part(m, lambda g: not (zh_en and g in ("zh", "en")), "Whisper turbo"))
        if zh_en:
            m = None  # 先放掉，避免兩個模型同時佔顯示卡
            b = models.get("breeze")
            timed("Breeze（中英文片段）", lambda: part(b, lambda g: g in ("zh", "en"), "Breeze"))
            b = None
        main.sort(key=lambda u: u["start"])
        m = None
        main_name, comp_name = "速度優先：Whisper turbo" + ("＋Breeze（中英文句）" if zh_en else ""), "（無）"
    elif fast:
        use = "turbo" if lang == "en" or not breeze_ok else "breeze"
        say(f"1/3 用 {MODEL_LABEL[use]} 快速轉寫…")
        ml = "en" if lang == "en" else ("zh" if use == "breeze" or lang == "zh" else None)
        m = models.get(use)
        main = timed(f"{MODEL_LABEL[use]}（速度優先）", lambda: run_fast(
            m, audio, ml, hotwords=hot if use == "breeze" else None, multilingual=ml is None))
        m, comp = None, []
        for u in main:
            if ml is None:
                u["lang"] = "zh"
            if u["lang"] == "zh":
                u["text"] = s2tw(u["text"])
        main_name, comp_name = f"速度優先：{MODEL_LABEL[use]}", "（無）"
    elif scenario == "intl":
        # 2026-12-11 日韓語實測修正：原本先讓 Whisper 多語模式整段轉寫再判斷語言，
        # 語言在句中切換時，Whisper 會把中文直接譯成韓文，或整段漏掉。
        # 改成：先用 VAD 切出有人講話的片段，每 2 秒判斷一次語言，同語言的連續片段合併，
        # 再用「指定語言」分別轉寫。
        say("1/3 切出講話片段並逐段判斷語言…")
        m = models.get("whisper")
        t0 = time.time()
        runs = lang_runs(m, audio)
        log.append(f"切段與語言判斷：{time.time() - t0:.1f} 秒（{models.device}），共 {len(runs)} 段")
        say(f"2/3 用 Whisper large-v3 依各段語言轉寫（{len(runs)} 段）…")
        t0 = time.time()
        wtexts = []
        for r in runs:
            seg = audio[int(r["start"] * 16000): int(r["end"] * 16000)]
            wtexts.append(run_asr(m, seg, r["lang"], words=r["lang"] not in ("zh", "en")))
        log.append(f"Whisper large-v3（指定語言）：{time.time() - t0:.1f} 秒")
        say("3/3 中文、英文片段改用 Breeze 轉寫（主稿）…")
        m = None  # 先放掉 Whisper，否則兩個模型同時佔顯示卡，Breeze 會慢十幾倍
        b = models.get("breeze")
        t0 = time.time()
        main, comp = [], []
        for r, wl in zip(runs, wtexts):
            off = r["start"]
            wl = [dict(x, start=x["start"] + off, end=x["end"] + off, lang=r["lang"],
                       low=[(t + off, w) for t, w in x.get("low", [])],
                       text=s2tw(x["text"]) if r["lang"] == "zh" else x["text"]) for x in wl]
            if r["lang"] in ("zh", "en") and breeze_ok:
                seg = audio[int(r["start"] * 16000): int(r["end"] * 16000)]
                bl = run_asr(b, seg, r["lang"], hotwords=hot if r["lang"] == "zh" else None, words=True)
                main += [dict(x, start=x["start"] + off, end=x["end"] + off, lang=r["lang"], model="Breeze",
                              low=[(t + off, w) for t, w in x.get("low", [])],
                              text=s2tw(x["text"]) if r["lang"] == "zh" else x["text"]) for x in bl]
                comp += wl
            else:
                main += [dict(x, model="Whisper") for x in wl]
        if not breeze_ok:
            comp = []
        b = m = None
        log.append(f"Breeze 主稿（中英文片段）：{time.time() - t0:.1f} 秒（{models.device}）")
        langs = {}
        for u in main:
            langs[u["lang"]] = langs.get(u["lang"], 0) + 1
        log.append("偵測到的語言（句數）：" + "、".join(f"{k} {v}" for k, v in langs.items()))
        main_name, comp_name = "Breeze（中英文句）＋ Whisper large-v3（其他語言）", "Whisper large-v3（只比中英文句）"
    elif not breeze_ok or not whisper_ok:
        use = "whisper" if whisper_ok else "breeze"
        label = "Whisper large-v3" if use == "whisper" else "Breeze-ASR-25"
        say(f"1/3 用 {label} 轉寫（只有一個模型可用）…")
        # 中英夾雜：Whisper 指定中文時常把英文詞整段略掉，改用多語模式
        ml = {"en": "en", "mixed": None}.get(lang, "zh")
        # 2026-12-15 實測：Whisper 加上中文術語提示（hotwords）時，會把英文詞句整段略掉，所以 Whisper 不加提示
        main = timed(f"{label} 主稿", lambda: run_asr(models.get(use), audio, ml,
                                                     hotwords=hot if use == "breeze" and ml != "en" else None,
                                                     multilingual=ml is None, words=True))
        comp = []
        for u in main:
            if ml is None:
                u["lang"] = "zh"
            if u["lang"] == "zh":
                u["text"] = s2tw(u["text"])
        main_name, comp_name = label, "（無：另一個模型讀不到，這次沒有比對）"
    else:
        if lang == "en":
            say("1/3 用 Whisper large-v3 轉寫英文（主稿）…")
            main = timed("Whisper large-v3 主稿（英文）", lambda: run_asr(models.get("whisper"), audio, "en", words=True))
            say("2/3 用 Breeze 轉寫一次做對照…")
            comp = timed("Breeze 對照稿", lambda: run_asr(models.get("breeze"), audio, "en"))
            main_name, comp_name = "Whisper large-v3", "Breeze-ASR-25"
        else:
            say("1/3 用 Breeze 轉寫（主稿，繁體）…")
            main = timed("Breeze-ASR-25 主稿", lambda: run_asr(models.get("breeze"), audio, "zh", hotwords=hot, words=True))
            say("2/3 用 Whisper large-v3 轉寫一次做對照…")
            comp = timed("Whisper large-v3 對照稿", lambda: run_asr(models.get("whisper"), audio, None, multilingual=(lang == "mixed")))
            for u in comp:
                u["text"] = s2tw(u["text"])
            main_name, comp_name = "Breeze-ASR-25", "Whisper large-v3（OpenCC 轉繁）"
        for u in main:
            if u["lang"] == "zh":
                u["text"] = s2tw(u["text"])
    models.free()
    log.append(f"主稿：{main_name}；對照稿：{comp_name}")

    with_speaker = False
    if diarize_on and main:
        say("區分發言人中…")
        t0 = time.time()
        labels = diarize(audio, main, say)
        if labels:
            for u, s in zip(main, labels):
                u["speaker"] = s
            with_speaker = True
            log.append(f"區分發言人：{len(set(labels))} 位，{time.time() - t0:.1f} 秒（CPU，3D-Speaker ERes2Net）")

    translated = False
    if translate_on:
        foreign = {i: u["text"] for i, u in enumerate(main) if u.get("lang") not in ("zh", None) or is_foreign_text(u["text"])}
        if foreign:
            say(f"翻譯 {len(foreign)} 句非中文內容（{ai.label(ai.backend(official))}）…")
            t0 = time.time()
            tr = translate(foreign, say, official)
            if tr:
                for i, z in tr.items():
                    main[i]["zh"] = z
                translated = True
                log.append(f"翻譯：{len(tr)}/{len(foreign)} 句，{time.time() - t0:.1f} 秒（{ai.label(ai.backend(official))}）")
            else:
                log.append("翻譯：略過（AI 沒有開或沒有回應）")

    if translated:
        notes = 0
        for u in main:
            z = u.get("zh")
            if not z:
                continue
            z = re.sub(r"\[([^\]]+)\]", r"〔\1〕", z)  # 模型偶爾用 [ ] 代替〔〕
            tips = []
            if "〔" in z:
                tips.append("〔〕內是人名地名，請對照原文")
            src_num = re.findall(r"\d+", u["text"])
            if src_num and any(n not in z and cn_num(n) not in z for n in src_num):
                tips.append("原文數字 " + "、".join(src_num) + " 請核對")
            if u.get("lang") == "th":
                tips.append("泰語轉稿錯字較多，請對照原文")
            if tips:
                u["zh"] = z + "（" + "；".join(tips) + "）"
                notes += 1
        log.append(f"翻譯附註：{notes} 句加註「請對照原文」")

    punct_changed = []
    if punct_on:
        say("補標點中（LM Studio 本機，只加標點不改字）…")
        t0 = time.time()
        done, punct_changed = punctuate(main, say)
        if done is None:
            log.append("補標點：略過（LM Studio 未執行或模型未載入）")
        else:
            for i, t in done.items():
                main[i]["text"] = t
            log.append(f"補標點：{len(done)} 句，{time.time() - t0:.1f} 秒；{len(punct_changed)} 句模型改到字，保留原文未加標點")

    say("3/3 比對兩份稿子…" if comp else "3/3 整理結果…")
    items = compare(main, comp) + term_hits(main, terms) + low_conf_items(main)
    items.sort(key=lambda x: (x["t"], x["level"]))
    n1 = sum(1 for x in items if x["level"] == 1)

    write_transcript(out, audio_path.stem, main, with_speaker)
    if comp:
        (out / "對照稿.txt").write_text("\n".join(tag(u, False) + u["text"] for u in comp) + "\n", encoding="utf-8")
    save_data(out, audio_path, main, official)

    esc = lambda s: s.replace("|", "／").replace("\n", " ")
    md = [f"# 請回聽清單：{audio_path.name}", "",
          f"共 {len(items)} 處，其中**可能漏句 {n1} 處**（標 ⚠）。工具只列出兩份稿子對不上的地方，不會自動挑選或改正；"
          "請按時間點回聽原音，再自己修改「逐字稿.docx」。", ""]
    mark = lambda x: ("⚠ " if x["level"] == 1 else "") + ("★ " if x.get("key") else "") + ("？ " if x.get("low") else "")
    big = [x for x in items if x["level"] in (1, 2)]
    key = [x for x in items if x["level"] == 3 and x.get("key")]
    if (big or key) and len(items) > 30:
        md += ["說明：⚠ 可能漏句；★ 差異含數字或英文（縮寫、人名），最容易影響內容；？ 模型自己沒把握的詞。", ""]
        if big:
            md += ["## 一、先看這幾處（整段對不上，最可能漏句、多句或模型自行編造）", "",
                   "| 時間 | 原因 | 主稿 | 對照稿 |", "|---|---|---|---|"]
            md += [f"| {hms(x['t'])} | {mark(x)}{esc(x['why'])} | {esc(x['main'])} | {esc(x['comp'])} |" for x in big]
            md += [""]
        if key:
            md += ["## 二、再看數字、英文、人名（★）", "",
                   "| 時間 | 原因 | 主稿 | 對照稿 |", "|---|---|---|---|"]
            md += [f"| {hms(x['t'])} | {mark(x)}{esc(x['why'])} | {esc(x['main'])} | {esc(x['comp'])} |" for x in key]
            md += [""]
        md += ["## 三、全部（依時間）", ""]
    md += ["| # | 時間 | 原因 | 主稿 | 對照稿 |", "|---|---|---|---|---|"]
    for i, x in enumerate(items, 1):
        md.append(f"| {i} | {hms(x['t'])} | {mark(x)}{esc(x['why'])} | {esc(x['main'])} | {esc(x['comp'])} |")
    if not items:
        md.append("| – | – | " + ("這次只轉一次，沒有做兩稿比對；請自行通讀逐字稿" if not comp
                                 else "兩份稿子內容一致，沒有需要回聽的地方") + " | | |")
    elif fast:
        md.insert(2, "> 這次用「速度優先」，只轉一次、沒有兩稿比對，清單只列模型沒把握的句子和術語表同音字。"
                     "重要的錄音請在「AI 設定」改成「品質優先」再轉一次。\n")
    elif not comp:
        md.insert(2, "> ⚠ 這次只有一個模型可用（另一個模型檔讀不到），沒有做兩稿比對，清單只列模型沒把握的詞和術語表同音字。\n")
    if punct_changed:
        md += ["", "## 補標點時模型想改字的句子（已保留原文，未加標點）", ""]
        md += [f"- {hms(main[i]['start'])} {esc(main[i]['text'])}" for i in punct_changed]
    (out / "請回聽清單.md").write_text("\n".join(md) + "\n", encoding="utf-8")

    # 逐字稿等檔案都寫好之後才做摘要：摘要失敗也不影響逐字稿
    summarized = False
    if summary_on and main:
        say(f"整理重點摘要中（{ai.label(ai.backend(official))}）…")
        t0 = time.time()
        s = summarize(main, say, official)
        if s:
            try:
                write_summary_docx(out / "重點摘要.docx", f"重點摘要：{audio_path.stem}", s)
                (out / "重點摘要.txt").write_text(f"重點摘要：{audio_path.stem}\n⚠ {SUMMARY_NOTE}\n\n{summary_text(s)}\n", encoding="utf-8")
                summarized = True
                log.append(f"重點摘要：{len(s['points'])} 點，{time.time() - t0:.1f} 秒（{ai.label(ai.backend(official))}）")
                if on_summary:
                    on_summary(summary_text(s))
            except OSError as e:
                say(f"⚠ 重點摘要.docx 存不進去（檔案是不是正開著？），逐字稿不受影響：{e}")
        if not summarized:
            log.append("重點摘要：沒有產生（原因見畫面訊息；逐字稿不受影響）")

    blocked = NET["blocked"] - net0["blocked"]
    sent = sorted(set(ai.USED[cloud0:]))
    log += ["", f"句數：{len(main)}；請回聽：{len(items)} 處（可能漏句 {n1}）",
            f"總耗時：{time.time() - t_all:.1f} 秒",
            ("⚠ 本次有把（或嘗試把）逐字稿文字送到雲端：" + "、".join(f"{ai.BACKENDS[x]}（{ai.VENDOR[x]}）" for x in sent) + "。聲音檔沒有送出。")
            if sent else
            "本次未連網：程式封鎖所有對外連線，" + (f"攔下 {blocked} 次連線嘗試。" if blocked else "沒有任何連外嘗試。") +
            ("唯一的連線是這台電腦上的 LM Studio（127.0.0.1）。" if NET["local"] > net0["local"] else ""),
            f"CUDA 函式庫：{CUDA_DIR or '未找到（只能用 CPU）'}"]
    (out / "處理紀錄.txt").write_text("\n".join(log) + "\n", encoding="utf-8")
    say(f"完成：{len(main)} 句，請回聽 {len(items)} 處（可能漏句 {n1}），{time.time() - t_all:.0f} 秒")
    say(f"結果資料夾：{out}")
    return out


def main(argv):
    import argparse
    p = argparse.ArgumentParser()
    p.add_argument("--scenario", default="class", choices=list(SCENARIOS))
    p.add_argument("--lang", default="zh", choices=list(LANGS))
    p.add_argument("--diarize", action="store_true")
    p.add_argument("--translate", action="store_true")
    p.add_argument("--punct", action="store_true", help="用 LM Studio 補標點（只加標點不改字）")
    p.add_argument("--summary", action="store_true", help="用 LM Studio 產生 重點摘要.docx")
    p.add_argument("--fast", action="store_true", help="速度優先：只轉一次，不做兩稿比對")
    p.add_argument("--official", action="store_true", help="公務模式：只用本機 AI")
    p.add_argument("--terms", default="", help="本次講者姓名、主題關鍵字，用逗號分隔")
    p.add_argument("files", nargs="+")
    a = p.parse_args(argv)
    for f in a.files:
        process(f, a.scenario, a.lang, a.diarize, a.translate, extra_terms=a.terms, punct_on=a.punct,
                summary_on=a.summary, fast=a.fast, official=a.official)


if __name__ == "__main__":
    main(sys.argv[1:])
