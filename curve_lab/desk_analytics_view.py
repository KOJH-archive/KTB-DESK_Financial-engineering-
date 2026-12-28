"""Interactive size, DV01, stress and crossing-cost view for the live desk."""
import json
from pathlib import Path
import tkinter as tk
from tkinter import ttk

from curve_lab.desk_analytics import curve_package


def fmt(value, spec=",.0f"):
    return "—" if value is None else format(value, spec)


def build(parent):
    controls = ttk.Frame(parent, padding=(8, 5))
    controls.pack(fill="x")
    ttk.Label(controls, text="10선 계약 수").pack(side="left")
    size = tk.StringVar(value="1")
    ttk.Spinbox(controls, from_=1, to=30, width=5, textvariable=size).pack(side="left", padx=(4, 12))
    directions = ("스티프너 · 3선 매수 / 10선 매도", "플래트너 · 3선 매도 / 10선 매수")
    side = tk.StringVar(value=directions[0])
    ttk.Combobox(controls, textvariable=side, values=directions, state="readonly", width=33).pack(side="left")
    status = tk.StringVar(value="정상 관측 대기")
    ttk.Label(controls, textvariable=status).pack(side="left", padx=12)

    cards = ttk.Frame(parent, padding=(8, 4))
    cards.pack(fill="x")
    metrics = {}
    for key, title in (("size", "DV01 비율 · 정수 수량"), ("parallel", "평행 +1bp 손익"),
                       ("slope", "스프레드 +1bp 손익"), ("cost", "왕복 비용 · 필요 스프레드 변화")):
        box = ttk.LabelFrame(cards, text=title, padding=(8, 5))
        box.pack(side="left", fill="x", expand=True, padx=(0, 6))
        metrics[key] = tk.StringVar(value="—")
        ttk.Label(box, textvariable=metrics[key]).pack(anchor="w")

    def table(title, columns, height):
        box = ttk.LabelFrame(parent, text=title, padding=8)
        box.pack(fill="x", padx=8, pady=4)
        tree = ttk.Treeview(box, columns=tuple(range(len(columns))), show="headings", height=height)
        tree.pack(fill="x")
        for index, text in enumerate(columns):
            tree.column(index, width=110, anchor="w" if index == 0 else "e")
            tree.heading(index, text=text)
        return tree

    stress = table("금리 스트레스 · 표준채 가격 재평가",
                   ("시나리오", "3년 (bp)", "10년 (bp)", "DV01 손익 (원)", "재평가 손익 (원)", "비선형 차이 (원)"), 6)
    liquidity = table("화면 5호가 기준 · 전량 시장가 체결 가정",
                       ("선물", "포지션 (계약)", "진입 VWAP", "반대 방향 VWAP", "진입 표시 잔량", "왕복 호가비용 (원)"), 2)
    ttk.Label(parent, padding=8, wraplength=1040,
              text="DV01은 현금결제 KRX 표준채 근사입니다. 스프레드 +1bp는 3년 −0.5bp·10년 +0.5bp로 계산합니다. "
                   "호가비용은 현재 양방향 화면 호가의 스냅샷이며, 체결·확정 호가·실제 결제 바스켓은 검증 대기입니다.").pack(anchor="w")

    settings = Path(__file__).with_name("config.costs.local.json")
    last_row = None

    def draw():
        for tree in (stress, liquidity):
            tree.delete(*tree.get_children())
        for value in metrics.values():
            value.set("—")
        if last_row is None:
            status.set("신선한 정상 호가 대기")
            return
        try:
            lots = int(size.get())
            if not 1 <= lots <= 30:
                raise ValueError
        except ValueError:
            status.set("10선 계약 수는 1~30의 정수")
            return
        try:
            costs = json.loads(settings.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError):
            costs = {}
        if not isinstance(costs, dict):
            costs = {}
        model = curve_package(last_row, lots, 1 if side.get() == directions[0] else -1, costs)
        if model is None:
            status.set("양쪽 표준채 DV01 대기")
            return
        status.set("관찰용 추정")
        q3, q10 = model["quantities"]
        metrics["size"].set(f"3선 {q3:+,} / 10선 {q10:+,}계약\n10선 1계약당 3선 {model['ratio']:.3f}계약")
        metrics["parallel"].set(f"{model['parallel']:+,.0f}원\n잔여 DV01 {model['residual_dv01']:+,.0f}원/bp")
        metrics["slope"].set(f"{model['slope']:+,.0f}원\n양끝 평균 금리 고정")
        if model["crossing"] is not None:
            metrics["cost"].set(f"호가만 {fmt(model['crossing'])}원 / {fmt(model['crossing_breakeven'], '.2f')}bp\n"
                                + ("전체 비용 미입력" if model["full_cost"] is None else
                                   f"비용 포함 {fmt(model['full_cost'])}원 / {fmt(model['full_breakeven'], '.2f')}bp"))
        else:
            metrics["cost"].set("양방향 표시 깊이 부족")
        for label, shock3, shock10, linear, repriced, extra in model["scenarios"]:
            stress.insert("", "end", values=(label, f"{shock3:+d}", f"{shock10:+d}", fmt(linear, "+,.0f"),
                                              fmt(repriced, "+,.0f"), fmt(extra, "+,.0f")))
        for index, (label, qty) in enumerate(zip(("3년 선물", "10년 선물"), (q3, q10))):
            enter, unwind, cross, depth = model["fills"][index] if model["fills"] else (None,) * 4
            liquidity.insert("", "end", values=(label, f"{qty:+,}", fmt(enter, ".3f"), fmt(unwind, ".3f"),
                                                  fmt(depth), fmt(cross)))

    def refresh(row):
        nonlocal last_row
        last_row = row
        draw()

    size.trace_add("write", lambda *_: draw())
    side.trace_add("write", lambda *_: draw())
    return refresh
