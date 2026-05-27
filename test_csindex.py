"""
中证指数官网 PE 接口测试
正确路径: https://www.csindex.com.cn/csindex-home/perf/indexCsiDsPe?indexCode=XXXXXX
字段: tradeDate (YYYYMMDD), peg (PE值)
"""
import requests

HEADERS = {
    "Referer": "https://www.csindex.com.cn",
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36",
    "Accept": "application/json, text/plain, */*",
}
BASE = "https://www.csindex.com.cn/csindex-home/perf/indexCsiDsPe"

INDICES = [
    ("沪深300",  "000300"),
    ("中证500",  "000905"),
    ("中证1000", "000852"),
    ("上证50",   "000016"),
    ("中证A500", "000510"),
    ("科创50",   "000688"),
    ("中证红利",  "000922"),
    ("上证红利",  "000015"),
    ("央企红利",  "000563"),
    ("创业板指",  "399006"),  # 深交所指数，预期空
]

print(f"{'指数':10} {'代码':8} {'条数':6} {'最早日期':12} {'最新日期':12} {'最新PE':8} 状态")
print("-" * 70)

results = {}
for name, code in INDICES:
    url = f"{BASE}?indexCode={code}"
    try:
        r = requests.get(url, headers=HEADERS, timeout=10)
        d = r.json()
        rows = d.get("data") or []
        if rows:
            latest = rows[-1]
            earliest = rows[0]
            pe = latest["peg"]
            print(f"{name:10} {code:8} {len(rows):6} {str(earliest['tradeDate']):12} "
                  f"{str(latest['tradeDate']):12} {pe:8.2f}  ✅")
            results[name] = {"code": code, "rows": len(rows),
                             "latest_pe": pe, "latest_date": latest["tradeDate"]}
        else:
            print(f"{name:10} {code:8} {'0':6} {'':12} {'':12} {'N/A':8}  ❌ 无数据")
            results[name] = None
    except Exception as e:
        print(f"{name:10} {code:8} {'ERR':6} {'':12} {'':12} {'N/A':8}  ❌ {e}")
        results[name] = None

print()
print("=== 结论 ===")
ok = [n for n, v in results.items() if v]
fail = [n for n, v in results.items() if not v]
print(f"可用: {ok}")
print(f"不可用: {fail}")
print()
print("=== 用近5年数据算当前PE历史百分位（演示） ===")
from datetime import date, timedelta

for name, code in [("沪深300","000300"), ("创业板指","399006"), ("中证1000","000852")]:
    if results.get(name) is None:
        print(f"{name}: 无数据，跳过")
        continue
    url = f"{BASE}?indexCode={code}"
    r = requests.get(url, headers=HEADERS, timeout=10)
    rows = r.json().get("data", [])
    # 近5年
    cutoff = (date.today() - timedelta(days=365*5)).strftime("%Y%m%d")
    hist = [float(row["peg"]) for row in rows
            if str(row["tradeDate"]).replace("-","") >= cutoff and float(row["peg"]) > 0]
    current = float(rows[-1]["peg"]) if rows else None
    if hist and current:
        pct = sum(1 for x in hist if x < current) / len(hist) * 100
        label = "🟢低估" if pct < 30 else ("🟡适中" if pct < 70 else "🔴高估")
        print(f"{name}: 当前PE={current:.2f}x，近5年{len(hist)}条，"
              f"历史百分位={pct:.1f}% {label}")
