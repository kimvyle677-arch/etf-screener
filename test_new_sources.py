"""
测试新数据源可用性：
1. yfinance - ETF价格历史（用于计算最大回撤）
2. 蛋卷API  - 指数估值百分位（补充创业板指/央企红利）
"""
import json
from typing import Optional
import requests
import yfinance as yf
import pandas as pd

# ═══════════════════════════════════════════════
# 1. yfinance 测试
# ═══════════════════════════════════════════════

ETF_TICKER_MAP = {
    "000300": "510300.SS",   # 沪深300 — 华泰柏瑞
    "000016": "510050.SS",   # 上证50  — 华夏
    "000905": "510500.SS",   # 中证500 — 南方
    "000852": "512100.SS",   # 中证1000 — 招商
    "000922": "515080.SS",   # 中证红利 — 华泰柏瑞
    "000510": "159338.SZ",   # 中证A500 — 南方
    "000688": "588000.SS",   # 科创50  — 华夏
    "000015": "510880.SS",   # 上证红利 — 华泰柏瑞
    "399006": "159915.SZ",   # 创业板指 — 易方达
}

def get_max_drawdown(ticker: str) -> Optional[float]:
    """最大回撤（历史最差峰谷跌幅），返回负数，如 -45.3"""
    try:
        df = yf.download(ticker, period="10y", auto_adjust=True, progress=False)
        if df.empty:
            return None
        prices = df["Close"]
        if isinstance(prices, pd.DataFrame):
            prices = prices.iloc[:, 0]
        rolling_max = prices.cummax()
        drawdown = (prices - rolling_max) / rolling_max
        return round(float(drawdown.min()) * 100, 1)
    except Exception as e:
        return None

def get_current_drawdown(ticker: str) -> Optional[float]:
    """当前回撤（当前价格距10年最高点的跌幅），返回正数，如 32.5"""
    try:
        df = yf.download(ticker, period="10y", auto_adjust=True, progress=False)
        if df.empty:
            return None
        prices = df["Close"]
        if isinstance(prices, pd.DataFrame):
            prices = prices.iloc[:, 0]
        current = float(prices.iloc[-1])
        peak    = float(prices.max())
        return round((peak - current) / peak * 100, 1) if peak > 0 else None
    except Exception as e:
        return None

print("=" * 55)
print("1. yfinance 测试")
print("=" * 55)
for code, ticker in ETF_TICKER_MAP.items():
    max_dd     = get_max_drawdown(ticker)
    current_dd = get_current_drawdown(ticker)
    status = "✅" if max_dd is not None else "❌"
    print(f"  {status} {code} ({ticker})")
    print(f"     最大回撤={max_dd}%  当前距高点={current_dd}%")

# ═══════════════════════════════════════════════
# 2. 蛋卷API 测试（两个域名都试）
# ═══════════════════════════════════════════════

_DJ_HEADERS = {
    "Referer":    "https://danjuanfunds.com",
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36",
    "Accept":     "application/json, text/plain, */*",
}

DANJUAN_URLS = [
    "https://danjuanfunds.com/djapi/index_eva/dj",
    "https://danjuanapp.com/djapi/index_eva/dj",
]

def test_danjuan(url: str) -> Optional[list]:
    try:
        resp = requests.get(url, headers=_DJ_HEADERS, timeout=15)
        if resp.status_code != 200:
            print(f"  HTTP {resp.status_code}")
            return None
        body = resp.json()
        # 探测结构
        items = None
        for key_path in [["data", "items"], ["data"], ["items"], ["result"]]:
            node = body
            try:
                for k in key_path:
                    node = node[k]
                if isinstance(node, list):
                    items = node
                    break
            except (KeyError, TypeError):
                continue
        return items
    except Exception as e:
        print(f"  异常: {e}")
        return None

# 感兴趣的指数关键词
TARGET_KEYWORDS = ["创业板", "央企红利", "红利", "沪深300", "中证500"]

print("\n" + "=" * 55)
print("2. 蛋卷API 测试")
print("=" * 55)

working_url = None
danjuan_items = None

for url in DANJUAN_URLS:
    print(f"\n  URL: {url}")
    items = test_danjuan(url)
    if items:
        print(f"  ✅ 成功，共 {len(items)} 条记录")
        print(f"  字段示例: {list(items[0].keys()) if items else '空'}")
        working_url = url
        danjuan_items = items
        break
    else:
        print(f"  ❌ 失败")

if danjuan_items:
    print("\n  --- 筛查目标指数 ---")
    for item in danjuan_items:
        name = str(item.get("name", "") or item.get("index_name", "") or "")
        if any(kw in name for kw in TARGET_KEYWORDS):
            pe     = item.get("pe")
            pe_pct = item.get("pe_percentile") or item.get("pe_pct")
            pb     = item.get("pb")
            pb_pct = item.get("pb_percentile") or item.get("pb_pct")
            roe    = item.get("roe")
            code   = item.get("index_code") or item.get("code") or item.get("id")
            print(f"  ✅ {name} | code={code} | pe={pe} | pe_pct={pe_pct} | pb={pb} | pb_pct={pb_pct} | roe={roe}")

    print("\n  --- 前3条完整数据（了解字段结构）---")
    for item in danjuan_items[:3]:
        print(f"  {json.dumps(item, ensure_ascii=False)}")
else:
    print("\n  ❌ 蛋卷API 均不可用")
