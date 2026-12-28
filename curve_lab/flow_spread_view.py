"""Synchronized intraday panels and lead/lag table for the foreign-flow window."""
from datetime import timedelta
import tkinter as tk
from tkinter import ttk

from curve_lab.flow_spread import MINUTE, MIN_PAIRS, completed_bars, lead_lag, minute


class FlowSpreadView:
    def __init__(self, parent):
        self.bars = {}
        self.now = None
        self.detail = tk.StringVar(value="차트에 마우스를 올리면 분별 값이 표시됩니다.")
        self.status = tk.StringVar(value="당일 관측 대기")
        self.span = tk.StringVar(value="60")
        controls = ttk.Frame(parent)
        controls.pack(fill="x")
        ttk.Label(controls, text="최근").pack(side="left")
        select = ttk.Combobox(controls, values=("30", "60", "120"), textvariable=self.span,
                              state="readonly", width=4)
        select.pack(side="left", padx=4)
        ttk.Label(controls, text="분 · KST").pack(side="left")
        ttk.Label(controls, textvariable=self.status).pack(side="left", padx=12)
        select.bind("<<ComboboxSelected>>", lambda _: self.draw())
        self.chart = tk.Canvas(parent, background="white", highlightthickness=0, height=295)
        self.chart.pack(fill="both", expand=True, pady=(6, 2))
        self.chart.bind("<Configure>", lambda _: self.draw())
        self.chart.bind("<Motion>", self.hover)
        ttk.Label(parent, textvariable=self.detail).pack(anchor="w")
        ttk.Label(parent, text=f"시차별 Pearson 상관 · +시차는 순매수가 먼저 · {MIN_PAIRS}쌍 미만은 미표시",
                  font=("맑은 고딕", 10, "bold")).pack(anchor="w", pady=(6, 1))
        columns = ("lag", "n", "3y", "10y")
        self.stats = ttk.Treeview(parent, columns=columns, show="headings", height=11)
        for name, title in zip(columns, ("시차 (분)", "유효 쌍", "3선 순매수 × 스프레드 변화", "10선 순매수 × 스프레드 변화")):
            self.stats.heading(name, text=title)
            self.stats.column(name, width=175 if name in ("3y", "10y") else 65, anchor="center")
        self.stats.pack(fill="x")

    def update(self, samples, now):
        self.now = now
        self.bars, quality = completed_bars(samples, now)
        changes = sum(b.change is not None for b in self.bars.values())
        self.status.set(f"당일 완료 {len(self.bars)}분 · 변화 {changes}분 · 제외 {quality['excluded_minutes']}분"
                        f" · 정체 {quality['frozen_rows']:,}행")
        self.stats.delete(*self.stats.get_children())
        for lag, count, three, ten in lead_lag(self.bars):
            self.stats.insert("", "end", values=(f"{lag:+d}" if lag else "0", count,
                                                   "—" if three is None else f"{three:+.2f}",
                                                   "—" if ten is None else f"{ten:+.2f}"))
        self.draw()

    def timeframe(self):
        end = minute(self.now)
        return end - timedelta(minutes=int(self.span.get())), end

    def draw(self):
        self.chart.delete("all")
        if self.now is None:
            return
        c = self.chart
        w, h = c.winfo_width(), c.winfo_height()
        if w < 200 or h < 140:
            return
        start, end = self.timeframe()
        left, right = 116, w - 18
        minutes = int(self.span.get())
        pixels = (right - left) / minutes
        items = [(slot, b) for slot, b in self.bars.items() if start <= slot < end]
        lane = (h - 25) / 3
        labels = (("10−3 선물 수익률차", "bp", "close", "#263965"),
                  ("3선 외국인 순매수", "계약", "net3", "#087f8c"),
                  ("10선 외국인 순매수", "계약", "net10", "#745297"))
        for offset in range(0, minutes + 1, max(5, minutes // 6)):
            x = left + offset * pixels
            c.create_line(x, 5, x, h - 23, fill="#e4e9f0")
            c.create_text(x, h - 9, text=(start + offset * MINUTE).strftime("%H:%M"), fill="#52657a")
        for i, (label, unit, field, color) in enumerate(labels):
            top, bottom = i * lane + 11, (i + 1) * lane - 3
            values = [getattr(b, field) for _, b in items]
            if i == 0:
                low, high = min(values, default=0), max(values, default=0)
                if high - low < 0.1:
                    low, high = low - 0.05, high + 0.05
            else:
                high = max(1, max(map(abs, values), default=0))
                low = -high
            c.create_text(6, top, text=label, anchor="nw", fill=color)
            c.create_text(6, top + 17, text=f"{low:,.1f} ~ {high:,.1f} {unit}", anchor="nw", fill="#52657a")
            c.create_line(left, bottom, right, bottom, fill="#dce4ec")
            zero = bottom - (bottom - top) * (0 - low) / (high - low)
            if i:
                c.create_line(left, zero, right, zero, fill="#a9b5c3")
            previous = None
            for slot, b in items:
                x = left + ((slot - start) / MINUTE + 0.5) * pixels
                value = getattr(b, field)
                y = bottom - (bottom - top) * (value - low) / (high - low)
                if i == 0:
                    if previous and slot - previous[0] == MINUTE and b.segment == previous[1]:
                        c.create_line(previous[2], previous[3], x, y, fill=color, width=2)
                    c.create_oval(x - 2, y - 2, x + 2, y + 2, fill=color, outline="")
                    previous = slot, b.segment, x, y
                elif value:
                    half = max(1, pixels * 0.34)
                    c.create_rectangle(x - half, min(y, zero), x + half, max(y, zero),
                                       fill=color if value > 0 else "#c76324", outline="")

    def hover(self, event):
        if self.now is None:
            return
        start, _ = self.timeframe()
        position = (event.x - 116) / max(1, self.chart.winfo_width() - 134)
        if not 0 <= position < 1:
            return
        slot = start + int(int(self.span.get()) * position) * MINUTE
        prefix = f"{slot:%H:%M} KST"
        if (bar := self.bars.get(slot)) is None:
            self.detail.set(f"{prefix} · 유효 완료 분봉 없음")
        else:
            change = "—" if bar.change is None else f"{bar.change:+.2f}bp"
            self.detail.set(f"{prefix} · 3선 {bar.net3:+,}계약 · 10선 {bar.net10:+,}계약"
                            f" · 10−3 {bar.close:.2f}bp · 분간 변화 {change} · 관측 {bar.seconds:.0f}초")
