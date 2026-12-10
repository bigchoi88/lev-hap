# 레버리지 ETF 괴리율 점검 대시보드

기초자산과 그 레버리지 ETF들의 **1일 종가 기준 괴리율**을 최근 30거래일 동안 비교합니다. 기초자산의 전망 지표와 핵심 경제지표도 함께 보여줍니다.
GitHub Actions가 매 거래일 데이터를 갱신하고, Vercel이 결과를 배포합니다.

```
GitHub Actions (매일 07:20 KST)
  └ scripts/fetch_data.py → public/data.json 커밋
       └ Vercel 자동 재배포 → public/index.html 이 data.json 을 읽어 시각화
```

## 괴리율 정의

| 항목 | 계산 |
|---|---|
| 일간 괴리(%p) | ETF 일간수익률 − 배율 × 기초자산 일간수익률 |
| 추적오차 | 일간 괴리의 표준편차 |
| 총 누적 괴리 | ETF 누적수익률 − 배율 × 기초자산 누적수익률 |
| └ 복리효과 | 일간 리밸런싱 이론치 − 배율 × 기초자산 누적 (구조적으로 생기는 부분, 횡보·고변동 구간에서 음수) |
| └ 추적비용 | ETF 실제 누적 − 일간 리밸런싱 이론치 (보수·비용·운용오차) |
| 연간 변동성손실 | −(L² − L)σ²/2, 최근 60일 변동성 기준 근사 |

- 종가는 배당·분할을 반영한 수정종가입니다.
- 배율을 적지 않으면 최근 60거래일 회귀계수(β)를 가장 가까운 표준 배율(±1, 1.5, 2, 3)로 반올림해 씁니다. 직접 지정하려면 `NVDU:2`, `SQQQ:-3`처럼 적으세요.
- 이 지표는 거래소 공시 괴리율(시장가격과 NAV의 차이)과는 다릅니다.

## 처음 설정 (한 번만)

1. **GitHub에 올리기**: 새 저장소를 만들고 이 폴더 전체를 업로드합니다. `.github` 폴더도 함께 올려야 합니다.
2. **Actions 쓰기 권한**: 저장소 Settings → Actions → General → Workflow permissions에서 **Read and write permissions**를 선택합니다.
3. **첫 데이터 생성**: Actions 탭 → "괴리율 데이터 갱신" → **Run workflow** 실행. 끝나면 `public/data.json`이 실제 데이터로 바뀝니다. 업로드 직후에는 데모 데이터가 들어 있습니다.
4. **Vercel 연결**: Vercel → Add New → Project → 이 저장소를 Import하고, 설정은 그대로 둔 채 Deploy합니다. `vercel.json`에 따라 빌드 없이 `public/` 폴더만 배포됩니다.

이후에는 매 거래일 자동으로 갱신됩니다.

## 종목 바꾸기

- **방법 1 (웹에서)**: Actions → Run workflow → 기초자산(`TSLA`)과 레버리지(`TSLL,TSLT`)를 입력합니다. 입력값은 `config.json`에도 저장됩니다.
- **방법 2**: `config.json`의 `underlying`과 `leveraged`를 수정해 커밋하면 자동으로 다시 계산됩니다.

티커 표기: 미국 종목은 그대로, 코스피는 `.KS`, 코스닥은 `.KQ`를 붙입니다. 예: `069500.KS`(KODEX 200)와 `122630.KS`(KODEX 레버리지).
기초자산과 ETF가 서로 다른 시장에 상장돼 있으면(예: 미국 주식과 국내 상장 레버리지) 종가 시각이 달라 일간 괴리가 크게 나옵니다. 이런 경우 요약표에 경고가 표시됩니다.

경제지표 목록은 `config.json`의 `macro`에서 Yahoo 티커와 표시명으로 추가·삭제할 수 있습니다.

## 로컬 실행

```bash
pip install -r requirements.txt
python scripts/fetch_data.py                 # config.json 기준
python scripts/fetch_data.py NVDA NVDL NVDU  # 직접 지정
python scripts/fetch_data.py --demo          # 네트워크 없이 합성 데이터
python -m http.server -d public 8000         # http://localhost:8000
```

## 참고

- 데이터는 Yahoo Finance 비공식 API(yfinance)를 씁니다. 가끔 조회가 실패하거나 지연될 수 있습니다.
- 전망 섹션은 이동평균, RSI, 변동성, 애널리스트 목표가를 자동으로 정리한 것이며 투자 권유가 아닙니다.
- GitHub Actions의 cron은 수 분에서 수십 분 늦게 실행될 수 있습니다.
