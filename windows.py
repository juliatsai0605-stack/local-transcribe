"""3.0 新增的三個視窗：AI 設定、連上你的 AI、編輯逐字稿。2026-12-17 Claude Code 撰寫。"""
import gc
import re
import shutil
import tempfile
import threading
import time
import tkinter as tk
import wave
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

import ai
import engine


def ui():
    import __main__
    import sys
    m = sys.modules.get("app") or __main__  # 直接執行 app.py 時，它的模組名稱是 __main__
    return m


class Win(tk.Toplevel):
    def __init__(self, app, title, w, h):
        super().__init__(app.root)
        m = ui()
        self.app, self.C, self.F, self.Btn, self.Segmented, self.Check = app, m.C, m.F, m.Btn, m.Segmented, m.Check
        self.title(title)
        k = app.k
        self.geometry(f"{int(w * k)}x{min(int(h * k), self.winfo_screenheight() - int(90 * k))}")
        self.configure(bg=self.C["card"])
        if app.icon:
            self.iconphoto(False, app.icon)
        self.transient(app.root)
        self.bind("<Escape>", lambda e: self.close())
        self.protocol("WM_DELETE_WINDOW", self.close)

    def close(self):
        self.destroy()
        self.app.root.after(300, gc.collect)  # 在主執行緒清掉視窗的變數，免得之後由背景執行緒清而出錯

    def later(self, fn):
        """背景工作做完後更新畫面；視窗已關就不做。"""
        self.app.ui(lambda: self.winfo_exists() and fn())

    def label(self, parent, text, size=11, bold=False, color="text", **kw):
        if not text.isascii() and "\\" not in text:
            text = text.replace(" ", "\u00a0")  # 一般空白會讓中文長句在奇怪的地方換行
        lb = tk.Label(parent, text=text, font=(self.F, size, "bold" if bold else "normal"), bg=parent["bg"],
                      fg=self.C[color], justify="left", anchor="w", **kw)
        return lb

    def row(self, parent, pady=4):
        f = tk.Frame(parent, bg=parent["bg"])
        f.pack(fill="x", pady=pady)
        return f


# ---------------- AI 設定 ----------------
class Settings(Win):
    def __init__(self, app):
        super().__init__(app, "AI 設定", 760, 640)
        p = tk.Frame(self, bg=self.C["card"])
        p.pack(fill="both", expand=True, padx=22, pady=16)
        self.label(p, "轉稿速度", 13, True).pack(anchor="w")
        self.speed = tk.StringVar(value=ai.PREFS["speed"])
        self.Segmented(self.row(p), {"fast": "速度優先", "quality": "品質優先"}, self.speed, command=self.save).pack(side="left")
        self.label(p, "速度優先：只轉一次，最快。品質優先：轉兩次互相比對，會列出要回聽的地方，慢很多；重要的錄音用這個。",
                   10, color="muted", wraplength=int(700 * app.k)).pack(anchor="w", pady=(0, 14))

        self.label(p, "用哪個 AI 整理重點、翻譯、回答問題", 13, True).pack(anchor="w")
        self.choice = tk.StringVar(value=ai.PREFS["backend"])
        self.rows = {}
        for b, name in ai.BACKENDS.items():
            r = self.row(p, 5)
            rb = tk.Radiobutton(r, text=name + ("（預設，不上傳）" if b == "lmstudio" else ""), value=b, variable=self.choice,
                                font=(self.F, 12), bg=self.C["card"], activebackground=self.C["card"], anchor="w",
                                width=27, command=self.pick)
            rb.pack(side="left")
            box = None
            if b != "lmstudio":
                box = ttk.Combobox(r, values=ai.MODEL_CHOICES[b], width=16, font=(self.F, 10))
                box.set(ai.PREFS["models"][b])
                box.bind("<<ComboboxSelected>>", self.save)
                box.bind("<FocusOut>", self.save)
                box.pack(side="left", padx=(0, 8))
            t = self.Btn(r, "測試", lambda b=b: self.test(b), color="gray", size=10, padx=10, pady=3)
            t.pack(side="left")
            st = self.label(r, "檢查中…", 10, color="muted")
            st.pack(side="left", padx=8, fill="x", expand=True)
            st.bind("<Configure>", lambda e, st=st: st.config(wraplength=max(120, e.width - 4)))
            self.rows[b] = (rb, box, t, st)
        self.warn = tk.Label(p, font=(self.F, 11, "bold"), bg=self.C["warn_bg"], fg=self.C["warn_fg"], anchor="w",
                             justify="left", padx=12, pady=8, wraplength=int(680 * app.k))
        self.warn.pack(fill="x", pady=(10, 6))
        self.label(p, "用的是你在這台電腦已經登入的 Claude Code、Codex、Gemini，本工具不會要求、也不會保存金鑰或密碼。"
                   "雲端 AI 失敗時會自動改用本機。", 10, color="muted", wraplength=int(700 * app.k)).pack(anchor="w")
        self.Btn(self.row(p, 12), "關閉", self.close, color="blue", size=12).pack(side="right")
        self.have = {"lmstudio": True}
        self.paint()
        threading.Thread(target=self.detect, daemon=True).start()

    def detect(self):
        for b in ai.BACKENDS:
            if b == "lmstudio":
                ok, text = True, "已載入，可以用" if engine.lmstudio_ready(1) else "沒有開或還沒載入模型"
            else:
                v = ai.cli_version(b)
                ok, text = bool(v), ("已安裝：" + re.sub(r"\s*\(.*\)", "", v)) if v else "這台電腦沒有安裝"
            self.have[b] = ok
            self.later(lambda b=b, text=text: (self.rows[b][3].config(text=text), self.paint()))

    def paint(self):
        off = ai.PREFS["official"]
        for b, (rb, box, t, st) in self.rows.items():
            on = b == "lmstudio" or (not off and self.have.get(b, False))
            rb.config(state="normal" if on else "disabled")
            t.enable(on)
            if box:
                box.config(state="normal" if on else "disabled")
        b = self.choice.get()
        if off:
            self.warn.config(text="公務模式開著：只能用本機 LM Studio，雲端 AI 已鎖住。")
        elif b != "lmstudio":
            self.warn.config(text=f"⚠ 選 {ai.BACKENDS[b]}：{ai.CLOUD_WARNING}")
        else:
            self.warn.config(text="本機 LM Studio：逐字稿不會離開這台電腦。")

    def pick(self):
        b = self.choice.get()
        if b != "lmstudio" and b != ai.PREFS["backend"] and not messagebox.askyesno(
                "會上傳到雲端", f"改用 {ai.BACKENDS[b]} 後，{ai.CLOUD_WARNING}\n\n聲音檔不會送出，只送文字。確定要用嗎？",
                icon="warning", default="no", parent=self):
            self.choice.set(ai.PREFS["backend"])
        self.save()

    def save(self, _=None):
        ai.PREFS["speed"] = self.speed.get()
        ai.PREFS["backend"] = self.choice.get()
        for b, (_, box, _, _) in self.rows.items():
            if box and box.get().strip():
                ai.PREFS["models"][b] = box.get().strip()
        ai.save_prefs()
        self.paint()
        self.app.paint_ai()

    def test(self, b):
        self.save()
        st = self.rows[b][3]
        st.config(text="測試中…", fg=self.C["muted"])

        def work():
            ok, text = ai.test(b, engine.ask_local, engine.lmstudio_ready)
            self.later(lambda: st.config(text=("✓ " if ok else "✗ ") + text, fg=self.C["green" if ok else "red"]))
        threading.Thread(target=work, daemon=True).start()


# ---------------- 連上你的 AI ----------------
class Connect(Win):
    def __init__(self, app):
        super().__init__(app, "連上你已經在用的 AI", 780, 660)
        p = tk.Frame(self, bg=self.C["card"])
        p.pack(fill="both", expand=True, padx=22, pady=16)
        wl = int(720 * app.k)
        self.label(p, "讓 Claude Code 或 Codex 直接讀你的逐字稿", 14, True).pack(anchor="w")
        self.label(p, "連上之後，可以在 Claude Code 或 Codex 裡說「讀最新的逐字稿，幫我整理重點」。只能讀，不能改或刪。"
                   "不用金鑰，預設不連，隨時可以移除。", 11, wraplength=wl).pack(anchor="w", pady=(4, 8))
        tk.Label(p, text="⚠\u00a0AI\u00a0讀到的" + ai.CLOUD_WARNING + "公務模式下做的逐字稿，永遠不會提供。", font=(self.F, 11, "bold"),
                 bg=self.C["warn_bg"], fg=self.C["warn_fg"], anchor="w", justify="left", padx=12, pady=8,
                 wraplength=wl - 30).pack(fill="x", pady=(0, 10))
        self.label(p, "AI 只能讀這個資料夾裡的轉稿結果", 12, True).pack(anchor="w")
        r = self.row(p)
        self.dir = self.label(r, ai.share_dir(engine.CFG["recordings_dir"]), 11, color="muted")
        self.dir.pack(side="left")
        self.Btn(r, "換資料夾", self.pick_dir, color="gray", size=10, padx=10, pady=3).pack(side="right")
        self.label(p, "選擇要連的 AI", 12, True).pack(anchor="w", pady=(10, 0))
        self.rows = {}
        for b in ("claude", "codex", "gemini"):
            r = self.row(p, 5)
            self.label(r, ai.BACKENDS[b], 12, width=12).pack(side="left")
            on = self.Btn(r, "一鍵連上", lambda b=b: self.set(b, True), color="blue", size=10, padx=10, pady=4)
            on.pack(side="left")
            off = self.Btn(r, "移除", lambda b=b: self.set(b, False), color="gray", size=10, padx=10, pady=4)
            off.pack(side="left", padx=6)
            st = self.label(r, "檢查中…", 10, color="muted")
            st.pack(side="left", fill="x", expand=True)
            st.bind("<Configure>", lambda e, st=st: st.config(wraplength=max(120, e.width - 4)))
            on.enable(False)
            off.enable(False)
            self.rows[b] = (on, off, st)
        self.manual = tk.Frame(p, bg=self.C["card"])
        self.label(p, "連上之後，把這段話貼給 AI 就能開工", 12, True).pack(anchor="w", pady=(12, 2))
        self.prompt = ("用 recording-notes 列出我的錄音逐字稿，讀最新的一份，用臺灣繁體中文整理：三句話摘要、重點（附時間）、"
                       "決議和待辦、需要我回聽確認的地方。逐字稿是語音辨識的，可能有錯字，不要補充逐字稿沒有的內容。")
        self.label(p, self.prompt, 11, color="muted", wraplength=wl).pack(anchor="w")
        r = self.row(p, 10)
        self.copy_btn = self.Btn(r, "複製開工指令", lambda: self.copy(self.prompt, self.copy_btn), color="blue", size=11, padx=12, pady=6)
        self.copy_btn.pack(side="left")
        self.Btn(r, "關閉", self.close, color="gray", size=11, padx=12, pady=6).pack(side="right")
        threading.Thread(target=self.detect, daemon=True).start()

    def copy(self, text, btn):
        self.clipboard_clear()
        self.clipboard_append(text)
        old = btn["text"]
        btn.config(text="已複製 ✓")
        self.after(1500, lambda: btn.winfo_exists() and btn.config(text=old))

    def detect(self):
        for b in self.rows:
            have = bool(ai.find_cli(b))
            self.show(b, have, have and ai.mcp_state(b))

    def show(self, b, have, linked, text=None, color="muted"):
        def do():
            on, off, st = self.rows[b]
            on.enable(have and not linked and not ai.PREFS["official"])
            off.enable(linked)
            st.config(text=text or ("這台電腦沒有安裝" if not have else "已連上" if linked else
                                    "公務模式開著，不能連" if ai.PREFS["official"] else "還沒連"), fg=self.C[color])
        self.later(do)

    def set(self, b, on):
        self.rows[b][2].config(text="設定中…", fg=self.C["muted"])

        def work():
            ok, text = ai.mcp_set(b, on)
            self.show(b, True, ai.mcp_state(b), ("✓ " if ok else "✗ ") + text, "green" if ok else "red")
            if not ok and on:
                self.later(lambda: self.show_manual(b))
        threading.Thread(target=work, daemon=True).start()

    def show_manual(self, b):
        for w in self.manual.winfo_children():
            w.destroy()
        cmd = ai.mcp_manual(b)
        self.label(self.manual, "也可以自己設定：複製下面這行，貼到終端機執行", 11, True).pack(anchor="w")
        self.label(self.manual, cmd, 10, color="muted", wraplength=int(700 * self.app.k)).pack(anchor="w")
        x = self.Btn(self.manual, "複製設定指令", lambda: self.copy(cmd, x), color="gray", size=10, padx=10, pady=4)
        x.pack(anchor="w", pady=4)
        self.manual.pack(fill="x", pady=6)

    def pick_dir(self):
        d = filedialog.askdirectory(parent=self, title="AI 可以讀哪個資料夾", initialdir=self.dir["text"])
        if d:
            ai.PREFS["share_dir"] = d
            ai.save_prefs()
            self.dir.config(text=d)


# ---------------- 編輯逐字稿 ----------------
LINE = re.compile(r"【(\d+):(\d+):(\d+)(?: ([^】]*))?】(.*)")


def parse_lines(text, units):
    """編輯後的文字 → 句子。用時間對回原來的句子；刪掉時間標記的行，併到上一句。"""
    out, k = [], 0
    for raw in text.splitlines():
        m = LINE.match(raw)
        if not m:
            x = raw.strip()
            if not x or not out:
                continue
            if x.startswith("（譯）"):
                out[-1]["zh"] = x[3:]
            else:
                out[-1]["text"] += x
            continue
        sec = int(m[1]) * 3600 + int(m[2]) * 60 + int(m[3])
        old = None
        for j in range(k, len(units)):
            if int(units[j]["start"]) == sec:
                old, k = units[j], j + 1
                break
            if units[j]["start"] > sec + 1:
                break
        u = {"start": old["start"] if old else float(sec), "end": old["end"] if old else sec + 3.0, "text": m[5].strip()}
        if old and old.get("lang"):
            u["lang"] = old["lang"]
        if (m[4] or "").strip():
            u["speaker"] = m[4].strip()
        out.append(u)
    return [u for u in out if u["text"]]


class Editor(Win):
    def __init__(self, app, out):
        super().__init__(app, "編輯逐字稿：" + Path(out).name.replace("轉稿結果_", ""), 980, 780)
        self.out, self.data = Path(out), engine.load_data(out)
        self.units = self.data["units"]
        self.pcm, self.tmp, self.n = None, Path(tempfile.mkdtemp(prefix="錄音轉稿播放_")), 0
        self.playing = None  # (開始秒數, 開始播放的時刻)
        top = tk.Frame(self, bg=self.C["card"])
        top.pack(fill="x", padx=16, pady=(12, 6))
        self.b_save = self.Btn(top, "儲存", self.save, color="blue", size=12, padx=16, pady=6)
        self.b_save.pack(side="left")
        self.b_stop = self.Btn(top, "■ 停止播放", self.stop, color="gray", size=11, padx=12, pady=6)
        self.b_stop.pack(side="left", padx=8)
        self.b_stop.enable(False)
        self.info = self.label(top, "點藍色的時間，就從那裡開始播放；文字可以直接改。", 11, color="muted")
        self.info.pack(side="left", padx=8)
        rep = tk.Frame(self, bg=self.C["card"])
        rep.pack(fill="x", padx=16, pady=(0, 8))
        self.label(rep, "全部取代", 11, color="muted").pack(side="left")
        self.find, self.to = tk.StringVar(), tk.StringVar()
        tk.Entry(rep, textvariable=self.find, font=(self.F, 11), relief="solid", bd=1, width=18).pack(side="left", padx=6, ipady=3)
        self.label(rep, "換成", 11, color="muted").pack(side="left")
        tk.Entry(rep, textvariable=self.to, font=(self.F, 11), relief="solid", bd=1, width=18).pack(side="left", padx=6, ipady=3)
        self.Btn(rep, "取代", self.replace, color="gray", size=10, padx=12, pady=4).pack(side="left")
        self.label(rep, "例如把「發言人A」換成真名", 10, color="muted").pack(side="left", padx=8)
        box = tk.Frame(self, bg=self.C["card"])
        box.pack(fill="both", expand=True, padx=16, pady=(0, 14))
        self.text = tk.Text(box, wrap="char", font=(self.F, 12), relief="flat", bg="#F8FAFC", fg=self.C["text"], padx=12,
                            pady=8, undo=True, spacing3=4)
        sb = ttk.Scrollbar(box, command=self.text.yview)
        self.text.config(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        self.text.pack(fill="both", expand=True)
        self.text.tag_config("time", foreground=self.C["blue"], underline=True)
        self.text.tag_config("now", background="#DBEAFE")
        self.text.tag_bind("time", "<Button-1>", self.click)
        self.text.tag_bind("time", "<Enter>", lambda e: self.text.config(cursor="hand2"))
        self.text.tag_bind("time", "<Leave>", lambda e: self.text.config(cursor="xterm"))
        ws = any(u.get("speaker") for u in self.units)
        for u in self.units:
            self.text.insert("end", engine.tag(u, ws), "time")
            self.text.insert("end", u["text"] + (f"\n　　（譯）{u['zh']}" if u.get("zh") else "") + "\n")
        self.text.edit_reset()
        self.text.edit_modified(False)
        self.bind("<Control-s>", lambda e: self.save())
        threading.Thread(target=self.load_audio, daemon=True).start()

    # 播放：先把錄音解碼到記憶體，點到哪裡就從那裡寫一小段 WAV，交給 Windows 播放
    def load_audio(self):
        try:
            from faster_whisper import decode_audio
            a = decode_audio(self.data["audio"], sampling_rate=16000)
            self.pcm = (a * 32767).clip(-32768, 32767).astype("<i2")
        except Exception:
            self.later(lambda: self.info.config(text="找不到原來的錄音檔，不能播放；文字仍然可以改。", fg=self.C["red"]))

    def click(self, e):
        m = LINE.match(self.text.get(f"@{e.x},{e.y} linestart", f"@{e.x},{e.y} lineend"))
        if m:
            self.play(int(m[1]) * 3600 + int(m[2]) * 60 + int(m[3]))
        return "break"

    def play(self, sec):
        import winsound
        if self.pcm is None:
            self.info.config(text="錄音還在讀取，或找不到錄音檔，請稍候再點一次。")
            return
        self.stop()
        self.n += 1
        f = self.tmp / f"{self.n}.wav"
        part = self.pcm[int(sec * 16000): int((sec + 600) * 16000)]  # 一次最多播 10 分鐘
        with wave.open(str(f), "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(16000)
            w.writeframes(part.tobytes())
        winsound.PlaySound(str(f), winsound.SND_FILENAME | winsound.SND_ASYNC | winsound.SND_NODEFAULT)
        self.playing = (sec, time.time(), len(part) / 16000)
        self.b_stop.enable(True)
        self.follow(self.n)

    def follow(self, n):
        if not self.winfo_exists() or not self.playing or n != self.n:
            return
        sec, t0, length = self.playing
        now = sec + time.time() - t0
        if now > sec + length:
            self.stop()
            return
        self.info.config(text=f"播放中 {engine.hms(now)}", fg=self.C["green"])
        line = None
        for i, x in enumerate(self.text.get("1.0", "end").splitlines(), 1):
            m = LINE.match(x)
            if m:
                if int(m[1]) * 3600 + int(m[2]) * 60 + int(m[3]) > now:
                    break
                line = i
        self.text.tag_remove("now", "1.0", "end")
        if line:
            self.text.tag_add("now", f"{line}.0", f"{line}.end")
        self.after(400, lambda: self.follow(n))

    def stop(self):
        import winsound
        winsound.PlaySound(None, 0)
        self.playing = None
        self.b_stop.enable(False)
        self.text.tag_remove("now", "1.0", "end")
        self.info.config(text="點藍色的時間，就從那裡開始播放；文字可以直接改。", fg=self.C["muted"])

    def replace(self):
        a, b = self.find.get(), self.to.get()
        if not a:
            return
        n, pos = 0, "1.0"
        while True:
            pos = self.text.search(a, pos, "end")
            if not pos:
                break
            tags = self.text.tag_names(pos)
            self.text.delete(pos, f"{pos}+{len(a)}c")
            self.text.insert(pos, b, tags)
            pos, n = f"{pos}+{len(b)}c", n + 1
        self.info.config(text=f"已取代 {n} 處，還沒儲存。", fg=self.C["text"])

    def save(self):
        units = parse_lines(self.text.get("1.0", "end"), self.units)
        if not units:
            messagebox.showwarning("沒有存檔", "裡面沒有任何帶時間的句子，為了保護原稿，這次沒有存檔。", parent=self)
            return False
        stamp = time.strftime("%Y%m%d_%H%M%S")
        try:
            keep = self.out / "原稿備份"
            keep.mkdir(exist_ok=True)
            docx = self.out / "逐字稿.docx"
            known = self.data.get("docx_time")
            word = docx.exists() and known and docx.stat().st_mtime > known + 2  # 使用者在 Word 裡改過
            if word:
                shutil.copy2(docx, keep / f"逐字稿_Word改過_{stamp}.docx")
            if not (keep / "逐字稿_原稿.txt").exists():
                shutil.copy2(self.out / "逐字稿.txt", keep / "逐字稿_原稿.txt")
            if docx.exists():
                with open(docx, "r+b"):  # 檔案正被 Word 開著時，這裡就會失敗，不會只存一半
                    pass
            engine.write_transcript(self.out, self.out.name.replace("轉稿結果_", ""), units, any(u.get("speaker") for u in units))
            engine.save_data(self.out, self.data["audio"], units, self.data.get("official"))
        except PermissionError:
            messagebox.showwarning("沒有存檔", "逐字稿.docx 正在 Word 裡開著。請先關掉 Word 裡的檔案，再按一次儲存。", parent=self)
            return False
        self.units, self.data = units, engine.load_data(self.out)
        self.text.edit_modified(False)
        self.info.config(text="✓ 已儲存（原稿備份在「原稿備份」資料夾）" + ("；你在 Word 改過的版本也另存了一份" if word else ""), fg=self.C["green"])
        self.app.load_lines(self.out)
        return True

    def close(self):
        if self.text.edit_modified():
            a = messagebox.askyesnocancel("還沒儲存", "逐字稿有修改，要先儲存嗎？", parent=self)
            if a is None or (a and not self.save()):
                return
        self.stop()
        shutil.rmtree(self.tmp, ignore_errors=True)  # 只刪剛才播放用的暫存片段
        super().close()
