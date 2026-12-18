"""即時逐字稿：邊錄邊出字。2026-12-17 Claude Code 撰寫。

做法：
- 錄音每 0.1 秒交進來一小塊，累積成「還沒定稿的聲音」。
- 大約每 0.8 秒把還沒定稿的聲音整段重轉一次，先顯示出來（暫定文字）。
  連續兩次結果開頭相同的字，視為穩定；後面不同的字用灰色，表示可能還會變。
- 講者停頓約半秒，或這段超過 12 秒，就把這一段定稿成一行，接著處理下一段。
- 電腦忙不過來時，略過暫定文字，先把落後的聲音定稿，不會越積越多。
"""
import queue
import threading
import time

SR = 16000
TICK = 0.8        # 每隔幾秒更新一次暫定文字
PAUSE = 0.55      # 停頓多久算一句講完
MAX_SEG = 12.0    # 一行最長幾秒
BEHIND = 18.0     # 落後超過幾秒就先趕進度


def stable_prefix(a, b):
    n = 0
    for x, y in zip(a, b):
        if x != y:
            break
        n += 1
    return n


class LiveStream:
    def __init__(self, transcribe, finalize, on_partial, on_line, log=lambda s: None):
        """transcribe(audio)→文字；finalize(audio)→[(相對秒數, 文字)]；
        on_partial(開始秒數, 穩定文字, 未穩定文字)；on_line(秒數, 文字, 結束秒數)。"""
        self.transcribe, self.finalize = transcribe, finalize
        self.on_partial, self.on_line, self.log = on_partial, on_line, log
        self.q = queue.Queue()
        self.ended = threading.Event()
        self.cost = []  # 每次轉寫花幾秒

    def feed(self, block):
        self.q.put(block)

    def end(self):
        self.ended.set()

    def run(self):
        import numpy as np
        from faster_whisper.vad import VadOptions, get_speech_timestamps
        opt = VadOptions(min_silence_duration_ms=300, speech_pad_ms=100)
        buf, base, prev, got = np.zeros(0, dtype=np.float32), 0.0, "", 0  # base：buf 開頭是錄音的第幾秒
        last = 0.0
        while True:
            parts = []
            while not self.q.empty():
                parts.append(self.q.get_nowait())
            if parts:
                buf = np.concatenate([buf] + parts)
                got += sum(len(x) for x in parts)
            closing = self.ended.is_set() and self.q.empty()
            dur = len(buf) / SR
            if not closing and (dur < 0.6 or time.time() - last < TICK):
                time.sleep(0.05)
                continue
            last = time.time()
            spans = get_speech_timestamps(buf, opt) if dur > 0.2 else []
            if not spans:
                if closing:
                    break
                if dur > 1.5:  # 沒人講話：只留最後半秒，免得切掉下一句的開頭
                    keep = int(0.5 * SR)
                    base += (len(buf) - keep) / SR
                    buf = buf[-keep:]
                    if prev:
                        self.on_partial(base, "", "")
                        prev = ""
                continue
            cut = None
            end = spans[-1]["end"] / SR
            if closing:
                cut = len(buf)
            elif dur > BEHIND:
                cut = self._quiet(buf[: int(25 * SR)], np)
            elif dur - end >= PAUSE:
                cut = min(len(buf), int((end + 0.15) * SR))
            elif dur >= MAX_SEG:
                cut = self._quiet(buf, np)
            t = time.time()
            if cut is None:
                text = self.transcribe(buf)
                self.cost.append(time.time() - t)
                k = stable_prefix(prev, text)
                prev = text
                self.on_partial(base + spans[0]["start"] / SR, text[:k], text[k:])
                continue
            seg = buf[:cut]
            first = min(spans[0]["start"], max(0, cut - 1)) / SR
            try:
                for s, x in self.finalize(seg):
                    self.on_line(base + max(s, first), x, base + cut / SR)
            except Exception as e:
                self.log(f"（{base:.0f} 秒處這一段即時稿失敗：{e}）")
            self.cost.append(time.time() - t)
            self.on_partial(base, "", "")
            base += cut / SR
            buf, prev = buf[cut:], ""
            last = 0.0 if len(buf) > SR else last
            if closing:
                break

    @staticmethod
    def _quiet(buf, np):
        """在最後 3 秒裡找最安靜的 0.1 秒切開，避免把一個字切成兩半。"""
        n = min(len(buf), SR * 3)
        tail = buf[-n:]
        e = [np.abs(tail[i:i + 1600]).mean() for i in range(0, len(tail) - 1600, 800)]
        return len(buf) - n + int(np.argmin(e)) * 800 + 800
