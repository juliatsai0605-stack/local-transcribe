"""錄音轉稿工具 v3：圖形介面。2026-12-11 Claude Code 建立；2026-12-15 重做介面；
2026-12-17 3.0：即時出字、邊錄邊問 AI、AI 設定、公務模式、編輯逐字稿、連上 Claude Code／Codex。
- 大按鍵：錄音並轉稿、只錄音（之後再轉）、選錄音檔轉稿、開啟結果
- 每個按鍵和選項都有滑鼠停留說明，右上角「使用說明」有完整解說
- 開啟時先檢查語音模型讀不讀得到；Breeze 讀不到就自動改用 Whisper
語音辨識全程本機；AI 預設用本機 LM Studio，選雲端 AI 時才會送出文字。只用 Python 內建的 tkinter，不需另外安裝介面套件。
"""
import os
import queue
import sys
import threading
import time
import tkinter as tk
import wave
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

import ai
import engine
import live

HERE = Path(__file__).resolve().parent
SR = 16000
LIVE_SUM_SEC = int(os.environ.get("REC_TEST_SUM_SEC", "300"))  # 錄音中每 5 分鐘整理一次重點（環境變數只供測試）

# ---------------- 外觀 ----------------
F = "Microsoft JhengHei UI"
C = {
    "bg": "#F3F5F9", "card": "#FFFFFF", "line": "#E2E6EE", "text": "#1F2937", "muted": "#6B7280",
    "blue": "#2563EB", "blue_h": "#1D4ED8", "red": "#DC2626", "red_h": "#B91C1C",
    "orange": "#EA580C", "orange_h": "#C2410C", "gray": "#4B5563", "gray_h": "#374151",
    "green": "#16A34A", "off": "#CBD5E1", "warn_bg": "#FEF3C7", "warn_fg": "#92400E",
    "bad_bg": "#FEE2E2", "bad_fg": "#991B1B", "seg": "#EEF2FF",
}


class Tip:
    """滑鼠停在元件上 0.4 秒後顯示說明。"""

    def __init__(self, widget, text):
        self.w, self.text, self.win, self.job = widget, text, None, None
        widget.bind("<Enter>", self._sched, add="+")
        widget.bind("<Leave>", self._hide, add="+")
        widget.bind("<ButtonPress>", self._hide, add="+")

    def _sched(self, _):
        self.job = self.w.after(400, self._show)

    def _show(self):
        if self.win:
            return
        x = self.w.winfo_rootx() + 10
        y = self.w.winfo_rooty() + self.w.winfo_height() + 6
        self.win = tk.Toplevel(self.w)
        self.win.wm_overrideredirect(True)
        self.win.wm_geometry(f"+{x}+{y}")
        tk.Label(self.win, text=self.text, justify="left", bg="#111827", fg="white", font=(F, 10),
                 padx=10, pady=6, wraplength=360).pack()

    def _hide(self, _=None):
        if self.job:
            self.w.after_cancel(self.job)
            self.job = None
        if self.win:
            self.win.destroy()
            self.win = None


class Btn(tk.Label):
    """扁平大按鍵：有顏色、滑鼠移上去變深、停用時變灰。用 Label 做，顏色在 Windows 上才不會被系統樣式蓋掉。"""

    def __init__(self, master, text, command, color="blue", size=13, padx=18, pady=10, tip=None):
        super().__init__(master, text=text, font=(F, size, "bold"), fg="white", bg=C[color],
                         padx=padx, pady=pady, cursor="hand2")
        self.color, self.command, self.enabled = color, command, True
        self.bind("<Enter>", lambda e: self.enabled and self.config(bg=C[self.color + "_h"]))
        self.bind("<Leave>", lambda e: self.enabled and self.config(bg=C[self.color]))
        self.bind("<Button-1>", lambda e: self.enabled and self.command())
        if tip:
            Tip(self, tip)

    def enable(self, on=True):
        self.enabled = on
        self.config(bg=C[self.color] if on else C["off"], cursor="hand2" if on else "arrow")

    def recolor(self, color, text=None):
        self.color = color
        self.config(bg=C[color] if self.enabled else C["off"])
        if text:
            self.config(text=text)


class Segmented(tk.Frame):
    """一排可以點選的選項（像分頁），一次只能選一個。"""

    def __init__(self, master, options, var, tips=None, command=None):
        super().__init__(master, bg=C["card"])
        self.var, self.command, self.items, self.enabled = var, command, {}, True
        for k, label in options.items():
            b = tk.Label(self, text=label, font=(F, 12), padx=16, pady=7, cursor="hand2",
                         bd=1, relief="solid", highlightthickness=0)
            b.pack(side="left", padx=(0, 6))
            b.bind("<Button-1>", lambda e, k=k: self._pick(k))
            if tips and k in tips:
                Tip(b, tips[k])
            self.items[k] = b
        self.paint()

    def _pick(self, k):
        if not self.enabled:
            return
        self.var.set(k)
        self.paint()
        if self.command:
            self.command()

    def enable(self, on=True):
        self.enabled = on
        self.paint()

    def paint(self):
        for k, b in self.items.items():
            sel = self.var.get() == k
            if not self.enabled:
                b.config(bg="#F1F5F9", fg="#94A3B8", cursor="arrow")
            elif sel:
                b.config(bg=C["blue"], fg="white", cursor="hand2")
            else:
                b.config(bg=C["card"], fg=C["text"], cursor="hand2")


class Check(tk.Label):
    """大一點、看得清楚的勾選項：☐ 未勾、☑ 已勾，停用時變灰。"""

    def __init__(self, master, text, var):
        super().__init__(master, font=(F, 12), bg=C["card"], cursor="hand2")
        self.text, self.var, self.state = text, var, "normal"
        self.bind("<Button-1>", lambda e: self.state == "normal" and (var.set(not var.get()), self.paint()))
        var.trace_add("write", lambda *a: self.paint())
        self.paint()

    def config(self, **kw):
        if "state" in kw:
            self.state = kw.pop("state")
            self.paint()
        if kw:
            super().config(**kw)

    def paint(self):
        on = self.var.get()
        super().config(text=("☑ " if on else "☐ ") + self.text,
                       fg=(C["blue"] if on else C["text"]) if self.state == "normal" else "#94A3B8",
                       cursor="hand2" if self.state == "normal" else "arrow")


def card(parent, title=None):
    f = tk.Frame(parent, bg=C["card"], highlightbackground=C["line"], highlightthickness=1)
    f.pack(fill="x", padx=16, pady=(0, 12))
    inner = tk.Frame(f, bg=C["card"])
    inner.pack(fill="both", expand=True, padx=16, pady=12)
    if title:
        tk.Label(inner, text=title, font=(F, 13, "bold"), bg=C["card"], fg=C["text"]).pack(anchor="w", pady=(0, 8))
    return inner


# ---------------- 錄音 ----------------
class Recorder:
    """錄麥克風（可加錄電腦播放的聲音），邊錄邊寫進 WAV；需要即時出字時，每 0.1 秒把聲音交出去。
    測試用：環境變數 REC_TEST_WAV 指向一個 16kHz WAV 時，改成以實際速度讀這個檔案代替麥克風。"""

    def __init__(self, path, with_system, on_block, on_error):
        self.path, self.with_system = path, with_system
        self.on_block, self.on_error = on_block, on_error
        self.stop_flag = threading.Event()
        self.loop_buf = queue.Queue()
        self.samples = 0
        self.level = 0.0
        self.device = ""

    def start(self):
        threading.Thread(target=self._run, daemon=True).start()
        if self.with_system and not os.environ.get("REC_TEST_WAV"):
            threading.Thread(target=self._loopback, daemon=True).start()

    def _loopback(self):
        import soundcard as sc
        try:
            spk = sc.default_speaker()
            dev = sc.get_microphone(spk.name, include_loopback=True)
            with dev.recorder(samplerate=SR, channels=1, blocksize=1600) as r:
                while not self.stop_flag.is_set():
                    self.loop_buf.put(r.record(numframes=1600)[:, 0])
        except Exception as e:
            self.on_error(f"無法錄電腦播放的聲音，只錄麥克風：{e}")

    def _source(self):
        """回傳一個每次給 0.1 秒音訊的函式。"""
        import numpy as np
        test = os.environ.get("REC_TEST_WAV")
        if test:
            self.device = f"測試音檔 {Path(test).name}"
            w = wave.open(test, "rb")
            t0 = time.time()

            def read():
                frames = w.readframes(1600)
                if len(frames) < 3200:
                    frames += b"\0" * (3200 - len(frames))
                n = self.samples / SR + 0.1
                time.sleep(max(0, t0 + n - time.time()))
                return np.frombuffer(frames, "<i2").astype(np.float32) / 32768
            return read, w
        import soundcard as sc
        mic = sc.default_microphone()
        self.device = mic.name
        rec = mic.recorder(samplerate=SR, channels=1, blocksize=1600)
        rec.__enter__()
        return (lambda: rec.record(numframes=1600)[:, 0].astype(np.float32)), rec

    def _run(self):
        import numpy as np
        ctx = None
        try:
            read, ctx = self._source()
            with wave.open(str(self.path), "wb") as w:
                w.setnchannels(1)
                w.setsampwidth(2)
                w.setframerate(SR)
                while not self.stop_flag.is_set():
                    block = read()
                    sys_parts = []
                    while not self.loop_buf.empty():
                        sys_parts.append(self.loop_buf.get_nowait())
                    if sys_parts:
                        s = np.concatenate(sys_parts)[: len(block)]
                        block[: len(s)] += s
                    block = np.clip(block, -1, 1)
                    w.writeframes((block * 32767).astype("<i2").tobytes())
                    self.samples += len(block)
                    self.level = float(np.abs(block).max())
                    if self.on_block:
                        self.on_block(block.copy())
        except Exception as e:
            self.on_error(f"錄音失敗：{e}")
            self.stop_flag.set()
        finally:
            try:
                if hasattr(ctx, "__exit__"):
                    ctx.__exit__(None, None, None)
                elif ctx is not None:
                    ctx.close()
            except Exception:
                pass

    def stop(self):
        self.stop_flag.set()


# ---------------- 主視窗 ----------------
SCEN_TIPS = {
    "class": "上課、講座、演講：一個人講為主。轉兩次稿互相比對，列出要回聽的地方。",
    "meeting": "一般會議、訪談：可以勾「區分發言人」，標出發言人A、B、C。",
    "intl": "好幾種語言輪流講（例如中文和英文、日文、越南文）。每段自動判斷語言，可以勾翻譯。",
}
LANG_TIPS = {
    "zh": "大部分講中文。",
    "mixed": "中文裡常夾英文單字或縮寫（例如 AI、KPI）。",
    "en": "大部分講英文。",
}


class App:
    def __init__(self, root, files):
        self.root = root
        self.msgs = queue.Queue()
        self.files = list(files)
        self.recorder = None
        self.rec_mode = None
        self.busy = False
        self.live = None
        self.part = ("", "")      # 正在講、還沒定稿的文字（穩定的部分, 可能還會變的部分）
        self.lines = []           # 目前這份逐字稿，給「問 AI」用
        self.lines_official = False
        self.asked = False
        self.last_out = None
        self.quiet_since = None
        root.title(f"錄音轉稿工具 {engine.VERSION}")
        self.k = k = root.winfo_fpixels("1i") / 96  # 螢幕縮放（150% 時為 1.5）
        root.geometry(f"{int(1000 * k)}x{min(int(920 * k), root.winfo_screenheight() - int(90 * k))}")
        root.minsize(int(900 * k), int(720 * k))
        root.configure(bg=C["bg"])
        try:
            self.icon = tk.PhotoImage(file=str(HERE / "icon_64.png"))
            root.iconphoto(True, self.icon)
        except Exception:
            self.icon = None
        self._styles()
        self._header()
        self._banner()
        self._settings()
        self._actions()
        self._progress()
        self.apply_view()
        self.refresh()
        self.paint_ai()
        self.show_pending()
        self.log("錄音轉稿工具：語音辨識全程在這台電腦處理，聲音不會上傳。AI：" + ai.label())
        root.after(200, self.pump)
        root.after(300, self.check_models)

    # ---- 版面 ----
    def _styles(self):
        st = ttk.Style()
        try:
            st.theme_use("clam")
        except Exception:
            pass
        st.configure("Big.Horizontal.TProgressbar", troughcolor="#E5E7EB", background=C["blue"],
                     bordercolor="#E5E7EB", lightcolor=C["blue"], darkcolor=C["blue"], thickness=14)

    def _header(self):
        h = tk.Frame(self.root, bg=C["card"], highlightbackground=C["line"], highlightthickness=1)
        h.pack(fill="x", pady=(0, 12))
        inner = tk.Frame(h, bg=C["card"])
        inner.pack(fill="x", padx=16, pady=10)
        if self.icon:
            tk.Label(inner, image=self.icon, bg=C["card"]).pack(side="left", padx=(0, 12))
        t = tk.Frame(inner, bg=C["card"])
        t.pack(side="left")
        tk.Label(t, text="錄音轉稿工具", font=(F, 20, "bold"), bg=C["card"], fg=C["text"]).pack(anchor="w")
        tk.Label(t, text="錄音 → 逐字稿 → 重點　｜　聲音不會離開這台電腦", font=(F, 11), bg=C["card"],
                 fg=C["muted"]).pack(anchor="w")
        b = Btn(inner, "？ 使用說明", self.open_help, color="gray", size=12, padx=14, pady=8,
                tip="每個按鍵、選項的用途，以及上課怎麼用。")
        b.pack(side="right")
        self.view = tk.StringVar(value=ai.PREFS["view"])
        sg = Segmented(inner, {"simple": "簡易", "advanced": "進階"}, self.view,
                       {"simple": "只留最常用的按鍵。", "advanced": "顯示語言、勾選項、AI 設定、連上你的 AI。"}, self.apply_view)
        sg.pack(side="right", padx=12)
        self.official = tk.BooleanVar(value=ai.PREFS["official"])
        self.cb_off = Check(inner, "公務模式", self.official)
        self.cb_off.pack(side="right", padx=4)
        self.official.trace_add("write", lambda *a: self.set_official())
        Tip(self.cb_off, "公務、個資、偵查內容請勾選：只用這台電腦上的 AI，雲端 AI 全部鎖住；這時做的逐字稿，以後也不會提供給雲端 AI。")

    def set_official(self):
        ai.PREFS["official"] = self.official.get()
        ai.save_prefs()
        self.paint_ai()

    def paint_ai(self):
        """按鍵列旁邊隨時顯示現在用哪個 AI、會不會上傳。"""
        b = ai.backend()
        if ai.PREFS["official"]:
            t, c = "🔒 公務模式：只用這台電腦的 AI，不上傳", "green"
        elif b == "lmstudio":
            t, c = "AI：本機 LM Studio，不上傳", "muted"
        else:
            t, c = f"⚠ AI：{ai.BACKENDS[b]}，文字會上傳到 {ai.VENDOR[b]}；公務、個資、偵查內容不得使用", "red"
        self.ai_note.config(text=t + ("　｜　速度優先" if ai.PREFS["speed"] == "fast" else "　｜　品質優先"), fg=C[c])

    def apply_view(self):
        """簡易模式只留情境和大按鍵；其他選項用每種情境的建議值。"""
        adv = self.view.get() == "advanced"
        ai.PREFS["view"] = self.view.get()
        ai.save_prefs()
        for w in (self.row_lang, self.row_opts, self.row_terms, self.adv_btns):
            w.pack_forget()
        if adv:
            self.row_lang.pack(fill="x", pady=(0, 8))
            self.row_opts.pack(fill="x", pady=(2, 6))
            self.row_terms.pack(fill="x", pady=(6, 0))
            self.adv_btns.pack(side="left")

    def _banner(self):
        self.banner = tk.Label(self.root, text="", font=(F, 11), anchor="w", justify="left", padx=14, pady=8)
        self.banner.bind("<Configure>", lambda e: self.banner.config(wraplength=e.width - 30))

    def _settings(self):
        c = card(self.root, "① 選擇用途")
        row = tk.Frame(c, bg=C["card"])
        row.pack(fill="x", pady=(0, 8))
        tk.Label(row, text="情境", font=(F, 11), bg=C["card"], fg=C["muted"], width=6, anchor="w").pack(side="left")
        self.scenario = tk.StringVar(value="class")
        self.seg_scen = Segmented(row, engine.SCENARIOS, self.scenario, SCEN_TIPS, self.refresh)
        self.seg_scen.pack(side="left")
        row = self.row_lang = tk.Frame(c, bg=C["card"])
        tk.Label(row, text="語言", font=(F, 11), bg=C["card"], fg=C["muted"], width=6, anchor="w").pack(side="left")
        self.lang = tk.StringVar(value="zh")
        self.seg_lang = Segmented(row, engine.LANGS, self.lang, LANG_TIPS, self.refresh)
        self.seg_lang.pack(side="left")
        self.lang_note = tk.Label(row, text="", font=(F, 10), bg=C["card"], fg=C["muted"])
        self.lang_note.pack(side="left", padx=8)

        opts = self.row_opts = tk.Frame(c, bg=C["card"])
        self.diar = tk.BooleanVar(value=False)
        self.trans = tk.BooleanVar(value=False)
        self.summ = tk.BooleanVar(value=True)
        self.sysaudio = tk.BooleanVar(value=False)
        self.punct = tk.BooleanVar(value=False)
        self.cb = {}
        items = [
            ("diar", self.diar, "區分發言人", "會議、跨國會議才能用。把不同的人標成發言人A、B、C，之後自己改成真名。"),
            ("punct", self.punct, "中文補標點", "轉完後用本機 LM Studio 加上，。？等標點，只加標點、不改字。需要先開 LM Studio。"),
            ("trans", self.trans, "外語翻成中文", "外語句子下面附上繁體中文翻譯；錄音中也會即時翻（再晚幾秒）。語言選「中文為主」時不能用。"),
            ("summ", self.summ, "重點摘要", "錄音中每 5 分鐘整理一次重點；轉完稿自動產生「重點摘要.docx」。是 AI 草稿，請回聽確認。用哪個 AI 在「AI 設定」選。"),
            ("sys", self.sysaudio, "一併錄電腦的聲音", "線上會議（Teams、Meet）用：把對方從喇叭傳出的聲音也錄進去。建議戴耳機。"),
        ]
        for i, (k, var, label, tip) in enumerate(items):
            cb = Check(opts, label, var)
            cb.grid(row=0, column=i, sticky="w", padx=(0, 18))
            Tip(cb, tip)
            self.cb[k] = cb

        row = self.row_terms = tk.Frame(c, bg=C["card"])
        tk.Label(row, text="講者與關鍵字（選填）", font=(F, 11), bg=C["card"], fg=C["muted"]).pack(side="left")
        self.terms = tk.StringVar(value="")
        e = tk.Entry(row, textvariable=self.terms, font=(F, 11), relief="solid", bd=1)
        e.pack(side="left", fill="x", expand=True, padx=(10, 0), ipady=4)
        Tip(e, "填講者姓名和這次的主題詞，用逗號分隔，例如：廖所長，郭教授，推薦系統。轉稿時會優先用這些詞，名字比較不會轉錯。")

    def _actions(self):
        c = card(self.root, "② 開始")
        row = tk.Frame(c, bg=C["card"])
        row.pack(fill="x")
        self.btn_live = Btn(row, "●  錄音並轉稿", lambda: self.toggle_record("live"), color="red",
                            tip="開始錄音，講完約一兩秒就出字，可以邊錄邊問 AI，每 5 分鐘整理重點；按停止後自動做正式逐字稿和重點摘要。")
        self.btn_only = Btn(row, "●  只錄音（之後再轉）", lambda: self.toggle_record("only"), color="orange",
                            tip="上課時用：只錄音、不轉稿，電腦比較不會卡、比較省電。回家後按「選錄音檔轉稿」。錄音依日期時間自動存檔。")
        self.btn_file = Btn(row, "📂  選錄音檔轉稿", self.pick_and_run, color="blue",
                            tip="選一個或多個錄音檔（m4a、mp3、wav、mp4 等），選好就開始轉稿。")
        self.btn_open = Btn(row, "📁  開啟結果", self.open_out, color="gray",
                            tip="打開這次的結果資料夾：先看「請回聽清單」，再改「逐字稿.docx」。")
        for b in (self.btn_live, self.btn_only, self.btn_file, self.btn_open):
            b.pack(side="left", padx=(0, 10))
        self.btn_open.enable(False)
        row = tk.Frame(c, bg=C["card"])
        row.pack(fill="x", pady=(10, 0))
        small = dict(color="gray", size=11, padx=12, pady=5)
        self.btn_edit = Btn(row, "✎  編輯逐字稿", self.open_editor, tip="直接改字；點時間就播放那一段錄音。還沒轉稿時，可以選以前的結果資料夾。", **small)
        self.btn_edit.pack(side="left", padx=(0, 8))
        self.adv_btns = tk.Frame(row, bg=C["card"])
        Btn(self.adv_btns, "⚙  AI 設定", self.open_settings, tip="速度優先或品質優先；選用哪個 AI，並測試能不能用。", **small).pack(side="left", padx=(0, 8))
        Btn(self.adv_btns, "🔗  連上你的 AI", self.open_connect, tip="讓 Claude Code 或 Codex 直接讀你的逐字稿。預設不連。", **small).pack(side="left", padx=(0, 8))
        self.ai_note = tk.Label(row, font=(F, 10), bg=C["card"], anchor="e")
        self.ai_note.pack(side="right")

        rec = tk.Frame(c, bg=C["card"])
        rec.pack(fill="x", pady=(12, 0))
        self.rec_time = tk.Label(rec, text="00:00:00", font=("Consolas", 22, "bold"), bg=C["card"], fg=C["muted"])
        self.rec_time.pack(side="left")
        tk.Label(rec, text="音量", font=(F, 10), bg=C["card"], fg=C["muted"]).pack(side="left", padx=(18, 6))
        self.mw = int(260 * self.k)
        self.meter = tk.Canvas(rec, width=self.mw, height=int(14 * self.k), bg="#E5E7EB", highlightthickness=0)
        self.meter.pack(side="left")
        self.meter_bar = self.meter.create_rectangle(0, 0, 0, 100, fill=C["green"], width=0)
        self.rec_info = tk.Label(rec, text="尚未錄音", font=(F, 10), bg=C["card"], fg=C["muted"])
        self.rec_info.pack(side="left", padx=12)

        self.pending = tk.Frame(c, bg=C["seg"])
        self.pending_lbl = tk.Label(self.pending, text="", font=(F, 11), bg=C["seg"], fg=C["text"], padx=10, pady=8)
        self.pending_lbl.pack(side="left")
        self.btn_go = Btn(self.pending, "▶  開始轉稿", self.run_pending, color="blue", size=11, padx=12, pady=5)
        self.btn_go.pack(side="left", padx=6)
        self.btn_clear = Btn(self.pending, "取消", self.clear_pending, color="gray", size=11, padx=10, pady=5)
        self.btn_clear.pack(side="left")

    def _progress(self):
        f = tk.Frame(self.root, bg=C["card"], highlightbackground=C["line"], highlightthickness=1)
        f.pack(fill="both", expand=True, padx=16, pady=(0, 14))
        c = tk.Frame(f, bg=C["card"])
        c.pack(fill="both", expand=True, padx=16, pady=12)
        top = tk.Frame(c, bg=C["card"])
        top.pack(fill="x")
        tk.Label(top, text="③ 進度與內容", font=(F, 13, "bold"), bg=C["card"], fg=C["text"]).pack(side="left")
        self.btn_log = tk.Label(top, text="顯示詳細紀錄 ▾", font=(F, 10, "underline"), bg=C["card"], fg=C["blue"],
                                cursor="hand2")
        self.btn_log.pack(side="right")
        self.btn_log.bind("<Button-1>", lambda e: self.toggle_log())
        self.status = tk.Label(c, text="準備好了。選好用途後，按「錄音並轉稿」或「選錄音檔轉稿」。", font=(F, 12),
                               bg=C["card"], fg=C["text"], anchor="w", justify="left")
        self.status.pack(fill="x", pady=(8, 6))
        self.status.bind("<Configure>", lambda e: self.status.config(wraplength=e.width - 10))
        self.bar = ttk.Progressbar(c, style="Big.Horizontal.TProgressbar", mode="determinate", maximum=100)
        self.bar.pack(fill="x", pady=(0, 10))
        self.body = tk.Frame(c, bg=C["card"])
        self.body.pack(fill="both", expand=True)
        self.body.rowconfigure(0, weight=1)
        self.body.columnconfigure(0, weight=3, uniform="b")
        self.preview = tk.Text(self.body, wrap="char", font=(F, 12), height=10, width=10, relief="flat", bg="#F8FAFC",
                               fg=C["text"], padx=10, pady=8)
        self.preview.grid(row=0, column=0, sticky="nsew")
        self.preview.tag_config("zh", foreground=C["blue"], lmargin1=int(24 * self.k), lmargin2=int(24 * self.k))
        # 右邊的重點欄：有重點時才出現
        self.side = tk.Frame(self.body, bg="#FFFBEB", highlightbackground="#FDE68A", highlightthickness=1)
        self.side_title = tk.Label(self.side, text="", font=(F, 11, "bold"), bg="#FFFBEB", fg=C["warn_fg"], anchor="w",
                                   padx=10, pady=6)
        self.side_title.pack(fill="x")
        self.points = tk.Text(self.side, wrap="char", font=(F, 11), width=10, height=8, relief="flat", bg="#FFFBEB",
                              fg=C["text"], padx=10, pady=4, spacing3=4)
        self.points.pack(fill="both", expand=True)
        self.points.config(state="disabled")
        self.preview.insert("end", "錄音時，講完的話會馬上出現在這裡；轉好的逐字稿也顯示在這裡。\n")
        self.preview.config(state="disabled")
        self.preview.tag_config("part", foreground="#94A3B8")
        askf = self.ask_row = tk.Frame(c, bg=C["card"])
        askf.pack(fill="x", pady=(8, 0), side="bottom", before=self.body)
        tk.Label(askf, text="問 AI", font=(F, 12, "bold"), bg=C["card"], fg=C["text"]).pack(side="left")
        self.q = tk.StringVar()
        e = tk.Entry(askf, textvariable=self.q, font=(F, 12), relief="solid", bd=1, width=20)
        e.pack(side="left", fill="x", expand=True, padx=8, ipady=4)
        e.bind("<Return>", lambda ev: self.ask(self.q.get()))
        Tip(e, "針對這份逐字稿問問題，錄音中也可以問，例如：剛剛說的期限是哪一天？")
        chip = dict(color="gray", size=10, padx=10, pady=5)
        self.ask_btns = [Btn(askf, "問", lambda: self.ask(self.q.get()), color="blue", size=11, padx=14, pady=5),
                         Btn(askf, "剛剛講了什麼", lambda: self.ask("剛剛講了什麼？請用兩三句話說明。", 180), **chip),
                         Btn(askf, "整理重點", lambda: self.ask("請把到目前為止的內容整理成三到六個重點。"), **chip),
                         Btn(askf, "有哪些待辦", lambda: self.ask("有哪些決議、待辦事項、負責人和期限？"), **chip)]
        for b in self.ask_btns:
            b.pack(side="left", padx=(0, 6))
        self.logbox = tk.Text(c, wrap="word", font=("Consolas", 10), height=8, relief="flat", bg="#111827",
                              fg="#D1D5DB", padx=10, pady=8)
        self.log_open = False

    # ---- 訊息 ----
    def log(self, s):
        self.msgs.put(("log", s))

    def show(self, s, clear=False):
        self.msgs.put(("show", (s, clear)))

    def show_line(self, key, s):
        """顯示一行草稿，並記住位置，之後翻譯好了可以插在它下面。"""
        self.msgs.put(("line", (key, s)))

    def show_part(self, stable, rest):
        self.msgs.put(("part", (stable, rest)))

    def clear_part(self):
        if "P" in self.preview.mark_names():
            self.preview.delete("P", "end-1c")
            self.preview.mark_unset("P")

    def draw_part(self):
        if any(self.part):
            self.preview.mark_set("P", "end-1c")
            self.preview.mark_gravity("P", "left")
            self.preview.insert("end", self.part[0])
            self.preview.insert("end", self.part[1] + " …", "part")

    def show_under(self, key, s):
        self.msgs.put(("under", (key, s)))

    def show_points(self, title, s, clear=False):
        self.msgs.put(("points", (title, s, clear)))

    def hide_points(self):
        self.side.grid_forget()
        self.body.columnconfigure(1, weight=0, uniform="")

    def set_status(self, s, color=None, pct=None):
        self.msgs.put(("status", (s, color, pct)))

    def ui(self, fn):
        """背景執行緒要動介面時，一律交給主執行緒做（tkinter 不能跨執行緒操作）。"""
        self.msgs.put(("call", fn))

    def engine_say(self, s):
        """引擎的訊息：全部進詳細紀錄；步驟與警告另外顯示在進度列。"""
        self.log(s)
        steps = {"1/3": 15, "2/3": 45, "3/3": 80}
        for k, v in steps.items():
            if s.startswith(k):
                self.set_status("轉稿中：" + s[4:].rstrip("…"), pct=v)
        if s.startswith("⚠"):
            self.show("⚠ Breeze 模型讀不到，這次改用 Whisper 轉稿（不做兩稿比對）。" if "Breeze" in s else s)
        elif s.startswith(("翻譯", "補標點", "整理重點摘要", "LM Studio 沒有在執行")):
            self.set_status(s.rstrip("…"))

    def pump(self):
        while not self.msgs.empty():
            kind, s = self.msgs.get()
            if kind == "log":
                self.logbox.insert("end", s + "\n")
                self.logbox.see("end")
            elif kind == "show":
                text, clear = s
                self.preview.config(state="normal")
                self.clear_part()
                if clear:
                    self.preview.delete("1.0", "end")
                    self.part = ("", "")
                self.preview.insert("end", text + "\n")
                self.preview.see("end")
                self.preview.config(state="disabled")
            elif kind == "line":
                key, text = s
                follow = self.preview.yview()[1] > 0.97  # 使用者往上捲在看前面時，不要把畫面拉走
                self.preview.config(state="normal")
                self.clear_part()
                self.part = ("", "")
                self.preview.insert("end", text + "\n")
                self.preview.mark_set(key, "end-1c")
                self.preview.mark_gravity(key, "left")
                if follow:
                    self.preview.see("end")
                self.preview.config(state="disabled")
            elif kind == "part":
                follow = self.preview.yview()[1] > 0.97
                self.preview.config(state="normal")
                self.clear_part()
                self.part = s
                self.draw_part()
                if follow:
                    self.preview.see("end")
                self.preview.config(state="disabled")
            elif kind == "under":
                key, text = s
                if key in self.preview.mark_names():
                    follow = self.preview.yview()[1] > 0.98
                    self.preview.config(state="normal")
                    self.clear_part()
                    self.preview.insert(key, "→ " + text + "\n", "zh")
                    self.draw_part()
                    self.preview.config(state="disabled")
                    if follow:
                        self.preview.see("end")
            elif kind == "points":
                title, text, clear = s
                self.body.columnconfigure(1, weight=2, uniform="b")
                self.side.grid(row=0, column=1, sticky="nsew", padx=(10, 0))
                self.side_title.config(text=title)
                self.points.config(state="normal")
                if clear:
                    self.points.delete("1.0", "end")
                self.points.insert("end", text + "\n")
                self.points.see("1.0" if clear else "end")
                self.points.config(state="disabled")
            elif kind == "status":
                text, color, pct = s
                self.status.config(text=text, fg=C.get(color, C["text"]))
                if pct is not None:
                    self.bar.config(value=pct)
            else:
                s()
        r = self.recorder
        if r and not r.stop_flag.is_set():
            sec = r.samples / SR
            self.rec_time.config(text=engine.hms(sec), fg=C["red"])
            lv = min(1.0, r.level * 3)
            self.meter.coords(self.meter_bar, 0, 0, int(self.mw * lv), 100)
            self.meter.itemconfig(self.meter_bar, fill=C["green"] if lv < 0.9 else C["orange"])
            if r.level < 0.003 and sec > 1:
                self.quiet_since = self.quiet_since or time.time()
                if time.time() - self.quiet_since > 6:
                    self.rec_info.config(text="⚠ 幾乎沒有收到聲音，請確認麥克風有開、離講者不要太遠", fg=C["red"])
            else:
                self.quiet_since = None
                self.rec_info.config(text=f"收音中：{r.device}", fg=C["muted"])
        self.root.after(100, self.pump)

    def toggle_log(self):
        if self.log_open:
            self.logbox.pack_forget()
            self.btn_log.config(text="顯示詳細紀錄 ▾")
        else:
            self.logbox.pack(fill="both", expand=False, pady=(8, 0))
            self.btn_log.config(text="收起詳細紀錄 ▴")
        self.log_open = not self.log_open

    def check_models(self):
        level, text = engine.model_status()
        self.log("模型檢查：" + text)
        if level == "ok":
            self.banner.pack_forget()
            return
        bg, fg = (C["warn_bg"], C["warn_fg"]) if level == "warn" else (C["bad_bg"], C["bad_fg"])
        short = text.split("原因：")[0].strip().replace(" ", "")  # 中文長句裡有空格時，Label 只會在空格處換行
        if "E 槽" in text:
            short += "原因：存放模型的E槽硬碟讀取錯誤。"
        self.banner.config(text="⚠ " + short + "說明見「使用說明」第六節。", bg=bg, fg=fg)
        self.banner.pack(fill="x", padx=16, pady=(0, 12), after=self.root.winfo_children()[0])

    def refresh(self):
        sc = self.scenario.get()
        intl = sc == "intl"
        self.seg_lang.enable(not intl)
        self.lang_note.config(text="（跨國會議會自動判斷語言）" if intl else "")
        can = intl or self.lang.get() != "zh"  # 中文為主不會有外語句子要翻
        if can != (self.cb["trans"].state == "normal"):
            self.trans.set(can)  # 能用時預設打開，不能用時關掉
        self.cb["trans"].config(state="normal" if can else "disabled")
        self.cb["diar"].config(state="disabled" if sc == "class" else "normal")
        if sc == "class":
            self.diar.set(False)

    def options(self):
        sc = self.scenario.get()
        o = dict(scenario=sc, lang=self.lang.get(), diarize_on=self.diar.get(), translate_on=self.trans.get(),
                 punct_on=self.punct.get(), extra_terms=self.terms.get(), summary_on=self.summ.get())
        if self.view.get() == "simple":  # 看不到選項時，用這個情境的建議值，不沿用進階模式勾過的
            o.update(lang="zh", diarize_on=sc == "meeting", translate_on=sc == "intl", punct_on=False, extra_terms="",
                     summary_on=True)
        o.update(fast=ai.PREFS["speed"] == "fast", official=ai.PREFS["official"])
        return o

    def set_busy(self, busy):
        self.busy = busy
        recording = self.recorder is not None
        self.cb_off.config(state="disabled" if busy or recording else "normal")  # 做到一半不能切換公務模式
        self.btn_file.enable(not busy and not recording)
        self.btn_go.enable(not busy and not recording)
        self.btn_live.enable(not busy if not recording else self.rec_mode == "live")
        self.btn_only.enable(not busy if not recording else self.rec_mode == "only")

    # ---- 檔案 ----
    def show_pending(self):
        if self.files:
            names = "、".join(Path(f).name for f in self.files)
            self.pending_lbl.config(text=f"待轉稿：{names}")
            self.pending.pack(fill="x", pady=(12, 0))
        else:
            self.pending.pack_forget()

    def clear_pending(self):
        self.files = []
        self.show_pending()

    def pick_and_run(self):
        if self.busy:
            return
        fs = filedialog.askopenfilenames(title="選擇錄音檔", initialdir=self.rec_dir(), filetypes=[
            ("錄音檔", "*.m4a *.mp3 *.wav *.aac *.flac *.ogg *.opus *.wma *.3gp *.amr *.mp4 *.mov *.webm"), ("所有檔案", "*.*")])
        if fs:
            self.files = []
            self.show_pending()
            self.start_job(list(fs))

    def run_pending(self):
        if self.files and not self.busy:
            files, self.files = self.files, []
            self.show_pending()
            self.start_job(files)

    def start_job(self, files):
        opts = self.options()
        self.set_busy(True)
        self.bar.config(value=3)
        self.show("", clear=True)
        self.hide_points()

        def work():
            ok = 0
            for n, f in enumerate(files, 1):
                tag = f"（{n}/{len(files)}）" if len(files) > 1 else ""
                try:
                    self.set_status(f"轉稿中{tag}：{Path(f).name}（讀取錄音、載入模型，第一次較慢）", pct=5)
                    out = engine.process(f, say=self.engine_say, on_summary=lambda t, f=f: self.show_points(
                        "重點摘要（AI 草稿，請回聽確認）", (f"＝＝ {Path(f).name} ＝＝\n" if len(files) > 1 else "") + t,
                        clear=len(files) == 1), **opts)
                    self.last_out = out
                    self.load_lines(out)
                    ok += 1
                    self.show(f"＝＝ {Path(f).name} 轉好了 ＝＝")
                    txt = (out / "逐字稿.txt").read_text(encoding="utf-8").splitlines()
                    self.show("\n".join(txt[:300]) + ("\n…（後面還有，請開啟結果資料夾看完整逐字稿）" if len(txt) > 300 else ""))
                except Exception as e:
                    self.log(f"✗ {Path(f).name} 失敗：{e}")
                    self.show(f"✗ {Path(f).name} 轉稿失敗：{e}")
            if ok == len(files):
                has = self.last_out and (self.last_out / "重點摘要.docx").exists() and opts["summary_on"]
                self.set_status("✓ 完成。按「開啟結果」：" + ("先看「重點摘要.docx」，再看「請回聽清單」，最後改「逐字稿.docx」。" if has
                                else "先看「請回聽清單」，再改「逐字稿.docx」。"), "green", 100)
            elif ok:
                self.set_status(f"部分完成：{ok}/{len(files)} 個檔案轉好，失敗的原因見下方。", "orange", 100)
            else:
                self.set_status("轉稿失敗，原因見下方；錄音檔沒有遺失。", "red", 0)
            self.ui(lambda: (self.set_busy(False), self.btn_open.enable(bool(self.last_out))))

        threading.Thread(target=work, daemon=True).start()

    # ---- 問 AI、編輯、設定 ----
    def load_lines(self, out):
        d = engine.load_data(out)
        self.lines = [(u["start"], engine.tag(u, bool(u.get("speaker"))) + u["text"] + (f"（譯：{u['zh']}）" if u.get("zh") else ""))
                      for u in d["units"]]
        self.lines_official = bool(d.get("official"))

    def ask(self, question, last_sec=None):
        question = question.strip()
        if not question:
            return
        lines = list(self.lines)
        if any(self.part):
            lines.append((lines[-1][0] if lines else 0, "".join(self.part)))
        if not lines:
            self.status.config(text="還沒有逐字稿可以問。請先錄音，或選錄音檔轉稿。", fg=C["orange"])
            return
        if last_sec:
            lines = [x for x in lines if x[0] >= lines[-1][0] - last_sec]
        official = self.lines_official or ai.PREFS["official"]
        self.q.set("")
        for b in self.ask_btns:
            b.enable(False)
        self.show_points("問 AI（草稿，請回聽確認）", f"問：{question}\n（{ai.BACKENDS[ai.backend(official)]} 回答中…）", clear=not self.asked and not self.recorder)
        self.asked = True

        def work():
            t = time.time()
            try:
                a = engine.ask_about(question, [x for _, x in lines], official, lambda m: (self.log(m), self.show_points("問 AI（草稿，請回聽確認）", m)))
                self.log(f"問 AI：{time.time() - t:.1f} 秒")
            except Exception as e:
                self.log(f"問 AI 失敗：{e}")
                a = "沒有得到回答：" + ("LM Studio 沒有開，或模型還沒載入。" if "refused" in str(e).lower() or "10061" in str(e) else str(e))
            self.show_points("問 AI（草稿，請回聽確認）", f"答：{a}\n")
            self.ui(lambda: [b.enable(True) for b in self.ask_btns])
        threading.Thread(target=work, daemon=True).start()

    def open_editor(self):
        import windows
        out = self.last_out
        if not out:
            out = filedialog.askdirectory(title="選一個「轉稿結果_」開頭的資料夾", initialdir=self.rec_dir())
            if not out:
                return
            if not (Path(out) / "逐字稿.txt").exists():
                messagebox.showinfo("不是轉稿結果", "這個資料夾裡沒有逐字稿，請選「轉稿結果_」開頭的資料夾。")
                return
            self.load_lines(out)
        windows.Editor(self, out)

    def open_settings(self):
        import windows
        windows.Settings(self)

    def open_connect(self):
        import windows
        windows.Connect(self)

    def open_out(self):
        if self.last_out:
            os.startfile(self.last_out)

    def rec_dir(self):
        d = Path(os.path.expanduser(engine.CFG["recordings_dir"]))
        d.mkdir(parents=True, exist_ok=True)
        return str(d)

    # ---- 錄音 ----
    def toggle_record(self, mode):
        if self.recorder:
            if mode == self.rec_mode:
                self.stop_record()
        elif not self.busy:
            self.start_record(mode)

    def start_record(self, mode):
        path = Path(self.rec_dir()) / f"錄音_{'公務_' if ai.PREFS['official'] else ''}{time.strftime('%Y%m%d_%H%M%S')}.wav"
        self.rec_path, self.rec_mode = path, mode
        is_live = mode == "live"
        self.live = live.LiveStream(None, None, lambda t, a, b: self.show_part(a, b), None, self.log) if is_live else None
        self.lines, self.lines_official, self.asked = [], ai.PREFS["official"], False
        self.live_done = threading.Event()
        self.recorder = Recorder(path, self.sysaudio.get(),
                                 self.live.feed if is_live else None, self.log)
        btn = self.btn_live if is_live else self.btn_only
        btn.recolor("gray", "■  停止錄音" + ("並轉稿" if is_live else "並存檔"))
        self.set_busy(True)
        self.show("", clear=True)
        self.hide_points()
        if is_live:
            self.show("錄音中，講完約一兩秒就會出字（灰色的字還可能會變；即時稿可能有錯字，停止後會做正式逐字稿）。")
            if self.summ.get():
                self.show_points("即時重點（AI 草稿）", f"錄音中約每 {max(1, LIVE_SUM_SEC // 60)} 分鐘整理一次，先錄滿第一段才會出現。隨時可以在下面問 AI。", clear=True)
        else:
            self.show("只錄音中：不轉稿。上完課按「停止錄音並存檔」，回家再按「選錄音檔轉稿」。")
        self.set_status(f"● 錄音中，檔案：{path.name}", "red", 0)
        self.log(f"開始錄音：{path}")
        self.recorder.start()
        if is_live:
            threading.Thread(target=self.live_worker, args=(self.options(),), daemon=True).start()
        else:
            self.live_done.set()

    def live_worker(self, opts):
        """opts 在主執行緒先取好（tkinter 不能跨執行緒讀選項）。不管出什麼錯，最後都要放行停止流程。"""
        try:
            self.live_run(opts)
        except Exception as e:
            self.log(f"即時草稿中斷：{e}")
            self.show("（即時草稿中斷，錄音照常進行，停止後仍會做正式逐字稿。）")
        finally:
            self.live_done.set()

    def live_run(self, opts):
        """即時出字（顯示卡跑語音模型）。翻譯和重點交給另一個執行緒，AI 慢或沒開都不會拖住出字。"""
        intl, official, st = opts["scenario"] == "intl", opts["official"], self.live
        if opts["lang"] == "mixed" and not intl:
            name = "breeze"  # 2026-12-17 實測：中英夾雜時 turbo 會漏句、切得很碎，Breeze 中英文都留得住，只慢約 0.2 秒
        elif opts["fast"]:
            name = "turbo"
        else:
            name = "whisper" if intl or opts["lang"] == "en" else "breeze"
        lang = None if intl else ("en" if opts["lang"] == "en" else "zh")
        ai_q, ai_stop = queue.Queue(), threading.Event()
        if opts["translate_on"] or opts["summary_on"]:
            threading.Thread(target=self.live_ai, args=(ai_q, ai_stop, opts), daemon=True).start()
        models = engine.Models(self.log)
        try:
            m = models.get(name, prefer=("int8_float16", "float16"))
            self.log(f"即時出字模型：{models.name}（{models.device}）")
        except Exception as e:
            self.log(f"即時出字無法啟動：{e}")
            self.show("（即時出字無法啟動，錄音照常進行，停止後仍會做正式逐字稿。原因在詳細紀錄。）")
            st.ended.wait()
            return
        # Whisper 指定中文時，會把整句英文略掉或直接翻成中文；中英夾雜要用多語模式才留得住英文
        multi = opts["lang"] == "mixed" and models.name != "breeze" and not intl

        def asr(audio):
            segs, info = m.transcribe(audio, language=None if multi else lang, multilingual=multi, beam_size=1,
                                      condition_on_previous_text=False, without_timestamps=True)
            t = "".join(s.text for s in segs).strip()
            return engine.s2tw(t) if lang == "zh" or info.language == "zh" else t

        def final(audio):
            if opts["lang"] == "mixed" and not intl:  # 中英文分句，整句英文才能單獨翻譯
                segs, _ = m.transcribe(audio, language=None if multi else lang, multilingual=multi, beam_size=1,
                                       condition_on_previous_text=False)
                return [(x.start, engine.s2tw(x.text.strip())) for x in segs if x.text.strip()]
            if not intl:
                t = asr(audio)
                return [(0.0, t)] if t else []
            # 跨國會議先切段判斷語言再轉，免得中文被直接轉成別的語言
            return [(r["start"] + u["start"], engine.s2tw(u["text"]) if r["lang"] == "zh" else u["text"])
                    for r in engine.lang_runs(m, audio)
                    for u in engine.run_asr(m, audio[int(r["start"] * SR): int(r["end"] * SR)], r["lang"])]

        n, buf, since = [0], [], [0.0]

        def on_line(sec, t, end):
            n[0] += 1
            key, line = f"L{n[0]}", f"【{engine.hms(sec)}】{t}"
            self.show_line(key, line)
            self.lines.append((sec, line))
            buf.append(line)
            if opts["translate_on"] and engine.is_foreign_text(t):
                ai_q.put(("tr", key, t))
            if opts["summary_on"] and end - since[0] >= LIVE_SUM_SEC:
                ai_q.put(("sum", f"{engine.hms(since[0])}–{engine.hms(end)}", list(buf)))
                buf.clear()
                since[0] = end

        st.transcribe, st.finalize, st.on_line = asr, final, on_line
        try:
            st.run()
        finally:
            if st.cost:
                c = sorted(st.cost)
                self.log(f"即時出字：更新 {len(c)} 次，每次計算 {c[len(c) // 2]:.2f} 秒（最久 {c[-1]:.2f} 秒）")
            ai_stop.set()  # 停止錄音後，還沒做的即時翻譯和重點就不做了，正式轉稿會重做
            ai_q.put(None)
            m = asr = final = st.transcribe = st.finalize = None
            models.free()

    def live_ai(self, q, stop, opts):
        """錄音中的翻譯與重點。失敗只提示一次，不影響錄音和出字。"""
        official = opts["official"]
        what = "、".join(x for x, on in (("即時翻譯", opts["translate_on"]), ("即時重點", opts["summary_on"])) if on)
        if not engine.ai_ready(official):
            self.log(f"{engine.ai_off_reason(official)}：錄音中不做{what}。")
            self.show(f"⚠ AI 沒有開（LM Studio），這次錄音不做{what}；錄音和逐字稿不受影響。")
            if opts["summary_on"]:
                self.ui(self.hide_points)
            return
        warned, first = False, True
        while True:
            job = q.get()
            if job is None or stop.is_set():
                return
            began = time.time()
            try:
                if job[0] == "tr":
                    batch, rest = [job], []  # 同一段草稿的外語句子一起翻，比較快
                    while not q.empty():
                        x = q.get()
                        (batch if x and x[0] == "tr" else rest).append(x)
                    for x in rest:
                        q.put(x)
                    tr = engine.translate({k: t for _, k, t in batch}, self.log, official)
                    if not tr:
                        raise RuntimeError("沒有拿到譯文")
                    if stop.is_set():
                        return
                    for k, z in tr.items():
                        self.show_under(k, z)
                    self.log(f"即時翻譯 {len(tr)} 句：{time.time() - began:.1f} 秒")
                else:
                    t = engine.live_points(job[2], official, self.log)
                    if stop.is_set():
                        return
                    if t:
                        self.show_points("即時重點（AI 草稿，請回聽確認）", f"【{job[1]}】\n{t}\n", clear=first and not self.asked)
                        first = False
                    self.log(f"即時重點 {job[1]}：{time.time() - began:.1f} 秒")
            except Exception as e:
                self.log(f"（即時翻譯或重點這次沒做成：{e}）")
                if not warned:
                    warned = True
                    self.show("⚠ AI 沒有回應，部分即時翻譯或重點會缺少；錄音和逐字稿不受影響。")

    def stop_record(self):
        rec, mode = self.recorder, self.rec_mode
        btn = self.btn_live if mode == "live" else self.btn_only
        btn.enable(False)
        self.set_status("停止錄音，存檔中…" + ("（整理最後一句）" if mode == "live" else ""))

        def finish():
            rec.stop()
            time.sleep(0.6)
            if self.live:
                self.live.end()
            self.live_done.wait(timeout=180)
            self.recorder = None
            self.rec_mode = None

            def reset():
                self.btn_live.recolor("red", "●  錄音並轉稿")
                self.btn_only.recolor("orange", "●  只錄音（之後再轉）")
                self.rec_time.config(fg=C["muted"])
                self.meter.coords(self.meter_bar, 0, 0, 0, 100)
                self.rec_info.config(text=f"上一段錄音：{self.rec_path.name}（{engine.hms(rec.samples / SR)}）",
                                     fg=C["muted"])
                self.set_busy(False)
            self.ui(reset)
            if rec.samples < SR:
                self.set_status("錄音太短（不到 1 秒），沒有轉稿。", "orange")
                return
            self.log(f"錄音已存檔：{self.rec_path}（{engine.hms(rec.samples / SR)}）")
            if mode == "live":
                self.ui(lambda: self.start_job([str(self.rec_path)]))
            else:
                self.files = [str(self.rec_path)]
                self.ui(self.show_pending)
                self.set_status(f"✓ 錄音已存好：{self.rec_path}（{engine.hms(rec.samples / SR)}）。"
                                "要現在轉稿，按下方「開始轉稿」；也可以之後再用「選錄音檔轉稿」。", "green")

        threading.Thread(target=finish, daemon=True).start()

    # ---- 說明 ----
    def open_help(self):
        w = tk.Toplevel(self.root)
        w.title("使用說明：錄音轉稿工具")
        w.geometry(f"{int(760 * self.k)}x{int(760 * self.k)}")
        w.configure(bg=C["card"])
        if self.icon:
            w.iconphoto(False, self.icon)
        t = tk.Text(w, wrap="char", font=(F, 12), relief="flat", bg=C["card"], fg=C["text"], padx=22, pady=16,
                    spacing1=2, spacing3=4)
        sb = ttk.Scrollbar(w, command=t.yview)
        t.config(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        t.pack(fill="both", expand=True)
        t.tag_config("h", font=(F, 15, "bold"), foreground=C["blue"], spacing1=14, spacing3=6)
        t.tag_config("b", font=(F, 12, "bold"))
        for kind, text in HELP:
            if kind == "h":
                t.insert("end", text + "\n", "h")
            elif kind == "k":
                k, v = text
                t.insert("end", k, "b")
                t.insert("end", "　" + v + "\n")
            else:
                t.insert("end", text + "\n")
        t.config(state="disabled")


HELP = [
    ("h", "一、邊聽邊看字（上課、開會）"),
    ("p", "1. 選情境，按紅色「錄音並轉稿」。講完約一兩秒就會出字；灰色的字還可能會變。"),
    ("p", "2. 錄音中隨時可以在下面「問 AI」：按「剛剛講了什麼」「整理重點」「有哪些待辦」，或自己打問題。"),
    ("p", "3. 右邊約每 5 分鐘自動整理一次重點。按停止後，會自動做正式逐字稿和重點摘要。"),
    ("p", "這要在這台電腦旁邊使用。線上會議請切到「進階」，勾「一併錄電腦的聲音」。"),
    ("h", "二、用手機錄音，回家轉稿"),
    ("p", "1. 用手機內建的錄音程式錄音，靠近講者放。"),
    ("p", "2. 回家用傳輸線把錄音檔複製到這台電腦，例如「文件\\錄音轉稿」。請先複製到電腦再轉，結果會存在錄音檔旁邊。"),
    ("p", "3. 按藍色「選錄音檔轉稿」，選手機錄的檔案就會開始。也可以把檔案拖到桌面的工具圖示上。"),
    ("p", "4. 轉好後按「編輯逐字稿」改字，或按「開啟結果」看「重點摘要.docx」和「逐字稿.docx」。"),
    ("h", "三、簡易和進階"),
    ("k", ("簡易", "只留情境和常用按鍵，其他用建議值：會議會區分發言人，跨國會議會翻譯，都會做重點摘要。")),
    ("k", ("進階", "多出語言、勾選項、講者與關鍵字、AI 設定、連上你的 AI。")),
    ("h", "四、按鍵"),
    ("k", ("●  錄音並轉稿（紅）", "邊錄邊出字；再按一次停止，接著自動做正式逐字稿。")),
    ("k", ("●  只錄音（橘）", "只錄音、不轉稿，之後再轉。")),
    ("k", ("📂  選錄音檔轉稿（藍）", "選已經有的錄音檔或影片（m4a、mp3、wav、mp4 等），可以一次選很多個。")),
    ("k", ("📁  開啟結果", "打開最近一次的結果資料夾。")),
    ("k", ("✎  編輯逐字稿", "直接改字，點藍色的時間就播放那一段錄音。「全部取代」可以把「發言人A」一次換成真名。按「儲存」會同時更新 Word 檔和字幕；第一份原稿會備份在「原稿備份」資料夾。")),
    ("k", ("問 AI", "針對目前這份逐字稿回答，會附時間。逐字稿沒有提到的，它應該回答沒有提到。這是 AI 草稿，請回聽確認。")),
    ("h", "五、公務模式"),
    ("p", "內容有公務、個資、偵查資料時，開始前請先勾右上角「公務模式」。勾了以後只用這台電腦上的 AI，雲端 AI 全部鎖住。"),
    ("p", "公務模式下錄的音，檔名會有「公務」兩個字；這些逐字稿就算之後關掉公務模式，也一樣只用本機 AI，而且不會提供給 Claude Code 或 Codex。"),
    ("p", "請注意：這個工具擋得住自己送出資料，但擋不住你把檔案複製到別的地方。"),
    ("h", "六、AI 設定（進階）"),
    ("k", ("速度優先", "預設。只轉一次，28 分鐘的錄音約 1 到 2 分鐘。")),
    ("k", ("品質優先", "用兩個模型各轉一次互相比對，列出可能漏字、用字不同的地方，慢很多。重要的錄音用這個。")),
    ("k", ("本機 LM Studio", "預設，不上傳。要先打開 LM Studio 並載入模型；沒開時逐字稿照樣能做，只是沒有摘要、翻譯和問答。")),
    ("k", ("Claude Code／Codex／Gemini", "用你在這台電腦已經登入的帳號，會用到你的額度，逐字稿文字會送到那家公司的雲端。不會送出聲音檔，也不需要金鑰。按「測試」可以確認能不能用。Gemini 未經測試，要用請先自行安裝 Gemini CLI。雲端失敗時會自動改用本機。")),
    ("h", "七、連上你的 AI（進階）"),
    ("p", "讓 Claude Code 或 Codex 直接讀你的逐字稿：按「一鍵連上」，重新開啟 Claude Code 或 Codex，再貼上「開工指令」。只能讀、不能改，只看得到你指定的資料夾，隨時可以移除。"),
    ("p", "它讀到的內容會送到雲端，所以公務、個資、偵查內容不得使用。"),
    ("h", "八、情境、語言和勾選項"),
    ("k", ("上課／會議／跨國會議", "上課是一個人講為主；會議可以區分發言人；跨國會議每段自動判斷語言。")),
    ("k", ("中文為主／中英夾雜／英文為主", "選最接近的就好。中文裡常夾 AI、KPI 這類英文詞，選「中英夾雜」。")),
    ("k", ("區分發言人", "標成發言人A、B、C。很短的回應（好、可以）最容易標錯。")),
    ("k", ("中文補標點", "只加標點、不改字，一律用本機 LM Studio。")),
    ("k", ("外語翻成中文", "外語句子下面附中文翻譯。人名地名用〔〕標出，請對照原文。")),
    ("k", ("重點摘要", "三句話摘要、重點（附時間）、待確認的地方。逐字稿有錯字它會跟著錯，請回聽確認。")),
    ("k", ("一併錄電腦的聲音", "線上會議用，把喇叭播出的聲音也錄進去。建議戴耳機。")),
    ("k", ("講者與關鍵字", "填姓名和主題詞，名字比較不會轉錯。常用的詞請加進工具資料夾的「術語表.txt」。")),
    ("h", "九、結果資料夾裡有什麼"),
    ("k", ("重點摘要.docx", "AI 整理的草稿，請回聽確認再用。")),
    ("k", ("逐字稿.docx／逐字稿_乾淨版.docx", "有時間的版本；沒有時間、併成段落的版本。")),
    ("k", ("請回聽清單.md", "⚠ 可能漏句、★ 有數字或英文、？ 模型沒把握。品質優先才有兩稿比對。")),
    ("k", ("字幕.srt／處理紀錄.txt", "字幕檔；處理過程，以及這次有沒有把文字送到雲端。")),
    ("k", ("資料.json", "給「編輯逐字稿」用，請不要刪。")),
    ("h", "十、畫面上方出現黃色或紅色提示"),
    ("p", "表示有語音模型讀不到。黃色：還能用另一個模型轉稿。紅色：暫時不能轉稿，但錄音照常可以存檔。出問題時，按「顯示詳細紀錄」截圖給 AI 看。"),
]


def main():
    files = [a for a in sys.argv[1:] if Path(a).exists()]
    try:
        import ctypes
        ctypes.windll.shcore.SetProcessDpiAwareness(1)  # 高解析螢幕上字才不會糊
    except Exception:
        pass
    root = tk.Tk()
    App(root, files)
    root.mainloop()


if __name__ == "__main__":
    main()
