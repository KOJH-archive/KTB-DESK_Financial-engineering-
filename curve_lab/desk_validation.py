"""Data readiness and local cost settings for the live desk window."""
from __future__ import annotations

import json
import os
from pathlib import Path
from tkinter import messagebox, ttk


COSTS = (
    ("futures_roundtrip_fee_krw", "선물 왕복 수수료", "원 / 계약"),
    ("cash_roundtrip_fee_per_eok_krw", "현물 왕복 거래비용", "원 / 액면 1억원"),
    ("package_reserve_krw", "패키지별 추가 비용", "원 / 패키지"),
    ("extra_slippage_ticks_per_future_side", "선물 추가 슬리피지", "틱 / 편도"),
)


def build(parent, log_dir):
    config = Path(__file__).with_name("config.costs.local.json")

    def open_path(path):
        try:
            os.startfile(path.resolve())
        except OSError as error:
            messagebox.showerror("파일 열기", str(error), parent=parent)

    tools = ttk.Frame(parent, padding=8)
    tools.pack(fill="x")
    ttk.Button(tools, text="수집 폴더 열기", command=lambda: open_path(Path(log_dir))).pack(side="left", padx=4)
    ttk.Button(tools, text="비용 입력 파일 열기", command=lambda: open_path(config)).pack(side="left", padx=4)

    def table(title, headers):
        frame = ttk.LabelFrame(parent, text=title, padding=8)
        frame.pack(fill="x", pady=6)
        tree = ttk.Treeview(frame, columns=tuple(range(len(headers))), show="headings", height=4)
        tree.pack(fill="x")
        for i, name in enumerate(headers):
            tree.heading(i, text=name)
            tree.column(i, width=(305, 180, 470)[i], anchor="w")
        return tree

    inputs = table("전략 입력 검증", ("검증 항목", "현재 상태", "근거"))
    costs = table("백테스트 비용", ("항목", "입력값", "단위"))
    outcome = ttk.Label(parent, padding=8, foreground="#9a3412")
    outcome.pack(anchor="w")

    def update(row=None):
        row = row or {}
        inputs.delete(*inputs.get_children())
        for label, suffix, detail in (
            ("날짜·시간대가 붙은 원천 호가시각", "book_time", "로컬 관찰 시각은 별도 기록"),
            ("확정 호가 여부", "book_firm", "호가 가격·잔량만으로 확인할 수 없음"),
            ("실제 선물 계약", "contract", "RTD 연속 심볼은 계약 식별의 참고값"),
        ):
            present = all(row.get(f"{leg}_{suffix}") for leg in ("3y", "10y"))
            inputs.insert("", "end", values=(label, "확인" if present else "미확인", detail))
        inputs.insert("", "end", values=("현물 실행 호가·조달", "별도 검증 필요", "지표 수익률은 관찰용"))
        costs.delete(*costs.get_children())
        try:
            values = json.loads(config.read_text(encoding="utf-8-sig"))
            if not isinstance(values, dict):
                raise ValueError("JSON 객체 필요")
        except (OSError, ValueError) as error:
            values = {}
            outcome.configure(text=f"비용 파일 확인 필요 · {error}")
        else:
            outcome.configure(text="비용 포함 백테스트 대기 · 이 실시간 관찰 로그의 실행 가능 호가는 미검증")
        for key, label, unit in COSTS:
            value = values.get(key)
            costs.insert("", "end", values=(label, "미입력" if value is None else str(value), unit))

    update()
    return update
