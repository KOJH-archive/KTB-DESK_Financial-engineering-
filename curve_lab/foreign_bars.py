"""Two aligned panels for foreign buy, sell and net observations."""
import tkinter as tk
from tkinter import ttk

from curve_lab.foreign_profile import BUY, SELL, INK, MUTED, LINE


class ForeignBars(ttk.Frame):
    def __init__(self, parent, unit):
        super().__init__(parent)
        self.unit = unit
        self.data = ([], {})
        self.detail = tk.StringVar(value="매수 위쪽 · 매도 아래쪽 · 순매수는 점으로 표시")
        self.canvas = tk.Canvas(self, background="white", highlightthickness=0, height=310)
        self.canvas.pack(fill="both", expand=True)
        ttk.Label(self, textvariable=self.detail).pack(anchor="w", pady=4)
        self.canvas.bind("<Configure>", lambda _: self.draw())
        self.canvas.bind("<Motion>", self.hover)

    def set_data(self, labels, points):
        self.data = labels, points
        if self.winfo_ismapped():
            self.draw()

    def plot_bounds(self):
        return 95, self.canvas.winfo_width() - 14

    def draw(self):
        c = self.canvas
        c.delete("all")
        labels, points = self.data
        left, right = self.plot_bounds()
        h = c.winfo_height()
        if not labels or not any(any(p is not None for p in values) for values in points.values()):
            c.create_text(18, 22, text="표시할 관측 구간이 없습니다.", fill=MUTED, anchor="w")
            return
        if right - left < 130 or h < 130:
            return
        step = (right - left) / len(labels)
        scale = max(1, *(max(p) for values in points.values() for p in values if p is not None))
        band = (h - 31) / 2
        for index, (tenor, values) in enumerate(points.items()):
            top = index * band + 7
            zero = top + band / 2
            radius = band / 2 - 11
            c.create_text(8, top + 7, text="3년 선물" if tenor == "3y" else "10년 선물", fill=INK, anchor="w")
            c.create_text(8, top + 26, text=f"±{scale:,.0f} {self.unit}", fill=MUTED, anchor="w")
            c.create_line(left, zero, right, zero, fill=LINE)
            c.create_line(left, top + band, right, top + band, fill=LINE)
            for i, pair in enumerate(values):
                if pair is None:
                    continue
                buy, sell = pair
                x = left + step * (i + 0.5)
                half = max(1, min(22, step * 0.32))
                for amount, direction, color in ((buy, -1, BUY), (sell, 1, SELL)):
                    if amount:
                        edge = zero + direction * radius * amount / scale
                        c.create_rectangle(x - half, min(zero, edge), x + half, max(zero, edge),
                                           fill=color, outline="")
                net = zero - radius * (buy - sell) / scale
                c.create_oval(x - 2.5, net - 2.5, x + 2.5, net + 2.5, fill=INK, outline="white")
        stride = max(1, int(76 / step) + (1 if step < 76 else 0))
        for i, label in enumerate(labels):
            if i % stride == 0:
                c.create_text(left + step * (i + 0.5), h - 11, text=label, fill=MUTED)

    def hover(self, event):
        labels, points = self.data
        left, right = self.plot_bounds()
        if not labels or not left <= event.x < right:
            return
        index = int((event.x - left) / (right - left) * len(labels))
        parts = [labels[index]]
        for tenor, values in points.items():
            pair = values[index]
            label = "3선" if tenor == "3y" else "10선"
            if pair is None:
                parts.append(f"{label} 관측 없음")
            else:
                buy, sell = pair
                parts.append(f"{label} 매수 {buy:,.1f} / 매도 {sell:,.1f} / 순 {buy - sell:+,.1f} {self.unit}")
        self.detail.set("  ·  ".join(parts))
