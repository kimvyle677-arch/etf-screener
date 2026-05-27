import akshare as ak
import traceback
import requests

print("=" * 60)
print("测试1：ETF列表 fund_etf_fund_info_em")
print("=" * 60)
try:
    df = ak.fund_etf_fund_info_em()
    print(f"成功，共{len(df)}条，列名：{df.columns.tolist()}")
    print(df.head(3))
except Exception as e:
    print(f"失败：{e}")
    traceback.print_exc()

print()
print("=" * 60)
print("测试2：沪深300 PE历史 index_value_hist_funddb")
print("=" * 60)
try:
    df = ak.index_value_hist_funddb(symbol="沪深300", indicator="市盈率")
    print(f"成功，共{len(df)}条，列名：{df.columns.tolist()}")
    print(df.tail(3))
except Exception as e:
    print(f"失败：{e}")
    traceback.print_exc()

print()
print("=" * 60)
print("测试3：中证500 PE历史")
print("=" * 60)
try:
    df = ak.index_value_hist_funddb(symbol="中证500", indicator="市盈率")
    print(f"成功，共{len(df)}条")
    print(df.tail(3))
except Exception as e:
    print(f"失败：{e}")
    traceback.print_exc()

print()
print("=" * 60)
print("测试4：中证红利 PE历史")
print("=" * 60)
try:
    df = ak.index_value_hist_funddb(symbol="中证红利", indicator="市盈率")
    print(f"成功，共{len(df)}条")
    print(df.tail(3))
except Exception as e:
    print(f"失败：{e}")
    traceback.print_exc()

print()
print("=" * 60)
print("测试5：中证1000 PE历史")
print("=" * 60)
try:
    df = ak.index_value_hist_funddb(symbol="中证1000", indicator="市盈率")
    print(f"成功，共{len(df)}条")
    print(df.tail(3))
except Exception as e:
    print(f"失败：{e}")
    traceback.print_exc()

print()
print("=" * 60)
print("测试6：创业板指 PE历史")
print("=" * 60)
try:
    df = ak.index_value_hist_funddb(symbol="创业板指", indicator="市盈率")
    print(f"成功，共{len(df)}条")
    print(df.tail(3))
except Exception as e:
    print(f"失败：{e}")
    traceback.print_exc()

print()
print("=" * 60)
print("测试7：stock_index_pe_lg（全市场PE）")
print("=" * 60)
try:
    df = ak.stock_index_pe_lg()
    print(f"成功，shape={df.shape}，列名：{df.columns.tolist()}")
    print("最新几行：")
    print(df.tail(3))
    print("最早几行：")
    print(df.head(3))
except Exception as e:
    print(f"失败：{e}")
    traceback.print_exc()

print()
print("=" * 60)
print("测试8：东财push2 API（沪深300实时PE）")
print("=" * 60)
try:
    url = "https://push2.eastmoney.com/api/qt/stock/get?secid=1.000300&fields=f162,f163,f164,f167"
    resp = requests.get(url, timeout=5, headers={"User-Agent": "Mozilla/5.0"})
    data = resp.json()
    print(f"原始返回：{data}")
    d = data.get("data") or {}
    print(f"f162(PE)={d.get('f162')}  f163(PB?)={d.get('f163')}  f164={d.get('f164')}  f167(PB)={d.get('f167')}")
except Exception as e:
    print(f"失败：{e}")
    traceback.print_exc()

print()
print("=" * 60)
print("测试9：index_value_hist_funddb 可用指数列表")
print("=" * 60)
SYMBOLS_TO_TRY = [
    "上证50", "沪深300", "中证500", "中证800", "中证1000",
    "创业板指", "科创50", "中证红利", "上证红利", "央企红利",
    "中证银行", "中证医药", "中证消费",
]
for sym in SYMBOLS_TO_TRY:
    try:
        df = ak.index_value_hist_funddb(symbol=sym, indicator="市盈率")
        latest = df.iloc[-1].to_dict()
        print(f"  ✅ {sym}: {len(df)}条，最新={latest}")
    except Exception as e:
        print(f"  ❌ {sym}: {e}")
