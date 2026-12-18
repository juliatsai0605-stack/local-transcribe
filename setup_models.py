"""下載並準備語音模型（install.ps1 會自動呼叫）。

全部從模型的官方或原始 Hugging Face 頁面下載，固定版本，下載後核對 SHA-256。
Breeze-ASR-25 官方只提供 Transformers 格式，所以會在你的電腦上用 CTranslate2 轉成
faster-whisper 格式（float16，只改儲存格式，不改權重）。轉檔用的暫存環境和原始檔，轉完就刪。

用法：
  .venv\\Scripts\\python.exe setup_models.py            # 下載全部缺少的模型
  .venv\\Scripts\\python.exe setup_models.py --check    # 只檢查，不下載
  .venv\\Scripts\\python.exe setup_models.py --skip-breeze
"""
import argparse
import hashlib
import os
import shutil
import subprocess
import sys
from pathlib import Path

TOOL = Path(__file__).resolve().parent
MODELS = TOOL / "models"

# 版本與雜湊於 2026-12-18 從 Hugging Face API 讀取。
WHISPER = dict(repo="Systran/faster-whisper-large-v3", rev="edaa852ec7e145841d8ffdb056a99866b5f0a478",
               dest="faster-whisper-large-v3",
               files=["config.json", "model.bin", "preprocessor_config.json", "tokenizer.json", "vocabulary.json"],
               sha={"model.bin": "69f74147e3334731bc3a76048724833325d2ec74642fb52620eda87352e3d4f1"})
TURBO = dict(repo="mobiuslabsgmbh/faster-whisper-large-v3-turbo", rev="0a363e9161cbc7ed1431c9597a8ceaf0c4f78fcf",
             dest="faster-whisper-large-v3-turbo",
             files=["config.json", "model.bin", "preprocessor_config.json", "tokenizer.json", "vocabulary.json"],
             sha={"model.bin": "e76620f83d5f5b69efd3d87e3dc180c1bd21df9fbebacfd4335e5e1efcc018da"})
SPEAKER = dict(repo="csukuangfj/speaker-embedding-models", rev="0743f301363dec56491a490f6d6cbc9d67f9a3bf",
               file="3dspeaker_speech_eres2net_base_sv_zh-cn_3dspeaker_16k.onnx",
               sha="1a331345f04805badbb495c775a6ddffcdd1a732567d5ec8b3d5749e3c7a5e4b")
BREEZE = dict(repo="MediaTek-Research/Breeze-ASR-25", rev="cffe7ccb404d025296a00758d0a33468bec3a9d0",
              dest="breeze-asr-25-ct2",
              files=["added_tokens.json", "config.json", "generation_config.json", "merges.txt", "model.safetensors",
                     "normalizer.json", "preprocessor_config.json", "special_tokens_map.json", "tokenizer.json",
                     "tokenizer_config.json", "vocab.json", "LICENSE"],
              sha={"model.safetensors": "c5d952b3bc03ea277209aff0ef5b5c4c055d74449ff794c02d8f4e315fdef6b6"})
# 轉檔用的暫存環境（CPU 版 PyTorch，約 1 GB，轉完刪除）
CONVERT_PKGS = ["torch==2.11.0", "transformers==5.23.0", "ctranslate2==4.9.2"]
TORCH_INDEX = "https://download.pytorch.org/whl/cpu"


def say(msg):
    print(msg, flush=True)


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(8 * 1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def fetch(repo, rev, filename, dest_dir, expect_sha=None):
    from huggingface_hub import hf_hub_download
    dest_dir.mkdir(parents=True, exist_ok=True)
    target = dest_dir / filename
    if target.exists() and (not expect_sha or sha256(target) == expect_sha):
        say(f"  已有 {filename}")
        return target
    say(f"  下載 {repo} / {filename} …")
    p = Path(hf_hub_download(repo_id=repo, revision=rev, filename=filename, local_dir=str(dest_dir)))
    if expect_sha:
        got = sha256(p)
        if got != expect_sha:
            p.unlink(missing_ok=True)
            raise SystemExit(f"雜湊不符，已刪除 {filename}（預期 {expect_sha}，實際 {got}）。請重新執行。")
        say(f"  SHA-256 相符：{filename}")
    return p


def ready(path):
    return (path / "model.bin").exists() if path.suffix != ".onnx" else path.exists()


def get_ct2(spec):
    dest = MODELS / spec["dest"]
    if ready(dest):
        say(f"✓ {spec['dest']} 已存在")
        return
    say(f"▶ {spec['repo']}")
    for f in spec["files"]:
        fetch(spec["repo"], spec["rev"], f, dest, spec["sha"].get(f))
    shutil.rmtree(dest / ".cache", ignore_errors=True)


def get_speaker():
    dest = MODELS / SPEAKER["file"]
    if dest.exists():
        say(f"✓ 發言人模型已存在")
        return
    say(f"▶ {SPEAKER['repo']}（3D-Speaker ERes2Net，ONNX）")
    fetch(SPEAKER["repo"], SPEAKER["rev"], SPEAKER["file"], MODELS, SPEAKER["sha"])
    shutil.rmtree(MODELS / ".cache", ignore_errors=True)


def get_breeze():
    dest = MODELS / BREEZE["dest"]
    if ready(dest):
        say("✓ breeze-asr-25-ct2 已存在")
        return
    raw = MODELS / "_breeze_raw"
    venv = TOOL / ".venv-convert"
    say(f"▶ {BREEZE['repo']}（下載原始檔約 3.1 GB，再轉成 faster-whisper 格式）")
    for f in BREEZE["files"]:
        fetch(BREEZE["repo"], BREEZE["rev"], f, raw, BREEZE["sha"].get(f))
    py = venv / "Scripts" / "python.exe"
    if not py.exists():
        say("  建立暫時的轉檔環境（CPU 版 PyTorch，約 1 GB，轉完會刪）…")
        subprocess.check_call([sys.executable, "-m", "venv", str(venv)])
    subprocess.check_call([str(py), "-m", "pip", "install", "--disable-pip-version-check", "-q",
                           "--extra-index-url", TORCH_INDEX] + CONVERT_PKGS)
    say("  轉檔中（約 2～5 分鐘，需要約 8 GB 記憶體）…")
    tmp = MODELS / (BREEZE["dest"] + ".tmp")
    shutil.rmtree(tmp, ignore_errors=True)
    subprocess.check_call([str(venv / "Scripts" / "ct2-transformers-converter.exe"), "--model", str(raw),
                           "--output_dir", str(tmp), "--copy_files", "tokenizer.json", "preprocessor_config.json",
                           "--quantization", "float16"])
    tmp.rename(dest)
    shutil.copy2(raw / "LICENSE", dest / "LICENSE")
    say("  清除轉檔暫存（原始檔與暫時環境）…")
    shutil.rmtree(raw, ignore_errors=True)
    shutil.rmtree(venv, ignore_errors=True)
    say("✓ breeze-asr-25-ct2 完成")


def check():
    items = [("Breeze-ASR-25（轉檔後）", MODELS / BREEZE["dest"]), ("Whisper large-v3", MODELS / WHISPER["dest"]),
             ("Whisper large-v3-turbo", MODELS / TURBO["dest"]), ("3D-Speaker 發言人模型", MODELS / SPEAKER["file"])]
    ok = True
    for name, p in items:
        r = ready(p)
        ok &= r
        say(f"{'✓' if r else '✗'} {name}：{p.relative_to(TOOL)}")
    return ok


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--skip-breeze", action="store_true")
    a = ap.parse_args()
    if a.check:
        sys.exit(0 if check() else 1)
    os.environ.setdefault("HF_HUB_DISABLE_TELEMETRY", "1")
    MODELS.mkdir(exist_ok=True)
    get_speaker()
    get_ct2(TURBO)
    get_ct2(WHISPER)
    if not a.skip_breeze:
        get_breeze()
    say("")
    sys.exit(0 if check() else 1)


if __name__ == "__main__":
    main()
