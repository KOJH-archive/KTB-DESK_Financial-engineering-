# KTB Curve Lab — 독립 실전 연구용 (PAPER ONLY)

## P0 확장 마스터와 P1 단일 현물 헤지

개발 기준은 상위 폴더의 `KTB_Codex_Handoff_20261228.md`이다. 아래의 기존
관찰 전용 절차도 그대로 사용할 수 있다. 자동 검증은 합성 입력으로 수행했다.
실제 CheckExpert 연결, 신규 필드, 데스크 수치, 장중 롤 및 수익성 검증은 대기 상태다.

1. 확장본은 `outputs/ktb-master-p0/국채선물 호가창_확장.xlsx`에 있다. 원본과
   `국채선물 호가창_원본백업.xlsx`의 SHA-256이 같다. 기존 시트 파트, RTD 수식,
   캐시, 스타일과 RTD 의존성은 복사본에서 바이트 단위로 보존했다. 다시 만들 경우
   `python -m curve_lab.extend_master --source "국채선물 호가창.xlsx" --output "새 확장.xlsx" --backup "새 백업.xlsx"`
   명령을 사용한다. 이미 존재하는 파일은 덮어쓰지 않는다.
2. 독립적으로 확인한 공급자 필드와 실제 응답을 `BenchmarkRTD`, `BasisRTD`,
   `FuturesRTD`에 연결한다. `RTD_Registry`의 `MISSING` 행에는 승인된 `field_id`,
   `symbol_or_alias`, `unit`, `last_verified_at`을 기입하고 `VERIFIED`로 전환한다.
   `cell`은 해당 필드의 첫 데이터 행을 가리킨다. 셀 배치와 승인 정보는 함께 관리한다.
   원본 `추가RTD`의 기존 11개 수식은 관찰용이다. `quote_isin`은 실제 호가 응답 필드다.
3. `basis_baskets.json`을 복사한 검토본에서 해당 계약의 KRX 공식 결제 바스켓,
   상장일, fixing/settlement를 대조한다. 계약별 `official_source`, 시간대가 포함된
   `verified_at`, KST 날짜 `verified_through`, `tick_size`, `multiplier`를 추가한다.
   기본 마스터에는 계약별 검토 완료 표시가 없어 선물 전략 입력이 차단된다.
   [KRX 3년 상품명세](https://global.krx.co.kr/contents/GLB/02/0201/0201040501/GLB0201040501.jsp),
   [KRX 10년 상품명세](https://global.krx.co.kr/contents/GLB/02/0201/0201040503/GLB0201040503.jsp).
4. Windows Excel에서 확장본을 열고 CheckExpert 연결을 확인한다. 하나의 수집기를 실행한다.

```bat
python -m curve_lab.master_pipeline --workbook "outputs\ktb-master-p0\국채선물 호가창_확장.xlsx" --log-dir data\master_extended --master "검토한_계약_마스터.json"
```

신규 원천시각은 UTC 또는 offset이 붙은 ISO 8601 문자열이어야 한다. 호가 시각이
수집 시각보다 미래이거나 3초를 넘으면 제외한다. `FuturesRTD.session`은 확인된 개장
상태를 `OPEN`으로 정규화한다. 계약 식별자와 매핑을 두 번 연속 확인한 뒤 5호가를
전달한다. `BenchmarkRTD`는 네 지표의 원천 ISIN·호가 ISIN·참조 정보를 독립적으로 확인한다.
`BasisRTD`와 `BenchmarkRTD`에서 `quote_kind`는 `dirty`, `clean`, `yield_pct` 중 하나다.
`yield_pct`의 bid/ask는 각각 가격 bid/ask에 해당하는 수익률이다.

| 승인 단위 | 열 |
|---|---|
| `ISO8601_TZ` | `timestamp`, `reference_timestamp`, `funding_timestamp` |
| `%` | 쿠폰·RP·조달·대차·재투자 금리 |
| `fraction` | `haircut_fraction` |
| `KRW_face` | `bid_face`, `ask_face`, `borrow_face` |
| `quote_kind` | 현물 `bid`, `ask` |
| `price_pt`, `KRW_per_pt` | 선물 호가·틱, 선물 승수 |
| `contracts`, `orders` | 선물 호가 잔량, 호가 건수 |

`master_rtd_YYYYMMDD.csv`는 기존 관찰값, `master_quality.jsonl`은 수집 주기별 원본
관찰값·입력·검증 결과, `snapshots_enhanced.csv`는 Curve Lab용 선물 시계열이다.
승인한 공급자 매핑은 `rtd_registry_versions/`에 해시별로 보존한다.
검증된 현물은 `basis_hedge_cash.jsonl`, 바스켓과 RP 검사를 통과한 주기는
`basis_cash.jsonl`에도 남긴다. `snapshots_enhanced_YYYYMMDD.csv`는 기존 데스크
화면용 선물 출력이다. 연구실은 같은 cycle ID·매핑 및 계약 마스터·당시 지표물 버전을
사용한다. 동일 출력 폴더에서 수집기 중복 실행을 차단한다. 계약 마스터 변경 시
해당 버전별로 자체 로그 경로를 사용한다. XLSX의 시세 및 실제 로그는 로컬에 보관한다.
GitHub 연구 브랜치의 기존 화면은 `python dashboard.py --data-dir "확장 수집 로그 경로"`
명령으로 같은 수집 경로를 읽는다.

```bat
python -m curve_lab.dashboard --futures data\master_extended\snapshots_enhanced.csv --cash data\master_extended\basis_hedge_cash.jsonl --archive data\master_extended\benchmark_versions --master "검토한_계약_마스터.json"
```

`단일 현물 헤지` 탭은 1억원과 입력 액면(설정 기본값 50억원)을 기준으로 3선·10선
단독 정수 헤지를 비교한다. 현물 매수·매도는 선물 수량의 반대 부호로 표시한다.
잔여 BPV는 표준채 대칭 ±1bp 기준이며, 리플레이 JSON에는 KRD와 비용·펀딩 상태도
기록한다. 4개 지표곡선 또는 실제 조달 입력이 빠지면 해당 항목은 공란으로 남는다.
동시 3선·10선의 사용자 액면 최적화와 공식 결제 BPV 대조는 P1에서 남은 작업이다.

리플레이 요약은 완료 봉, 검증된 호가가 있는 봉, 후보, 모의진입, 청산을 구분한다.
`no_verified_quotes`는 검증 입력 부족이며, 이 경우 OOS 검토 대상에 포함되지 않는다.
P2 신호 조정은 해당 로그에서 기본 모형과 비용 스트레스를 비교한 뒤 진행한다.

### 작업 폴더에서 실행

`KTB_Desk_Start.bat`을 한 번 실행하면 현장검증 Excel을 별도의 읽기 전용 세션에서 열고,
통합 데스크 한 창에서 수집을 시작한다. 상단에서 3선·10선 최우선 호가와 외국인 순매수,
10−3 수익률차를 보고, 호가·상대가치, 외국인 수급, 스프레드·시차, 데이터 검증·비용 탭을
전환한다. 통합 데스크를 닫으면 이 실행기가 연 Excel 세션과 수집을 함께 종료한다.

`현물 커브 · 캐리·롤다운` 탭은 CheckExpert 3·5·10년 지표수익률과 3년–10년 직선을
보여 준다. 만기 가중 버터플라이는 `5년 − (5×3년 + 2×10년)/7`, 동일 가중 표시는
`2×5년 − 3년 − 10년`이다. 수익률 % 차이를 bp로 환산해 표시한다.
캐리는 검증 종목의 현물 매도호가와 보유 종료일까지 확인한 RP·조달 조건을 사용한다.
롤다운은 추가로 같은 결제일의 2·3·5·10년 검증 현물 호가 수익률을 잔존만기 기준으로
보간하며 외삽하지 않는다. 보유기간은 7·30·90 달력일로 비교하고, 필요한 입력이 없으면
해당 금액을 빈칸으로 둔다. 지표수익률 그래프는 실물 매매호가 입력에 사용하지 않는다.

`커브 위험 · 체결비용`에서 10선 계약 수와 방향을 선택하면 표준채 DV01 비율, 정수계약
반올림에 따른 잔여 DV01, 평행·기울기 충격 손익과 표준채 재평가 손익을 비교한다.
5단계 표시 잔량으로 진입·반대 방향 VWAP과 왕복 호가비용을 계산한다. 이 화면의
손익분기 bp는 스프레드 민감도로 비용을 나눈 1차 근사이며, 순수 선물 조합의 수수료·
패키지 비용·추가 슬리피지가 모두 있어야 비용 포함 값을 표시한다.
[CME DV01 설명](https://www.cmegroup.com/trading/interest-rates/calculating-the-dollar-value-of-a-basis-point.html),
[KRX 3년 계약 사양](https://global.krx.co.kr/contents/GLB/02/0201/0201040501/GLB0201040501.jsp),
[KRX 10년 계약 사양](https://global.krx.co.kr/contents/GLB/02/0201/0201040503/GLB0201040503.jsp).

`master_foreign_flow.bat`을 더블클릭하면 기존 수집을 유지하면서 외국인 수급 창을 별도로 연다.
새로 실행한 마스터 화면에서는 `외국인 수급` 버튼으로 같은 화면을 열 수 있다.
화면은 당일 마스터 CSV를 읽으며 가격대 분포, 5·15·30분 시간대별 증가분,
관측 증가분의 추정 명목금액대를 표시한다. `집계 CSV 저장`으로 세 집계를 내보낼 수 있다.
시간대·금액대 탭은 기본으로 양방향 막대와 순매수 점을 표시하며 `표`로 전환할 수 있다.
시간 구간은 KST 수집 시각이고, 평균가와 명목금액은 공통 선물 체결가 기반 추정치다.
최초 관측 이전 거래, 10초 초과 공백, 재연결·리셋 뒤 첫 5초 및 경계를 가로지르는 증가분을 배정하지 않는다.
호가와 수급 입력 전체가 30초 동안 동일하면 갱신 정체 의심으로 표시한다.

`master_flow_spread.bat`은 같은 로그의 `순매수 · 10−3 스프레드` 탭을 바로 연다.
3선·10선 외국인 순매수 증가분과 `10년 선물수익률 − 3년 선물수익률`을 KST 1분축에 맞춘다.
시차표는 순매수와 선물 수익률차의 분간 변화에 대한 Pearson 상관이다. `+1`은 순매수가
한 분 먼저, `-1`은 스프레드 변화가 한 분 먼저다. 연결된 구간에서만 짝을 만들고 12쌍
미만은 상관을 표시하지 않는다. 5초 초과 간격·누적치 리셋·불완전 호가와 어느 한 만기의
5호가 전체가 30초 이상 같은 구간을 제외한다. 완료 분에 최소 48초 관측이 필요하다.

파일 탐색기에서 `C:\Users\Check\Downloads\연습2\KTB_Curve_Lab_Master` 폴더를 연다.
그 폴더의 `master_rtd_start.bat`을 더블클릭하면 원본과 연결된 마스터 관찰 화면이 뜬다.
현장 검증 수집본을 보려면 Microsoft Excel에서 다음 사본을 직접 연다.

`outputs\ktb-master-p0\국채선물 호가창_확장_20261228_현장검증.xlsx`

`추가RTD` 시트에서 2·3·5·10년 수익률, 선물 ISIN·최종거래일, 호가 시각 원문을
확인할 수 있다. 5호가·1초 실시간 연결은 `Sheet1`을 확인한다. 사본을 여는 것만으로
매핑 상태나 전략 입력이 승인되지는 않는다. 원천 시각 및 firmness가 확인될 때까지
Curve Lab의 기존 전략에는 전달되지 않는다.

현재 설치된 Python 3.12 32비트 실행 파일로 관찰 로그를 추가할 때 PowerShell에서
프로젝트 폴더로 이동한 뒤 다음을 실행한다.

```powershell
Set-Location 'C:\Users\Check\Downloads\연습2\KTB_Curve_Lab_Master'
$env:PYTHONPATH = 'C:\Users\Check\AppData\Local\uv\cache\archive-v0\SSArYtBjz9Pe2PFnoJ_7G'
$env:PATH = 'C:\Users\Check\AppData\Local\uv\cache\archive-v0\ld3Uu82P5MNlXp1TFpDTn\pywin32_system32;' + $env:PATH
& 'C:\Users\Check\AppData\Roaming\uv\python\cpython-3.12-windows-x86-none\python.exe' -m curve_lab.master_pipeline --workbook 'outputs\ktb-master-p0\국채선물 호가창_확장_20261228_현장검증.xlsx' --log-dir 'data\p0_live_20261228_verified'
```

수집을 중단할 때는 PowerShell 창에서 `Ctrl+C`를 누른다. 기본 예제 설정으로
`curve_lab_start.bat`을 실행해도 Excel RTD 자동연결이나 검증된 전략이 활성화되지는 않는다.
실제 전략 재생에는 당시 승인한 계약 마스터와 비용 설정 파일이 필요하다.

백테스트 비용은 비용 포함 실행을 위해 `curve_lab/config.example.json`을 복사한
별도 JSON 설정의 `futures_roundtrip_fee_krw`, `cash_roundtrip_fee_per_eok_krw`,
`package_reserve_krw`에 실제 선물 계약 왕복 수수료, 현물 1억원당 왕복 거래비용,
거래 패키지별 명시 비용을 각각 원 단위로 입력한다. `null`은 비용이 확인되지 않았다는
뜻이며 진입과 비용 차감 성과 평가를 막는다. 실제 비용을 모르면 0을 입력하지 않는다.
`extra_slippage_ticks_per_future_side`는 선물 편도 추가 슬리피지 틱, `depth_fraction`은
가용 호가 잔량 비율, `max_book_levels`는 체결 계산에 쓸 호가 단계다. actual term RP,
haircut 조달, 공매도 대차료와 대차 잔량은 현물 펀딩 데이터로 확인하고, 실측되지 않은
값을 비용 설정에 추정 입력하지 않는다. 항목을 입력한 뒤에는 별도 파일 경로를 `--config`로
지정해 `curve_lab.cli`와 `curve_lab.walkforward`의 동일 기간 비용 시나리오를 비교한다.

2026-12-28 검증 기록. 연구 브랜치 `2490ca2`에서 기준선 127개를 실행했다.
통합 후 134개, 독립 배포본 12개가 통과했다. 두 날짜의 합성 입력으로 CLI 리플레이와
walk-forward 명령을 실행했다. 선물쌍 입력이 검증된 완료 봉은 2개였으며 청산과 OOS
선택은 0건이었다. 체크한 공급자 공개 자료는 Excel 연결 절차를 안내한다. 신규 필드 ID는
현장 승인 매핑을 기다린다. [CHECKExpert+ Excel 연결 안내](https://helpcheck.koscom.co.kr/KO/f25d6e0dfff560b6).

기존 Excel RTD 수집 절차도 지원한다. 이 폴더는 별도의
64비트 Python 환경에서 기존 1초 로그를 읽는다. 실제 데이터로 검증하기 전에는
매매 추천 또는 무위험 차익거래로 간주하지 않는다.

## 실행 (Windows)
프로젝트 루트에서 Python 3.10 이상 64비트 및 Tk 설치 후:
```bat
py -3 -m venv .curve-venv
.curve-venv\Scripts\python -m pip install -r curve_lab\requirements.txt
.curve-venv\Scripts\python -m curve_lab.dashboard
```
별도 창에서 선물 `data/snapshots_enhanced.csv` (실제 수집 경로에 맞게 선택),
현물 `data/basis_hedge_cash.jsonl`, 현재 `basis_baskets.json`, 기존
`data/benchmark_versions` 폴더를 선택한다. 설정은 `curve_lab/config.example.json`
복사 후 실제 수수료 및 보수적 미체결/슬리피지/차입 비용 유보액을 입력한 파일을 선택.
원본 RTD 필드 중 계약 코드, source timestamp, firm, 가격 및 호가 잔량은 필수.
GUI는 1초마다 새로 추가된 행만 읽으며 30초 완료 봉 단위 판단. 파일 교체/회전,
새 종목 마스터 변경 시 재시작. 로그 지연 시 표시되며 새 봉이 없으면 신호를 갱신하지
않는다. 여러 거래일을 담은 로그도 처리 가능하지만 최초 로딩은 전체 로그를 읽는다.
기본 설정 비용 null이면 관찰만, 페이퍼 진입 불가. 0은 명시적 실제 비용이 없는
연구 시나리오일 때만 사용 (비용 누락 금지).

## v1 기본 7개 독립 포트폴리오 (v2는 12개)
- 3F10F_DV01: 3년/10년 표준채 수익률, 현재 가격의 대칭 1bp BPV로 수량 산정.
- 3F10F_MINVAR: 과거 수익률 변화의 공분산/분산 beta로 최소분산 헤지
  (분산과 방향 가드, 잔여 평행 BPV 제한 유지).
- 2s3s5s_FLY / 3s5s10s_FLY: 현재 실제 잔존만기를 사용, 날개/Belly signed BPV로
  평행 및 선형 기울기 노출 0을 목표로 정수 현물 lot 최적화.
- C3_F3 / C5_F3 / C10_F10: 지표 현물 한 종목과 선물 한 종목의 BPV 중립 근사.
  실제 현물 액면 및 선물 계약 수, 방향, 잔여 리스크, 호가 비용. 5년–3선은
  커브 불일치가 남는다. 선물 만기 정산수익률과 현물 지표수익률의 상대가치이며
  만기 수렴 보장/법적 무위험 arbitrage가 아니다.

### 모형
실제 dirty mid 및 쿠폰 날짜를 이용한 로그선형 할인곡선 bootstrap(4개 지표물)
→ zero/forward 금리, fixed-decay Nelson–Siegel 설명용 level/slope/curvature
→ 최근 과거 120개 완료 봉의 금리 변화 PCA(추정된 PC1~4, 명칭 강제하지 않음).
PCA node exposure는 지표 YTM 기준 근사치이며 정확한 key-rate duration/선물
정산 바스켓의 key-rate sensitivity가 아니다. 5bp 독립 leg 스트레스, 10bp
평행·steepening·twist 및 총/순 BPV 제약 표시. 현물 coupon/settlement는 실제 마스터
및 버전 이력 기반. 4개 지표물만으로 단기곡선이나 모든 구간을 정확히 식별할 수
없어 첫 구간 forward를 상수로 둔다.

시뮬레이션: 과거 봉만으로 평균/표준편차와 AR(1) 반감기 산정. 현재 BPV/헤지 수량
고정한 스프레드의 z-score, 목표까지 거리(1차 BPV 환산), bid/ask 왕복 교차비용,
명시적 수수료 및 패키지 reserve. 목표순거리 추정값은 예상 확정수익금이 아님.
2봉 연속 같은 방향·정수수량, 1.5배 비용 문턱, 반감기 제한, 네트 BPV/스트레스,
매수매도 호가 잔량, 현물 신규공매 시 차입잔량 확인. 다음 완료 봉에서 재확인 후
가상 진입, 목표/손절/최대보유 후 다음 봉 청산; 기본 최소 2분 보유(손절 예외),
2분 cooldown. 잔량 부족 청산, 데이터 누락/롤/세션 경계는 unresolved로 별도 표시하고
해당 전략 추가 진입 차단. 미결/미해결은 청산 손익에서 제외하되 반드시 별도 집계.
같은 시각 모든 leg가 체결되었다는 낙관적인 가정과 1초 snapshot 사이 주문/체결
불확실성이 존재한다. 5호가 체결 시뮬레이션은 v2에서 추가했으며 주문 우선순위, 부분체결,
실제 RP 조달·헤어컷·증거금·결제 및 대차 수수료의 계약별 경로는 포함하지 않는다.
현물/선물이 섞인 포지션은 당일 연구만; 당일 청산이 확인되지 않으면 unresolved.

## 리플레이
```bat
.curve-venv\Scripts\python -m curve_lab.cli --futures data\snapshots_enhanced.csv --cash data\basis_hedge_cash.jsonl --archive data\benchmark_versions --config curve_lab\config.example.json --output curve_report.json
```
선물만 있어도 두 선물 전략 가능. 실데이터 정렬/시간대 유지. 과거 행을 수정하지
않고 순차적으로 처리. 완료 마지막 봉/불완전 마지막 봉 구분, future cash join 금지.
JSON 결과에서 strategy별 청산손익, 미해결, 종결 건수, 승률, 실현 drawdown, 거래
단위 bid/ask 기록 및 현재 후보. 독립 가상 포트폴리오이므로 손익을 합산하지 말 것.
실전 전 최소 여러 거래일 walk-forward replay, 거래비용 증가 스트레스, 만기 교체일,
시장 이벤트별 결과, 미해결 건 및 실제 fill 비교 필요. 본 모형의 기본값은 검증 전
연구값이며 실데이터 최적값이 아니다. 외국인 거래 주체나 전략은 호가만으로 식별 불가.

## 학술 기반
- Litterman & Scheinkman (1991), Common Factors Affecting Bond Returns.
- Diebold & Li (2006), Forecasting the Term Structure of Government Bond Yields.
- MIT Sloan 15.433 Investments, Fixed Income: Duration and Convexity.
- Duffie & Kan (1996), A Yield-Factor Model of Interest Rates (추후 affine factor 모델 참고;
  이 버전에서 해당 모형을 직접 보정한 것은 아님).

## v2.0: 반복 연구 루프 (2026-12-27)
이 버전에서는 총 12개의 독립 가상 전략을 비교한다. 기존 7개에
`3F10F_KALMAN` (과거 yield-change random-walk beta Kalman 추정),
`C2_DUAL`, `C3_DUAL`, `C5_DUAL`, `C10_DUAL` (현물 1종목에 3선·10선
정수계약 EWMA 공분산 최적화) 추가. 두 선물 계약 수가 각각 0 또는 양/음이 될 수
있다. 공분산 shrinkage, 평행·기울기 페널티 및 정수 수량 상한 포함. 이 최적화는
수익률 변화 공분산과 만기 근사 slope 기준이며 PCA 세 요인 완전 중립을 보장하지 않는다.
Kalman 상태/노이즈 파라미터도 연구값이며 실제 국내 시장 보정은 미완료.

### 위험, RP, 체결
* Zero-curve key rate risk: 현물 dirty price에 constant z-spread 보정 후 실제
  현금흐름을 4개 실제 잔존만기 pillar별 ±1bp zero rate bump로 재평가.
  실제 바스켓 RP 평가가 유효하면 개별 바스켓 model-delta hedge-face로 선물 KRD를
  매핑한다. 유효하지 않으면 5% 표준채 proxy임을 표시. KRD는 진단 정보이고
  현재 진입 제한은 별도 기존 BPV/개별 leg stress 기반이다.
* 각 선물의 정확한 계약코드 및 바스켓에 대해 실제 RTD RP·haircut·단기조달금리·
  coupon 재투자·대차 비용을 기존 basis_engine으로 평가한다. spot gap + carry
  shift = forward gap = curve mismatch + basket residual. 이론가/괴리는 확정
  차익이 아니며, intraday roundtrip의 순손익은 실제 가상 진입·청산 VWAP와
  명시적 비용으로 계산한다 (만기까지의 RP 이자를 중복 적용하지 않는다).
* `require_basket_rp_for_mixed=true` 선택 시 현선물 혼합 전략은 실제 바스켓/
  현물 term RP가 확인되지 않으면 진입 차단 (기본값 false는 독립 intraday 상대가치
  연구 허용). 별도의 실거래 자금·증거금 확인 필요.
* 호가 5단계 가격/잔량이 유효하면 수량을 순차 소진해 VWAP 산출. 없으면 L1만
  사용. `depth_fraction`은 호가별 가용 잔량 비율, `max_book_levels`는
  소진 가능 호가 수, `extra_slippage_ticks_per_future_side`는 선물 편도 추가비용.
  주문 순위, 부분체결, 실제 시장충격/동시 체결 모델은 여전히 제외.
* `adverse_imbalance_threshold` 입력 시 선물 5호가 weighted imbalance가
  해당 주문 방향에 지나치게 불리하거나 미확인일 때 후보 차단. 기본 null(관찰만).
  외국인 주문 식별 아님.
* 현물 포함 전략의 진입/청산 판단 시간 (KST)은 설정 가능.
  기본 09:00~15:10 진입, 15:25부터 청산 요청. 거래소/장외 실제 거래시간
  또는 단축장 달력으로 인증된 시간이 아닌 보수적 연구 가정.
  청산은 다음 완료 봉; 거래 중단 시 unresolved로 남는다.

### 거래일별 자동 연구 루프
```bat
.curve-venv\Scripts\python -m curve_lab.walkforward --futures data\snapshots_enhanced.csv --cash data\basis_hedge_cash.jsonl --archive data\benchmark_versions --config curve_lab\config.example.json --train-days 5 --min-trades 5 --stress-ticks 1 --stress-depth 0.5
```
과거 5개 관측 KST 날짜의 각 독립 가상 전략으로 사전 정의한 6개 진입 Z/확인봉
조합을 평가. 미결·미해결 포함, 양의 청산손익 및 최소 거래 수 충족 조건을
통과한 후보 중 청산손익-일별 drawdown 합 기준으로 선택 후 다음 날짜의
독립 장부로만 OOS 평가. 같은 선택 설정의 비용 +1tick(편도)와 가용잔량 50%
스트레스 결과를 함께 산출. 선택 없는 날짜를 기록하고 중간 결과를 미래 선택에
섞지 않는다. 연속 운용이나 미결 carryover를 재현하는 것은 아니며, unresolved
일자가 있는 OOS 전략은 검토 가능으로 표시되지 않는다. 실데이터가 없으면
수익률/최적 조합/외국인 전략 성과를 주장하지 않는다.

참고: KRX 3년 및 10년 국채선물 상품명세(현금결제);
BIS, Margin leverage and vulnerabilities in US Treasury futures (2023)
(미국 시장의 RP 및 증거금 리스크 참고, 한국 전략의 직접 증거 아님);
Stanford MS&E 444 Kalman Filtering-EM Algorithm 강의자료(재귀 상태 추정).

## 2026-12-28: 사용자 Excel 마스터 직접 연결
첨부: `국채선물 호가창.xlsx` (CheckExpert RTD, `Sheet1` 및 `추가RTD`).
이 파일을 Excel에서 먼저 열고 RTD 로그인/실시간 표시를 확인한다.
`master_rtd_start.bat`을 실행해 해당 파일을 선택하고 **1초 수집 시작**.
같은 이름의 엑셀이 중복으로 열려 있으면 정확한 경로 지정 필요.
마스터 파일은 절대 수정/저장하지 않는다. 실제 수식 매핑을 연결 시 및 30초마다
검사하고 다른 필드/심볼/시트 구조면 중단한다. GUI 및 로그는 로컬 관찰값이며
Excel 자동 갱신 또는 캐시값의 진짜 장 시각을 보장하지 않는다.
기존 `curve_lab_start.bat`은 고급 위험/백테스트용. 신규 마스터 CSV
`data/master_rtd_YYYYMMDD.csv`를 연결하면 Excel 마스터 관찰 탭을 별도로 표시한다.
이전 수집기의 기존 CSV 형식은 그대로 둔다.

| 데이터 | 3년 | 10년 |
|---|---|---|
| 매도 5단계 건수/잔량/가격 | B2:D6 | J2:L6 |
| 매수 5단계 가격/잔량/건수 | D7:F11 | L7:N11 |
| 체결가 | G2 | O2 |
| 현물 수익률 | 추가RTD!B1 | 추가RTD!B2 |
| 외국인 누적 매수/매도 | 추가RTD!B3:B4 | 추가RTD!B7:B8 |
| 선물 수익률 | 추가RTD!B6 | 추가RTD!B10 |

현물 5년 수익률: 추가RTD!B11. 신규 화면에서 현물 3s5s/5s10s/3s10s 및
명목만기 가중 3s5s10s belly, 선물 표준채 BPV 비율, 잔량 OBI 및 건수 OBI,
외국인 누적 순매수 표시. 외국인 합산 집계는 주문별 실시간 거래 주체가 아니다.
RTD의 KBFA020/KXFA020은 원본 토픽 그대로 보존하며 정확한 만기월을 추정하지 않는다.
실제 국고채 BPV, 바스켓 RP, 12개 가상 매매 전략의 검증에는 추가로 실제
종목코드/결제월/쿠폰/호가/원천시각/firm/대차/RP 등 필요.
해당 필드가 없으면 거래 전략에 관찰값을 넘기지 않는다.

직접 수집 명령 (GUI 없이):
```bat
python -m curve_lab.master_rtd --workbook "C:\path\국채선물 호가창.xlsx" --log-dir data
```
xlwings+pywin32 및 Windows Desktop Excel 필요. 별도 GUI 없이 CLI와 GUI를 동시에
같은 로그 경로로 실행하지 말 것. 서로 다른 출력 경로 사용.
