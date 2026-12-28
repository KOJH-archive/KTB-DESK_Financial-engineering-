"""Live foreign-flow views over the master CSV, without an Excel connection."""
from __future__ import annotations

import argparse
import csv
from datetime import datetime, timedelta
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from basis_engine import KST, MULT
from curve_lab.foreign_flow import AMOUNT_BANDS, PRICE_STEP, MasterFlowLog, amount_label
from curve_lab.foreign_profile import ForeignPriceProfile
from curve_lab.foreign_bars import ForeignBars
from curve_lab.flow_spread_view import FlowSpreadView


def display(value, spec=",.0f"):
    return "—" if value is None else format(value, spec)


def build(root, directory, *, show_spread=False, spread_parent=None):
    standalone = isinstance(root, (tk.Tk, tk.Toplevel))
    if standalone:
        root.title("KTB Curve Lab · 외국인 수급")
        root.geometry("1120x850" if show_spread else "1120x740")
        root.minsize(760, 580)
    log = MasterFlowLog(directory)
    toolbar = ttk.Frame(root, padding=10)
    toolbar.pack(fill="x")
    ttk.Label(toolbar, text="외국인 수급", font=("맑은 고딕", 16, "bold")).pack(side="left")
    status = tk.StringVar(value="당일 RTD 로그 확인 중")
    ttk.Label(toolbar, textvariable=status).pack(side="left", padx=12)
    cards = ttk.Frame(root, padding=(10, 0, 10, 8))
    cards.pack(fill="x")
    summaries = {}
    for tenor, label in (("3y", "3년 국채선물"), ("10y", "10년 국채선물")):
        panel = ttk.LabelFrame(cards, text=label, padding=8)
        panel.pack(side="left", fill="x", expand=True, padx=4)
        summaries[tenor] = tk.StringVar(value="당일 누적 순매수 —")
        ttk.Label(panel, textvariable=summaries[tenor], font=("맑은 고딕", 11)).pack(anchor="w")

    tabs = ttk.Notebook(root)
    tabs.pack(fill="both", expand=True, padx=10, pady=2)
    prices, timeline, amounts = (ttk.Frame(tabs, padding=8) for _ in range(3))
    tabs.add(prices, text="가격대별 분포")
    tabs.add(timeline, text="시간대별 수급")
    tabs.add(amounts, text="추정 명목금액대")
    spread = spread_parent if spread_parent is not None else ttk.Frame(tabs, padding=8)
    if spread_parent is None:
        tabs.add(spread, text="순매수 · 10−3 스프레드")
    spread_view = FlowSpreadView(spread)
    if show_spread:
        tabs.select(spread)
    mode = tk.StringVar(value="gross")
    mode_bar = ttk.Frame(prices)
    mode_bar.pack(fill="x")
    ttk.Radiobutton(mode_bar, text="매수·매도", value="gross", variable=mode).pack(side="left")
    ttk.Radiobutton(mode_bar, text="순매수 차이", value="net", variable=mode).pack(side="left", padx=8)
    chart_frame = ttk.Frame(prices)
    chart_frame.pack(fill="both", expand=True)
    charts = {}
    for col, tenor in enumerate(summaries):
        charts[tenor] = ForeignPriceProfile(chart_frame, "3년 선물" if tenor == "3y" else "10년 선물")
        charts[tenor].grid(row=0, column=col, sticky="nsew", padx=4)
        chart_frame.columnconfigure(col, weight=1, uniform="profile")
    chart_frame.rowconfigure(0, weight=1)

    time_bar = ttk.Frame(timeline)
    time_bar.pack(fill="x", pady=(0, 5))
    width = tk.StringVar(value="5")
    ttk.Label(time_bar, text="관측 시각 기준 (KST)").pack(side="left")
    selector = ttk.Combobox(time_bar, values=("5", "15", "30"), textvariable=width, state="readonly", width=4)
    selector.pack(side="left", padx=5)
    ttk.Label(time_bar, text="분 · 마지막 구간 진행 중").pack(side="left")
    ttk.Label(amounts, text="매수와 매도 각각의 관측 증가분을 추정 명목금액으로 분류합니다.").pack(anchor="w")

    def table(parent, columns):
        frame = ttk.Frame(parent)
        frame.pack(fill="both", expand=True)
        tree = ttk.Treeview(frame, columns=tuple(range(len(columns))), show="headings")
        scroll = ttk.Scrollbar(frame, command=tree.yview)
        tree.configure(yscrollcommand=scroll.set)
        tree.pack(side="left", fill="both", expand=True)
        scroll.pack(side="right", fill="y")
        for index, (title, pixels) in enumerate(columns):
            tree.heading(index, text=title)
            tree.column(index, width=pixels, anchor="w" if index < 2 else "e")
        tree.tag_configure("buy", foreground="#087f8c")
        tree.tag_configure("sell", foreground="#a6501a")
        return tree

    common = (("만기", 65), ("구간", 145), ("매수 계약", 90), ("매도 계약", 90), ("순매수", 95))
    time_graph = ForeignBars(timeline, "계약")
    money_graph = ForeignBars(amounts, "억원")
    time_table, money_table = ttk.Frame(timeline), ttk.Frame(amounts)
    times = table(time_table, (*common, ("불균형", 80), ("매수 추정 평균가", 130), ("매도 추정 평균가", 130),
                             ("관측쌍", 75)))
    cash = table(money_table, (*common, ("매수 추정 억원", 125), ("매도 추정 억원", 125)))

    def switch_view(toolbar, graph, detail):
        selected = tk.StringVar(value="graph")
        def show(*_):
            visible, hidden = (graph, detail) if selected.get() == "graph" else (detail, graph)
            hidden.pack_forget()
            visible.pack(fill="both", expand=True)
        for value, label in (("graph", "그래프"), ("table", "표")):
            ttk.Radiobutton(toolbar, text=label, variable=selected, value=value).pack(side="left", padx=(8, 0))
        selected.trace_add("write", show)
        show()

    money_bar = ttk.Frame(amounts)
    money_bar.pack(fill="x", pady=(4, 0))
    switch_view(time_bar, time_graph, time_table)
    switch_view(money_bar, money_graph, money_table)
    ttk.Label(root, padding=(12, 6), wraplength=730,
              text="순매수는 공급자 누적 매수−매도. 가격·금액은 공통 선물 체결가 기반 추정치. "
                   "10초 초과 공백과 재연결·리셋 직후 5초는 배정 제외. 실제 외국인 체결원장이나 보유잔고는 제공되지 않습니다.")\
        .pack(anchor="w")

    def rows():
        for tenor, flow in log.tenors.items():
            for bucket, totals in sorted(flow.time[int(width.get())].items(), reverse=True):
                yield "time", tenor, bucket.isoformat(), totals.values()
            for index, totals in sorted(flow.prices.items(), reverse=True):
                yield "price", tenor, f"{index * PRICE_STEP:.2f}–{(index + 1) * PRICE_STEP:.2f}", totals.values()
            for low in AMOUNT_BANDS:
                if low in flow.amounts:
                    yield "notional", tenor, amount_label(low), flow.amounts[low].values()

    def export():
        payload = [{"kind": kind, "tenor": tenor, "bucket": bucket, **values}
                   for kind, tenor, bucket, values in rows()]
        if not payload:
            messagebox.showinfo("외국인 수급", "내보낼 관측 구간이 없습니다.", parent=root)
            return
        target = filedialog.asksaveasfilename(parent=root, defaultextension=".csv",
                                             initialfile=f"foreign_flow_{datetime.now(KST):%Y%m%d_%H%M%S}.csv",
                                             filetypes=[("CSV", "*.csv")])
        if target:
            try:
                with open(target, "w", encoding="utf-8-sig", newline="") as stream:
                    writer = csv.DictWriter(stream, fieldnames=list(payload[0]))
                    writer.writeheader()
                    writer.writerows(payload)
            except OSError as error:
                messagebox.showerror("외국인 수급", str(error), parent=root)

    ttk.Button(toolbar, text="집계 CSV 저장", command=export).pack(side="right")

    def render():
        now = datetime.now(KST)
        for tenor, flow in log.tenors.items():
            fresh = flow.stamp is not None and 0 <= (now - flow.stamp).total_seconds() <= 6 and not flow.frozen
            counts = flow.cumulative
            net = display(counts[0] - counts[1], "+,.0f") if counts is not None else "—"
            label = "갱신 정체 의심" if flow.frozen else "관측 중" if fresh else "갱신 대기"
            stamp = flow.stamp.strftime("%H:%M:%S") if flow.stamp else "—"
            summaries[tenor].set(f"당일 누적 순매수 {net} 계약  |  {stamp}  {label}  |  배정 제외 {flow.skipped:,}회")
            charts[tenor].set_data(flow.profile(), flow.price, fresh, mode.get(), counts is not None and fresh)
        minutes = int(width.get())
        end = now.replace(minute=now.minute // minutes * minutes, second=0, microsecond=0)
        slots = [end - timedelta(minutes=i * minutes) for i in range(11, -1, -1)]
        time_graph.set_data([slot.strftime("%H:%M") for slot in slots], {
            tenor: [(b.buy, b.sell) if (b := flow.time[minutes].get(slot)) else None for slot in slots]
            for tenor, flow in log.tenors.items()
        })
        money_graph.set_data([f"{low}억+" if low == AMOUNT_BANDS[-1] else f"{low}~{AMOUNT_BANDS[i+1]}억"
                              for i, low in enumerate(AMOUNT_BANDS)], {
            tenor: [(b.buy_points * MULT / 1e8, b.sell_points * MULT / 1e8)
                    if (b := flow.amounts.get(low)) else None for low in AMOUNT_BANDS]
            for tenor, flow in log.tenors.items()
        })
        for tree in (times, cash):
            tree.delete(*tree.get_children())
        for kind, tenor, bucket, values in rows():
            tag = "buy" if values["net"] > 0 else "sell" if values["net"] < 0 else ""
            base = (tenor, bucket, display(values["buy"]), display(values["sell"]), display(values["net"], "+,.0f"))
            if kind == "time":
                label = datetime.fromisoformat(bucket).strftime("%H:%M")
                times.insert("", "end", values=(tenor, label, *base[2:], display(values["imbalance"], ".1%"),
                                                 display(values["buy_vwap_proxy"], ".3f"),
                                                 display(values["sell_vwap_proxy"], ".3f"), values["samples"]), tags=(tag,))
            elif kind == "notional":
                buy, sell = (values[f"{side}_notional_proxy_krw"] for side in ("buy", "sell"))
                cash.insert("", "end", values=(*base, display(buy / 1e8 if buy is not None else None, ",.2f"),
                                               display(sell / 1e8 if sell is not None else None, ",.2f")), tags=(tag,))

    def tick():
        if not root.winfo_ismapped() and not spread.winfo_ismapped():
            return root.after(3000, tick)
        try:
            exists = log.refresh(datetime.now(KST))
        except (OSError, UnicodeError, csv.Error) as error:
            status.set(f"로그 재시도 · {error}")
        else:
            status.set("당일 RTD 로그 · 관찰 전용" if exists else "당일 RTD 로그 대기")
            if root.winfo_ismapped():
                render()
            if spread.winfo_ismapped():
                spread_view.update(log.samples, datetime.now(KST))
        return root.after(3000, tick)

    selector.bind("<<ComboboxSelected>>", lambda _event: render())
    mode.trace_add("write", lambda *_args: render())
    job = root.after(0, lambda: schedule())

    def schedule():
        nonlocal job
        job = tick()

    def cleanup(event):
        if event.widget is root:
            root.after_cancel(job)

    root.bind("<Destroy>", cleanup, add="+")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--log-dir", default="data/p0_monitor")
    parser.add_argument("--spread", action="store_true", help="Open the flow / spread tab")
    args = parser.parse_args()
    root = tk.Tk()
    ttk.Style().theme_use("clam")
    build(root, args.log_dir, show_spread=args.spread)
    root.mainloop()


if __name__ == "__main__":
    main()
