# -*- coding: utf-8 -*-
"""
레버리지 ETF 괴리율 점검 - 데이터 수집·계산

사용:
  python scripts/fetch_data.py                       # config.json 기준
  python scripts/fetch_data.py NVDA NVDL NVDU:2      # 직접 입력 (티커:배율 생략 시 배율 자동 추정)
  python scripts/fetch_data.py --demo                # 네트워크 없이 합성 데이터로 화면 확인

결과: public/data.json  (Vercel 대시보드가 이 파일을 읽음)

괴리율 정의 (1일 종가 기준)
  일간 괴리(%p)  = ETF 일간수익률 - 배율 × 기초자산 일간수익률
  기간 누적 괴리 = ETF 누적수익률 - 배율 × 기초자산 누적수익률
                 = [복리효과]  (일간리밸런싱 이론치 - 배율×기초 누적)
                 + [추적비용]  (ETF 실제 - 일간리밸런싱 이론치)
"""

import argparse
import json
import math
import sys
from datetime import datetime, timezone, timedelta
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
CONFIG = ROOT / "config.json"
OUT = ROOT / "public" / "data.json"
KST = timezone(timedelta(hours=9))

DEFAULT_MACRO = {
    "^VIX": "VIX 변동성지수",
    "^TNX": "미국 10년물 금리(%)",
    "DX-Y.NYB": "달러인덱스",
    "KRW=X": "원/달러 환율",
    "CL=F": "WTI 유가",
    "^SOX": "필라델피아 반도체",
    "^GSPC": "S&P 500",
    "^IXIC": "나스닥 종합",
}


# ---------------------------------------------------------------- 입력
def load_config(argv_tickers):
    cfg = json.loads(CONFIG.read_text(encoding="utf-8")) if CONFIG.exists() else {}
    if argv_tickers:
        cfg["underlying"] = argv_tickers[0]
        cfg["leveraged"] = argv_tickers[1:]
    if not cfg.get("underlying") or not cfg.get("leveraged"):
        sys.exit("기초자산 티커와 레버리지 티커를 1개 이상 입력하세요.")
    cfg.setdefault("window", 30)
    cfg.setdefault("macro", DEFAULT_MACRO)
    lev = []
    for item in cfg["leveraged"]:
        if ":" in str(item):
            t, m = str(item).split(":", 1)
            lev.append((t.strip().upper(), float(m)))
        else:
            lev.append((str(item).strip().upper(), None))
    cfg["underlying"] = cfg["underlying"].strip().upper()
    cfg["leveraged"] = lev
    return cfg


# ---------------------------------------------------------------- 데이터
def download_closes(tickers):
    import yfinance as yf
    data = yf.download(list(tickers), period="2y", auto_adjust=True,
                       progress=False, threads=True)
    close = data["Close"]
    if isinstance(close, pd.Series):
        close = close.to_frame(name=tickers[0])
    close.index = pd.to_datetime(close.index).tz_localize(None).normalize()
    return close


def fetch_info(ticker):
    try:
        import yfinance as yf
        return yf.Ticker(ticker).info or {}
    except Exception as e:  # noqa: BLE001
        print(f"[경고] {ticker} 정보 조회 실패: {e}")
        return {}


def demo_closes(cfg):
    """네트워크 없이 화면을 확인하기 위한 합성 데이터"""
    rng = np.random.default_rng(7)
    idx = pd.bdate_range(end=pd.Timestamp.today().normalize(), periods=500)
    r_u = rng.normal(0.0012, 0.03, len(idx))
    out = {cfg["underlying"]: 120 * np.cumprod(1 + r_u)}
    fake_lev = [2, 2, -2, 3, 1.5]
    for i, (t, m) in enumerate(cfg["leveraged"]):
        L = m if m is not None else fake_lev[i % len(fake_lev)]
        noise = rng.normal(-0.00004 * abs(L), 0.0015 * (i + 1), len(idx))
        r_e = L * r_u + noise
        out[t] = 30 * np.cumprod(1 + r_e)
    for t in cfg["macro"]:
        base = {"^VIX": 16, "^TNX": 4.2, "KRW=X": 1400, "CL=F": 70}.get(t, 100)
        out[t] = base * np.exp(np.cumsum(rng.normal(0, 0.01, len(idx))))
    return pd.DataFrame(out, index=idx)


# ---------------------------------------------------------------- 계산
def nice_multiple(beta):
    cands = [-3, -2, -1.5, -1, 1.5, 2, 3]
    return min(cands, key=lambda c: abs(c - beta))


def r(x, n=4):
    if x is None or (isinstance(x, float) and (math.isnan(x) or math.isinf(x))):
        return None
    return round(float(x), n)


def pct(x, n=3):
    return r(None if x is None else x * 100, n)


def analyze_pair(u, e, L_input, window):
    pair = pd.concat([u.rename("u"), e.rename("e")], axis=1).dropna()
    rets = pair.pct_change().dropna()
    if len(rets) < window + 5:
        return None

    est = rets.tail(60)
    beta = np.polyfit(est["u"], est["e"], 1)[0]
    corr = est["u"].corr(est["e"])
    L = L_input if L_input is not None else nice_multiple(beta)

    w = rets.tail(window).copy()
    w["target"] = L * w["u"]
    w["diff"] = w["e"] - w["target"]

    cum_u = (1 + w["u"]).prod() - 1
    cum_e = (1 + w["e"]).prod() - 1
    cum_ideal = (1 + L * w["u"]).prod() - 1
    cum_lu = L * cum_u
    sigma_ann = rets["u"].tail(60).std() * math.sqrt(252)

    summary = {
        "leverage": L,
        "leverage_source": "입력" if L_input is not None else "추정",
        "beta": r(beta, 3),
        "r2": r(corr ** 2, 3),
        "mean_diff_pp": pct(w["diff"].mean()),
        "te_pp": pct(w["diff"].std()),
        "max_abs_diff_pp": pct(w["diff"].abs().max()),
        "cum_etf_pct": pct(cum_e, 2),
        "cum_lu_pct": pct(cum_lu, 2),
        "cum_ideal_pct": pct(cum_ideal, 2),
        "gap_total_pp": pct(cum_e - cum_lu, 2),
        "gap_compounding_pp": pct(cum_ideal - cum_lu, 2),
        "gap_tracking_pp": pct(cum_e - cum_ideal, 2),
        "vol_drag_annual_pct": pct(-(L * L - L) / 2 * sigma_ann ** 2, 2),
        "warning": (None if corr ** 2 >= 0.6 else
                    "기초자산과의 설명력(R²)이 낮습니다. 상장 시장의 종가 시각이 달라(예: 해외 상장 상품) "
                    "일간 비교가 왜곡될 수 있습니다."),
    }
    daily = {d.strftime("%Y-%m-%d"): {
        "close": r(pair.loc[d, "e"], 4),
        "ret": pct(row["e"]), "target": pct(row["target"]), "diff": pct(row["diff"]),
    } for d, row in w.iterrows()}
    cum_path = {
        "dates": [d.strftime("%Y-%m-%d") for d in w.index],
        "etf": [pct(v, 2) for v in ((1 + w["e"]).cumprod() - 1)],
        "ideal": [pct(v, 2) for v in ((1 + L * w["u"]).cumprod() - 1)],
    }
    return summary, daily, cum_path


def rsi(series, n=14):
    d = series.diff()
    up = d.clip(lower=0).ewm(alpha=1 / n, adjust=False).mean()
    dn = (-d.clip(upper=0)).ewm(alpha=1 / n, adjust=False).mean()
    return 100 - 100 / (1 + up / dn)


def outlook(u, info, lev_list):
    u = u.dropna()
    last = u.iloc[-1]
    ma = {k: u.rolling(k).mean() for k in (20, 50, 200)}
    rsi14 = rsi(u).iloc[-1]
    vol20 = u.pct_change().tail(20).std() * math.sqrt(252)
    hi52, lo52 = u.tail(252).max(), u.tail(252).min()
    pos52 = (last - lo52) / (hi52 - lo52) if hi52 > lo52 else None

    signals = []
    m20, m50, m200 = (ma[k].iloc[-1] for k in (20, 50, 200))
    if last > m20 > m50:
        signals.append(("up", "단기 추세 상승: 종가 > 20일선 > 50일선"))
    elif last < m20 < m50:
        signals.append(("down", "단기 추세 하락: 종가 < 20일선 < 50일선"))
    else:
        signals.append(("flat", "단기 추세 혼조: 이동평균선 배열이 엇갈림"))
    if not math.isnan(m200):
        signals.append(("up" if last > m200 else "down",
                        f"장기 추세: 종가가 200일선 {'위' if last > m200 else '아래'}"
                        f" ({(last / m200 - 1) * 100:+.1f}%)"))
    if rsi14 >= 70:
        signals.append(("down", f"RSI {rsi14:.0f}: 과매수 구간"))
    elif rsi14 <= 30:
        signals.append(("up", f"RSI {rsi14:.0f}: 과매도 구간"))
    else:
        signals.append(("flat", f"RSI {rsi14:.0f}: 중립 구간"))
    for t, L in lev_list:
        drag = -(L * L - L) / 2 * vol20 ** 2 * 100
        if abs(drag) >= 0.05:
            signals.append(("flat", f"{t}({L:g}배): 20일 변동성 유지 시 연간 변동성 손실 약(근사) {drag:.1f}%"))

    tgt = info.get("targetMeanPrice")
    analyst = {
        "target_mean": r(tgt, 2), "target_high": r(info.get("targetHighPrice"), 2),
        "target_low": r(info.get("targetLowPrice"), 2),
        "n": info.get("numberOfAnalystOpinions"),
        "recommendation": info.get("recommendationKey"),
        "upside_pct": pct(tgt / last - 1, 1) if tgt else None,
    }
    if tgt:
        signals.append(("up" if tgt > last else "down",
                        f"애널리스트 평균 목표가 {tgt:,.2f} (현재가 대비 {analyst['upside_pct']:+.1f}%, "
                        f"{analyst['n'] or '-'}명, 의견: {analyst['recommendation'] or '-'})"))

    hist = u.tail(130)
    return {
        "price": r(last, 2), "ma20": r(m20, 2), "ma50": r(m50, 2), "ma200": r(m200, 2),
        "rsi14": r(rsi14, 1), "vol20_ann_pct": pct(vol20, 1),
        "high52": r(hi52, 2), "low52": r(lo52, 2), "pos52_pct": pct(pos52, 0) if pos52 is not None else None,
        "ret_1m_pct": pct(u.iloc[-1] / u.iloc[-22] - 1, 1) if len(u) > 22 else None,
        "ret_3m_pct": pct(u.iloc[-1] / u.iloc[-64] - 1, 1) if len(u) > 64 else None,
        "analyst": analyst,
        "signals": [{"tone": t, "text": s} for t, s in signals],
        "history": {
            "dates": [d.strftime("%Y-%m-%d") for d in hist.index],
            "close": [r(v, 2) for v in hist],
            "ma20": [r(v, 2) for v in ma[20].reindex(hist.index)],
            "ma50": [r(v, 2) for v in ma[50].reindex(hist.index)],
        },
    }


def macro_block(closes, u, macro):
    out = []
    ur = u.pct_change()
    for t, name in macro.items():
        if t not in closes.columns:
            continue
        s = closes[t].dropna()
        if len(s) < 30:
            continue
        tail = s.tail(90)
        both = pd.concat([ur, s.pct_change()], axis=1).dropna().tail(60)
        out.append({
            "ticker": t, "name": name,
            "dates": [d.strftime("%Y-%m-%d") for d in tail.index],
            "values": [r(v, 4) for v in tail],
            "last": r(s.iloc[-1], 4), "last_date": s.index[-1].strftime("%Y-%m-%d"),
            "chg_1d": r(s.iloc[-1] - s.iloc[-2], 4),
            "chg_1d_pct": pct(s.iloc[-1] / s.iloc[-2] - 1, 2),
            "corr60": r(both.iloc[:, 0].corr(both.iloc[:, 1]), 2) if len(both) > 20 else None,
        })
    return out


# ---------------------------------------------------------------- 실행
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("tickers", nargs="*", help="기초 티커, 레버리지 티커[:배율] ...")
    ap.add_argument("--demo", action="store_true", help="합성 데이터로 실행")
    args = ap.parse_args()

    cfg = load_config(args.tickers)
    U = cfg["underlying"]
    lev = cfg["leveraged"]
    window = int(cfg["window"])
    all_t = [U] + [t for t, _ in lev] + list(cfg["macro"])

    closes = demo_closes(cfg) if args.demo else download_closes(all_t)
    if U not in closes or closes[U].dropna().empty:
        sys.exit(f"기초자산 {U} 데이터를 가져오지 못했습니다.")
    u = closes[U].dropna()

    infos = {} if args.demo else {t: fetch_info(t) for t in [U] + [t for t, _ in lev]}

    etfs, daily_by, cum_by, used_lev = [], {}, {}, []
    for t, L in lev:
        if t not in closes or closes[t].dropna().empty:
            print(f"[경고] {t} 데이터 없음 - 제외")
            continue
        res = analyze_pair(u, closes[t].dropna(), L, window)
        if res is None:
            print(f"[경고] {t} 거래 기간이 짧아 제외")
            continue
        summary, daily, cum = res
        info = infos.get(t, {})
        etfs.append({"ticker": t, "name": info.get("shortName") or t, **summary})
        daily_by[t], cum_by[t] = daily, cum
        used_lev.append((t, summary["leverage"]))
    if not etfs:
        sys.exit("분석 가능한 레버리지 티커가 없습니다.")

    ur = u.pct_change()
    dates = sorted({d for dd in daily_by.values() for d in dd})[-window:]
    rows = []
    for d in dates:
        ts = pd.Timestamp(d)
        rows.append({
            "date": d,
            "u_close": r(u.get(ts), 4),
            "u_ret": pct(ur.get(ts)),
            "etfs": {t: daily_by[t].get(d) for t in daily_by},
        })
    u_cum = (1 + ur.loc[pd.to_datetime(dates)]).cumprod() - 1

    uinfo = infos.get(U, {})
    data = {
        "generated_at": datetime.now(KST).strftime("%Y-%m-%d %H:%M KST"),
        "demo": bool(args.demo),
        "window": window,
        "underlying": {"ticker": U, "name": uinfo.get("shortName") or U,
                       "currency": uinfo.get("currency") or ""},
        "etfs": etfs,
        "daily": rows,
        "cumulative": {"dates": dates, "underlying": [pct(v, 2) for v in u_cum],
                       "etfs": cum_by},
        "outlook": outlook(u, uinfo, used_lev),
        "macro": macro_block(closes, u, cfg["macro"]),
    }
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"저장: {OUT}  (기초 {U}, 레버리지 {[e['ticker'] for e in etfs]}, {len(rows)}일)")


if __name__ == "__main__":
    main()
