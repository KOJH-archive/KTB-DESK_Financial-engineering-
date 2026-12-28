"""Read-only monitor for the exact Excel master; no order generation."""
from __future__ import annotations
import argparse,threading,queue,time,os
from contextlib import ExitStack
from pathlib import Path
from datetime import datetime,timezone
from curve_lab.master_rtd import MasterReader,MasterLog
from curve_lab.master_pipeline import collector_lock
from curve_lab.foreign_flow import BOOK_FIELDS, UNCHANGED_SECONDS
from curve_lab.cash_curve import CashInputs
from basis_engine import KST, load_master
from curve_lab.alerts import AlertConfig, AlertEngine
from curve_lab.basket_watch import front_basket, read_basket, read_fixing, reference_basis

def main():
    p=argparse.ArgumentParser(description=__doc__)
    workbook = p.add_mutually_exclusive_group()
    workbook.add_argument("--workbook", default="국채선물 호가창.xlsx")
    workbook.add_argument("--field-validation", action="store_const", dest="workbook",
                          const="outputs/ktb-master-p0/국채선물 호가창_확장_20261228_현장검증.xlsx")
    p.add_argument("--log-dir",default="data")
    p.add_argument("--auto-start", action="store_true", help="Start collection when the window opens")
    p.add_argument("--isolated-excel", action="store_true", help="Open the workbook read-only in a fresh Excel session")
    p.add_argument("--background-excel", action="store_true", help="Keep the dedicated Excel window in the background")
    p.add_argument("--desk-excel", action="store_true", help="Open or reuse the editable Excel RTD workbook")
    a=p.parse_args()
    if a.background_excel and not a.isolated_excel:
        p.error("--background-excel requires --isolated-excel")
    if a.desk_excel and a.isolated_excel:
        p.error("--desk-excel cannot be combined with --isolated-excel")
    if not Path(a.workbook).is_file():
        p.error(f"Workbook file not found: {a.workbook}")
    master = load_master()
    import tkinter as tk
    from tkinter import ttk,filedialog
    root=tk.Tk();root.title("KTB Curve Lab · 통합 데스크 (관찰 전용)");root.geometry("1220x920")
    style=ttk.Style();style.theme_use("clam")
    head=ttk.Frame(root,padding=12);head.pack(fill="x")
    ttk.Label(head,text="국채선물 통합 데스크",font=("맑은 고딕",19,"bold")).pack(anchor="w")
    status=tk.StringVar(value="원본 Excel을 먼저 열고 RTD 연결을 확인하세요.")
    ttk.Label(head,textvariable=status,foreground="#64748b",wraplength=1080).pack(anchor="w")
    glance = ttk.Frame(head)
    glance.pack(fill="x", pady=(6, 0))
    cards = {}
    for key, title in (("3y", "3년 선물"), ("10y", "10년 선물"), ("spread", "10−3 선물 수익률차")):
        card = ttk.LabelFrame(glance, text=title, padding=(10, 4))
        card.pack(side="left", fill="x", expand=True, padx=(0, 8))
        cards[key] = tk.StringVar(value="—")
        ttk.Label(card, textvariable=cards[key]).pack(anchor="w")
    bar=ttk.Frame(root,padding=8);bar.pack(fill="x")
    path=tk.StringVar(value=str(Path(a.workbook)))
    ent=ttk.Entry(bar,textvariable=path);ent.pack(side="left",fill="x",expand=True)
    def choose():
        f=filedialog.askopenfilename(filetypes=[("Excel","*.xlsx *.xlsm")])
        if f:path.set(f)
    browse=ttk.Button(bar,text="파일 선택",command=choose);browse.pack(side="left",padx=5)
    stop=threading.Event();messages=queue.Queue(maxsize=1);state={"last":None}
    cash_active = threading.Event()
    def post(v):
        try:messages.get_nowait()
        except queue.Empty:pass
        try:messages.put_nowait(v)
        except queue.Full:pass
    def worker(pth):
        try:import pythoncom
        except ImportError:post(("error","pywin32 및 xlwings 설치 필요"));return
        pythoncom.CoInitialize()
        try:
            log=MasterLog(a.log_dir)
            with collector_lock(log.directory), ExitStack() as stack:
                excel_app = None
                if a.isolated_excel:
                    import xlwings as xw
                    excel_app = stack.enter_context(xw.App(visible=not a.background_excel, add_book=False))
                    book = excel_app.books.open(str(Path(pth).resolve()), read_only=True, update_links=False)
                    stack.callback(book.close)
                r = MasterReader(Path(pth).resolve(), excel_app=excel_app)
                if a.desk_excel:
                    try:
                        r.connect()
                    except FileNotFoundError:
                        os.startfile(str(r.path))
                cash_verifier, cash_inputs, next_cash = None, None, 0.0
                while not stop.is_set():
                    t=time.monotonic()
                    try:
                        row = r.read()
                        saved = log.append(row)
                        observed = datetime.fromisoformat(row["timestamp_utc"])
                        contract, bonds, fixing = front_basket(master, observed)
                        result = None
                        reason = "계약 마스터에 유효한 근월물 바스켓이 없습니다."
                        entries = [(*bond, None, None) for bond in bonds]
                        if a.desk_excel:
                            try:
                                if r.book.api.ReadOnly:
                                    raise ValueError("현장검증 Excel이 읽기 전용입니다. 편집 가능한 파일을 여세요.")
                                entries = read_basket(r.book, bonds)
                                if contract:
                                    live_fixing = read_fixing(r.book)
                                    if live_fixing is None:
                                        reason = "CheckExpert 근월물 최종거래일 RTD 대기"
                                    elif live_fixing != fixing:
                                        reason = "CheckExpert 최종거래일과 계약 마스터 불일치"
                                    else:
                                        result = reference_basis(entries, row, allow_unknown_firm=True)
                                        if result:
                                            quality = "firm 미확인" if any(bond[5] is None for bond in entries) else "firm 확인"
                                            reason = f"현물 수익률 기준 참고값 · {quality} · 원천 호가시각 미확인"
                                        elif any(bond[5] is False for bond in entries):
                                            reason = "확정 아님으로 응답한 종목이 있어 참고 계산 보류"
                                        else:
                                            reason = "3종 개별 수익률 RTD 또는 3선 양방향 호가 대기"
                            except Exception as exc:
                                reason = f"BasketYieldRTD 입력 대기 · {exc}"
                        else:
                            reason = "KTB_Desk_Start.bat에서 바스켓 Excel을 연결하세요."
                        basket_snapshot = contract, entries, result, reason
                        if not cash_active.is_set():
                            cash_verifier, cash_inputs, next_cash = None, None, 0.0
                        elif t >= next_cash:
                            next_cash = t + 2.0
                            try:
                                if cash_verifier is None:
                                    cash_verifier = CashInputs(log.directory)
                                tables = r.read_input_tables(("BenchmarkRTD", "RTD_Registry"))
                                cash_inputs = cash_verifier.verify(tables, datetime.now(timezone.utc))
                            except Exception:
                                cash_verifier, cash_inputs = None, None
                        post(("ok", row, str(saved), cash_inputs, basket_snapshot))
                    except Exception as exc:
                        cash_verifier, cash_inputs, next_cash = None, None, 0.0
                        post(("error",str(exc)))
                    stop.wait(max(0,1-(time.monotonic()-t)))
        except Exception as exc:post(("error",str(exc)))
        finally:pythoncom.CoUninitialize()
    def start():
        start_button.configure(state="disabled");browse.configure(state="disabled");ent.configure(state="disabled")
        def collect():
            try:
                worker(path_value)
            finally:
                stopped.set()
        path_value = path.get()
        stopped.clear()
        threading.Thread(target=collect,daemon=not a.isolated_excel).start()
    start_button=ttk.Button(bar,text="1초 수집 시작",command=start);start_button.pack(side="left")
    from curve_lab.desk_validation import build as build_validation
    from curve_lab.desk_analytics_view import build as build_analytics
    from curve_lab.cash_curve_view import build as build_cash_curve
    from curve_lab.foreign_dashboard import build as build_foreign
    tabs = ttk.Notebook(root)
    tabs.pack(fill="both", expand=True, padx=10, pady=(0, 8))
    live, foreign, spread, analytics, cash, validation, arbitrage = (ttk.Frame(tabs, padding=6) for _ in range(7))
    tabs.add(live, text="실시간 호가 · 상대가치")
    tabs.add(foreign, text="외국인 수급")
    tabs.add(spread, text="10−3 스프레드 · 선행후행")
    tabs.add(analytics, text="커브 위험 · 체결비용")
    tabs.add(cash, text="현물 커브 · 캐리·롤다운")
    tabs.add(validation, text="데이터 검증 · 비용")
    tabs.add(arbitrage, text="3년선물 차익거래 · 알림")
    build_foreign(foreign, a.log_dir, spread_parent=spread)
    update_analytics = build_analytics(analytics)
    update_cash = build_cash_curve(cash)
    update_validation = build_validation(validation, a.log_dir)
    alert_cfg = {"rich": tk.StringVar(value="2.0"), "cheap": tk.StringVar(value="-2.0"),
                 "spread": tk.StringVar(value="3.0"), "cooldown": tk.StringVar(value="30")}
    alert_engine = AlertEngine(AlertConfig(rich_ticks=2.0, cheap_ticks=-2.0, spread_bp_abs=3.0))
    arb_status = tk.StringVar(value="Excel RTD 연결 대기")
    arb_metrics = tk.StringVar()
    arb_settings = tk.StringVar(value="임계값을 비우면 해당 알림을 끕니다.")
    unknown_firm_alerts = tk.BooleanVar(value=False)
    arb_history = tk.Listbox(arbitrage, height=8)
    def build_arbitrage():
        controls = ttk.LabelFrame(arbitrage, text="알림 임계값", padding=10); controls.pack(fill="x")
        for i, (key, label) in enumerate((("rich", "고평 tick ≥"), ("cheap", "저평 tick ≤"), ("spread", "|10−3| bp ≥"), ("cooldown", "재알림 간격(초)"))):
            ttk.Label(controls, text=label).grid(row=0, column=i*2, padx=4)
            ttk.Entry(controls, textvariable=alert_cfg[key], width=9).grid(row=0, column=i*2+1, padx=4)
        def apply():
            from math import isfinite
            try:
                rich, cheap, spread, cooldown = [float(v.get()) if v.get().strip() else None for v in alert_cfg.values()]
                if (any(v is not None and not isfinite(v) for v in (rich, cheap, spread, cooldown))
                        or (rich is not None and rich <= 0) or (cheap is not None and cheap >= 0)
                        or (spread is not None and spread <= 0) or cooldown is None or cooldown <= 0):
                    raise ValueError
                alert_engine.config = AlertConfig(rich, cheap, spread, cooldown)
                arb_settings.set("알림 설정 적용됨")
            except ValueError:
                arb_settings.set("고평·스프레드·간격은 양수, 저평은 음수로 입력하세요.")
        ttk.Button(controls, text="적용", command=apply).grid(row=0, column=8, padx=6)
        ttk.Label(controls, textvariable=arb_settings).grid(row=1, columnspan=9, sticky="w", pady=(6, 0))
        ttk.Checkbutton(controls, text="firm 미확인 참고 틱도 알림 받기",
                        variable=unknown_firm_alerts).grid(row=2, columnspan=9, sticky="w", pady=(4, 0))
        ttk.Label(arbitrage, textvariable=arb_status, wraplength=1080).pack(anchor="w", pady=8)
        table.pack(fill="x")
        ttk.Label(arbitrage, textvariable=arb_metrics, font=("맑은 고딕", 11, "bold")).pack(anchor="w", pady=8)
        ttk.Label(arbitrage, text="현물 3종 평균수익률의 표준채 환산가 기준입니다. RP·비용 반영 실행 틱은 공란입니다.",
                  wraplength=1080).pack(anchor="w")
        ttk.Label(arbitrage, text="최근 참고 알림 (한국시간)").pack(anchor="w", padx=8, pady=(8, 0))
        arb_history.pack(fill="both", expand=True, padx=8, pady=4)
    table = ttk.Treeview(arbitrage, columns=("code", "isin", "maturity", "yield", "firm"), show="headings", height=3)
    for column, caption in zip(table["columns"], ("종목", "ISIN", "만기", "수익률 (%)", "firm")):
        table.heading(column, text=caption)
        table.column(column, width=140, anchor="center")
    for i in range(3):
        table.insert("", "end", iid=str(i))
    build_arbitrage()
    def update_arbitrage(snapshot=None, timestamp=None, ready=False, spread_value=None):
        if snapshot is None:
            contract, known, _ = front_basket(master, datetime.now(timezone.utc))
            bonds = [(*bond, None, None) for bond in known]
            result, reason = None, "Excel RTD 읽기 대기"
        else:
            contract, bonds, result, reason = snapshot
        observed = f"  ·  관찰 {timestamp.astimezone(KST):%H:%M:%S}" if timestamp and snapshot else ""
        arb_status.set(f"{contract or '3선 근월물'}  ·  {reason}{observed}")
        for i in range(3):
            values = ("",) * 5
            if i < len(bonds):
                _, code, isin, maturity, y, firm = bonds[i]
                values = (code, isin, maturity, "" if y is None else f"{y:.3f}", "" if firm is None else str(firm))
            table.item(str(i), values=values)
        price, rich, cheap = (f"{result[0]:.3f}", f"{result[1]:+.2f}", f"{result[2]:+.2f}") if result else ("", "", "")
        spread_text = "" if spread_value is None else f"{spread_value:+.2f}"
        arb_metrics.set(f"참고 환산가 {price}    매수호가 괴리 {rich} 틱    매도호가 괴리 {cheap} 틱    10−3 {spread_text} bp")
        unknown_firm = any(bond[5] is None for bond in bonds)
        basis_alerts_ready = ready and result is not None and (not unknown_firm or unknown_firm_alerts.get())
        for alert in alert_engine.evaluate(timestamp=timestamp, rich_ticks=result[1] if basis_alerts_ready else None,
                                           cheap_ticks=result[2] if basis_alerts_ready else None, spread_bp=spread_value,
                                           verified=timestamp is not None):
            qualifier = " [firm 미확인]" if alert["key"].startswith("basis_") and unknown_firm else ""
            arb_history.insert(0, f"{timestamp.astimezone(KST):%H:%M:%S}  {alert['label']}{qualifier} {alert['value']:+.2f} (기준 {alert['threshold']:+.2f})")
            if arb_history.size() > 100:
                arb_history.delete(100, "end")
            root.bell()
    if a.desk_excel:
        update_arbitrage()
        tabs.select(arbitrage)
    latest = None
    analytics_row = None
    def on_tab(_):
        if tabs.select() == str(cash):
            cash_active.set()
            update_cash(latest if state["last"] and (datetime.now(timezone.utc)-state["last"]).total_seconds() <= 4 else None)
        else:
            cash_active.clear()
        if tabs.select() == str(validation):
            update_validation(latest)
        elif tabs.select() == str(analytics):
            update_analytics(analytics_row)
    tabs.bind("<<NotebookTabChanged>>", on_tab)
    top=ttk.Frame(live,padding=10);top.pack(fill="x")
    trees={};summary={}
    for i,tenor in enumerate(("3y","10y")):
        frame=ttk.LabelFrame(top,text="3년 선물 KBFA020" if tenor=="3y" else "10년 선물 KXFA020",padding=8);frame.grid(row=0,column=i,sticky="nsew",padx=5)
        top.columnconfigure(i,weight=1)
        cols=("side","level","price","qty","count")
        tr=ttk.Treeview(frame,columns=cols,show="headings",height=10)
        for k,label,w in zip(cols,("방향","호가","가격","잔량","건수"),(65,50,100,120,100)):
            tr.heading(k,text=label);tr.column(k,width=w,anchor="e" if k!="side" else "center")
        tr.tag_configure("ask",foreground="#2563eb");tr.tag_configure("bid",foreground="#b91c1c")
        tr.pack(fill="x");trees[tenor]=tr
        summary[tenor]=tk.StringVar(value="—")
        ttk.Label(frame,textvariable=summary[tenor],wraplength=490).pack(anchor="w",pady=7)
    lower=ttk.LabelFrame(live,text="현물·선물 상대가치 관찰",padding=12);lower.pack(fill="both",expand=True,padx=12,pady=5)
    cols=("metric","value","note")
    metrics=ttk.Treeview(lower,columns=cols,show="headings",height=9)
    for k,n,w in zip(cols,("지표","관찰값","해석"),(280,180,570)):
        metrics.heading(k,text=n);metrics.column(k,width=w,anchor="w")
    metrics.pack(fill="both",expand=True)
    ttk.Label(live,text="원천 호가시각·정확한 결제월·현물 종목코드·RP 미확인",foreground="#9a3412",wraplength=1080).pack(anchor="w",padx=12,pady=6)
    def fmt(x,n=2):return "—" if x is None else f"{x:,.{n}f}"
    def show(r):
        for tenor in ("3y", "10y"):
            p = tenor + "_"
            cards[tenor].set(f"매수 {fmt(r[p+'bid1_price'])}  /  매도 {fmt(r[p+'ask1_price'])}"
                             f"   |   외인 순매수 {fmt(r[p+'foreign_net'],0)} 계약")
        cards["spread"].set(f"{fmt(r['futures_yield_spread_bp'])} bp")
        for tenor,tr in trees.items():
            for x in tr.get_children():tr.delete(x)
            for side,levels in (("ask",range(5,0,-1)),("bid",range(1,6))):
                for j in levels:
                    p=f"{tenor}_{side}{j}_"
                    tr.insert("","end",values=("매도" if side=="ask" else "매수",j,fmt(r[p+"price"]),fmt(r[p+"qty"],0),fmt(r[p+"count"],0)),tags=(side,))
            p=tenor+"_";summary[tenor].set(f"체결 {fmt(r[p+'trade_price'])}  |  잔량 OBI {fmt(r[p+'weighted_obi'],3)}  |  건수 OBI {fmt(r[p+'count_imbalance'],3)}\n외인 누적 순매수 {fmt(r[p+'foreign_net'],0)}  |  표준채 BPV {fmt(r[p+'standard_bpv_krw'],0)} 원/bp  |  호가구조 {'정상' if r[p+'book_valid'] else '미확인'}")
        for x in metrics.get_children():metrics.delete(x)
        rows=[
          ("현물 3·5·10년 (%)"," / ".join(fmt(r[f"cash_{n}y_yield_pct"],3) for n in (3,5,10)),"RTD 수익률 지표; 종목 미검증"),
          ("3s5s / 5s10s (bp)",fmt(r["cash_3s5s_bp"])+" / "+fmt(r["cash_5s10s_bp"]),"현물 커브"),
          ("3s10s (bp)",fmt(r["cash_spread_bp"]),"현물 10년 − 3년"),
          ("3s5s10s Belly (bp)",fmt(r["cash_3s5s10s_belly_bp"]),"5년 − 3/10년 명목만기 선형 보간"),
          ("선물 10년 − 3년 (bp)",fmt(r["futures_yield_spread_bp"]),"엑셀 RTD 수익률"),
          ("현물−선물 3년 / 10년 (bp)",fmt(r["3y_cash_minus_futures_yield_bp"])+" / "+fmt(r["10y_cash_minus_futures_yield_bp"]),"RP/바스켓 미조정, 차익 확정 아님"),
          ("10선 1계약당 3선 BPV 비율",fmt(r["f3_contracts_per_f10_bpv_proxy"],3),"표준채 가격 기반 관찰용 비율; 실제 바스켓 근사"),
          ("Excel 읽기 시간 (ms)",fmt(r["read_span_ms"],1),"로컬 관찰시각; 시장 원천 시각 아님"),
        ]
        for d in rows:metrics.insert("","end",values=d)
    last_book = {}
    last_basket_contract = None
    changed_books = set()
    def tick():
        nonlocal latest, analytics_row, last_basket_contract
        try:
            v=messages.get_nowait()
            if v[0]=="error":
                state["last"]=None
                last_book.clear()
                changed_books.clear()
                update_arbitrage()
                analytics_row = None
                if tabs.select() == str(analytics):
                    update_analytics(None)
                if tabs.select() == str(cash):
                    update_cash(None)
                status.set("RTD 연결 대기 / 데이터 사용 중지: "+v[1])
            else:
                row = v[1]
                observed = datetime.fromisoformat(row["timestamp_utc"])
                previous = state["last"]
                latest = row
                show(row)
                state["last"] = observed
                if previous is None or not 0 < (observed - previous).total_seconds() <= 4:
                    last_book.clear()
                    changed_books.clear()
                snapshot = v[4]
                if snapshot[0] != last_basket_contract:
                    last_basket_contract = snapshot[0]
                    last_book.pop("3y", None)
                    changed_books.discard("3y")
                unchanged = []
                for tenor, label in (("3y", "3선"), ("10y", "10선")):
                    signature = tuple(row.get(f"{tenor}_{field}") for field in BOOK_FIELDS)
                    prior = last_book.get(tenor)
                    if prior is None or prior[0] != signature:
                        last_book[tenor] = signature, state["last"]
                        if prior is not None and row[f"{tenor}_book_valid"]:
                            changed_books.add(tenor)
                    elif (state["last"] - prior[1]).total_seconds() >= UNCHANGED_SECONDS:
                        unchanged.append(label)
                        changed_books.discard(tenor)
                    if not row[f"{tenor}_book_valid"]:
                        last_book.pop(tenor, None)
                        changed_books.discard(tenor)
                if "3선" in unchanged:
                    snapshot = (*snapshot[:2], None, "3선 호가 갱신 정체 의심")
                spread_value = row["futures_yield_spread_bp"] if changed_books == {"3y", "10y"} else None
                update_arbitrage(snapshot, observed, "3y" in changed_books, spread_value)
                quality = f"{'·'.join(unchanged)} 호가 갱신 정체 의심" if unchanged else "RTD 원천시각 미확인"
                status.set(f"로컬 관찰 {state['last'].astimezone(KST):%H:%M:%S}  ·  {quality}  ·  파일 {v[2]}")
                analytics_row = row if not unchanged and all(row[f"{t}_book_valid"] for t in ("3y", "10y")) else None
                if tabs.select() == str(analytics):
                    update_analytics(analytics_row)
                if tabs.select() == str(cash):
                    update_cash(row, v[3])
        except queue.Empty:pass
        if state["last"] and (datetime.now(timezone.utc)-state["last"]).total_seconds()>4:
            status.set("로컬 관찰 지연 · 마지막 표시값 사용 중지")
            update_arbitrage()
            if analytics_row is not None:
                analytics_row = None
                if tabs.select() == str(analytics):
                    update_analytics(None)
            if tabs.select() == str(cash):
                update_cash(None)
        root.after(250,tick)
    stopped = threading.Event()
    stopped.set()
    def close():
        stop.set()
        if a.isolated_excel and not stopped.is_set():
            status.set("수집 종료 및 읽기 전용 Excel 닫는 중")
            root.after(100, close)
        else:
            root.destroy()
    root.protocol("WM_DELETE_WINDOW",close);root.after(250,tick)
    if a.auto_start:
        root.after_idle(start)
    root.mainloop()
if __name__=="__main__":main()
