"""Live KTB cash benchmark curve, butterfly and funded holding analysis."""
from datetime import datetime, timezone
from math import ceil, floor
import tkinter as tk
from tkinter import ttk

from basis_engine import KST
from curve_lab.cash_curve import TENORS, carry_rows, observed_curve


def show(value, style=".3f"):
    return "—" if value is None else format(value, style)


class CashCurveChart(tk.Canvas):
    def __init__(self, parent):
        super().__init__(parent, background="white", highlightthickness=0, height=295)
        self.curve = observed_curve({})
        self.bind("<Configure>", lambda _: self.draw())

    def update_curve(self, curve):
        self.curve = curve
        self.draw()

    def draw(self):
        self.delete("all")
        w, h = self.winfo_width(), self.winfo_height()
        if w < 250 or h < 135:
            return
        yields = self.curve["yields"]
        values = [value for value in yields.values() if value is not None]
        if not values:
            self.create_text(22, 22, text="현물 지표수익률 관측 대기", fill="#52657a", anchor="nw")
            return
        lo = floor((min(values) - .01) * 20) / 20
        hi = ceil((max(values) + .01) * 20) / 20
        left, right, top, bottom = 62, w - 60, 32, h - 32

        def x(tenor):
            return left + (int(tenor[:-1]) - 3) / 7 * (right - left)

        def y(value):
            return bottom - (value - lo) / (hi - lo) * (bottom - top)

        for i in range(5):
            value = lo + (hi - lo) * i / 4
            ordinate = y(value)
            self.create_line(left, ordinate, right, ordinate, fill="#e1e7ee")
            self.create_text(left - 8, ordinate, text=f"{value:.3f}%", anchor="e", fill="#52657a")
        for tenor in TENORS:
            self.create_text(x(tenor), bottom + 13, text=f"{tenor[:-1]}년", fill="#52657a")
        fitted = self.curve["fitted_5y"]
        if fitted is not None:
            self.create_line(x("3y"), y(yields["3y"]), x("10y"), y(yields["10y"]), fill="#9a6e42", dash=(4, 4))
            px, py = x("5y"), y(fitted)
            self.create_oval(px - 3, py - 3, px + 3, py + 3, outline="#9a6e42", width=2)
            if yields["5y"] is not None:
                self.create_line(px, py, px, y(yields["5y"]), fill="#9a6e42", width=2)
        for a, b in zip(TENORS, TENORS[1:]):
            if yields[a] is not None and yields[b] is not None:
                self.create_line(x(a), y(yields[a]), x(b), y(yields[b]), fill="#166d81", width=2)
        for tenor, value in yields.items():
            if value is None:
                continue
            px, py = x(tenor), y(value)
            self.create_oval(px - 4, py - 4, px + 4, py + 4, fill="#166d81", outline="white")
            label_y = py - 12 if py > top + 15 else py + 13
            self.create_text(px, label_y, text=f"{value:.3f}%", fill="#154256")


def build(parent):
    top = ttk.Frame(parent, padding=6)
    top.pack(fill="x")
    status = tk.StringVar(value="현물 지표수익률 관측 대기")
    ttk.Label(top, textvariable=status).pack(side="left")
    ttk.Label(top, text="실선 CheckExpert 지표수익률 · 점선 3년–10년 직선").pack(side="right")
    cards = ttk.Frame(parent, padding=(6, 0, 6, 6))
    cards.pack(fill="x")
    spreads = {}
    for key, title in (("weighted_fly", "만기 가중 버터플라이"), ("equal_fly", "동일 가중 버터플라이")):
        panel = ttk.LabelFrame(cards, text=title, padding=(8, 4))
        panel.pack(side="left", fill="x", expand=True, padx=4)
        spreads[key] = tk.StringVar(value="—")
        ttk.Label(panel, textvariable=spreads[key]).pack(anchor="w")
    chart = CashCurveChart(parent)
    chart.pack(fill="both", expand=True, padx=8)

    panel = ttk.LabelFrame(parent, text="현물 매수 보유 · 캐리와 롤다운", padding=8)
    panel.pack(fill="x", padx=8, pady=7)
    controls = ttk.Frame(panel)
    controls.pack(fill="x", pady=(0, 5))
    ttk.Label(controls, text="결제일부터 보유").pack(side="left")
    horizon = tk.StringVar(value="30")
    ttk.Combobox(controls, values=("7", "30", "90"), textvariable=horizon, width=5,
                 state="readonly").pack(side="left", padx=6)
    ttk.Label(controls, text="달력일 · 액면 1억원당 원 · 거래 수수료 별도").pack(side="left")
    columns = ("만기", "검증 종목", "캐리 (원)", "롤다운 (원)", "합계 (원)", "입력 상태")
    table = ttk.Treeview(panel, columns=tuple(range(len(columns))), show="headings", height=3)
    for i, (title, width) in enumerate(zip(columns, (65, 100, 120, 120, 120, 475))):
        table.heading(i, text=title)
        table.column(i, width=width, anchor="e" if i in (2, 3, 4) else "w")
    table.pack(fill="x")
    ttk.Label(panel, wraplength=1040,
              text="캐리는 매도호가에 매수해 금리가 같다고 가정한 조달 후 손익입니다. "
                   "롤다운은 검증 호가의 잔존만기별 수익률곡선이 유지될 때 추가되는 가격 변화입니다.").pack(anchor="w", pady=(6, 0))
    latest = None
    verified = None

    def render():
        row = latest or {}
        curve = observed_curve(row)
        status.set("현물 지표수익률 · 관찰 시각 " + datetime.fromisoformat(row["timestamp_utc"]).astimezone(KST).strftime("%H:%M:%S")
                   if row else "현물 지표수익률 관측 대기")
        spreads["weighted_fly"].set(f"{show(curve['weighted_fly'], '+.2f')} bp  ·  5년 − 3/10년 직선 보간")
        spreads["equal_fly"].set(f"{show(curve['equal_fly'], '+.2f')} bp  ·  2 × 5년 − 3년 − 10년")
        chart.update_curve(curve)
        table.delete(*table.get_children())
        for tenor, code, carry, roll, total, note in carry_rows(verified, int(horizon.get()), datetime.now(timezone.utc)):
            table.insert("", "end", values=(tenor, code or "", *("" if x is None else f"{x:+,.0f}" for x in (carry, roll, total)), note))

    def refresh(row, cash_inputs=None):
        nonlocal latest, verified
        latest, verified = row, cash_inputs
        render()

    horizon.trace_add("write", lambda *_: render())
    refresh(None)
    return refresh
