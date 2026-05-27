"""
A股ETF低估值筛选器 v3.5
PE数据来源（三层）：
1. 中证指数官网 indexCsiDsPe API（沪深300/中证500/中证1000/上证50/中证A500/科创50/中证红利/上证红利）
2. 蛋卷估值 API danjuanfunds.com/djapi/index_eva/dj（创业板指，直接返回pe_percentile）
3. 无真实数据的指数 → 该ETF不展示（宁缺毋滥）
回撤数据：yfinance 10年 ETF 代理价格，计算历史最大峰谷回撤
"""
from __future__ import annotations

import threading
from datetime import datetime, timedelta

import numpy as np
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import requests
import streamlit as st

st.set_page_config(
    page_title="A股ETF低估值筛选器",
    page_icon="📊",
    layout="wide",
    initial_sidebar_state="expanded",
)

# ═══════════════════════════════════════════════
# 常量
# ═══════════════════════════════════════════════

ISSUERS = ["华夏", "易方达", "南方", "嘉实", "博时", "广发", "工银瑞信", "建信", "招商", "汇添富"]
ISSUERS_EXTENDED = ISSUERS + ["华安", "富国", "银华", "景顺长城"]

SOURCE_COLORS = {"实时": "#22c55e", "蛋卷": "#3b82f6", "离线": "#f97316", "无数据": "#6b7280"}

# 中证指数官网 indexCsiDsPe API 代码映射
# 不在此表中的指数（创业板指/央企红利）无专属数据，走静态估算
CSINDEX_CODE_MAP: dict[str, str] = {
    "沪深300":  "000300",
    "中证500":  "000905",
    "中证1000": "000852",
    "上证50":   "000016",
    "中证A500": "000510",
    "科创50":   "000688",
    "中证红利":  "000922",
    "上证红利":  "000015",
}

# yfinance ETF代理 ticker（用于10年最大回撤计算）
INDEX_TICKER_MAP: dict[str, str] = {
    "沪深300":  "510300.SS",
    "中证500":  "510500.SS",
    "中证1000": "512100.SS",
    "上证50":   "510050.SS",
    "中证A500": "159338.SZ",
    "科创50":   "588000.SS",
    "中证红利": "515080.SS",
    "上证红利": "510880.SS",
    "创业板指": "159915.SZ",
}

_CSINDEX_HEADERS = {
    "Referer":    "https://www.csindex.com.cn",
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36",
    "Accept":     "application/json, text/plain, */*",
}

_DANJUAN_URL = "https://danjuanfunds.com/djapi/index_eva/dj"
_DANJUAN_HEADERS = {
    "Referer":    "https://danjuanfunds.com",
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36",
    "Accept":     "application/json, text/plain, */*",
}
# 蛋卷支持的指数：csindex不支持但蛋卷有数据（index_key → danjuan index_code）
DANJUAN_INDEX_CODES: dict[str, str] = {
    "创业板指": "SZ399006",
}

HIST_PE_MEAN = {
    "沪深300": 13.5, "中证500": 26.0, "中证1000": 32.0, "上证50": 12.0,
    "创业板指": 55.0, "中证红利": 9.5, "央企红利": 8.5, "上证红利": 10.0,
    "中证A500": 14.0, "科创50": 80.0,
}
HIST_PE_MIN = {
    "沪深300": 9.5, "中证500": 18.0, "中证1000": 22.0, "上证50": 8.5,
    "创业板指": 32.0, "中证红利": 7.0, "央企红利": 6.5, "上证红利": 7.5,
    "中证A500": 10.0, "科创50": 40.0,
}
HIST_PB_MEAN = {
    "沪深300": 1.5, "中证500": 2.2, "中证1000": 2.8, "上证50": 1.3,
    "创业板指": 6.0, "中证红利": 1.1, "央企红利": 1.0, "上证红利": 1.2,
    "中证A500": 1.6, "科创50": 5.5,
}
HIST_DIV_MEAN = {
    "沪深300": 2.8, "中证500": 1.2, "中证1000": 0.9, "上证50": 3.2,
    "创业板指": 0.4, "中证红利": 4.5, "央企红利": 5.0, "上证红利": 4.2,
    "中证A500": 2.5, "科创50": 0.4,
}

FALLBACK_ETF_DATA = [
    # ── 宽基 ──────────────────────────────────────────────────────────
    {"code":"510300","name":"华泰柏瑞沪深300ETF","issuer":"华泰柏瑞",
     "scale":800,"years":12,"index":"沪深300","pe":12.5,"pb":1.3,"div_yield":3.2},
    {"code":"159919","name":"嘉实沪深300ETF","issuer":"嘉实",
     "scale":450,"years":13,"index":"沪深300","pe":12.5,"pb":1.3,"div_yield":3.2},
    {"code":"510310","name":"易方达沪深300ETF","issuer":"易方达",
     "scale":200,"years":9,"index":"沪深300","pe":12.5,"pb":1.3,"div_yield":3.2},
    {"code":"510330","name":"华夏沪深300ETF","issuer":"华夏",
     "scale":200,"years":12,"index":"沪深300","pe":12.5,"pb":1.3,"div_yield":3.2},
    {"code":"510050","name":"华夏上证50ETF","issuer":"华夏",
     "scale":650,"years":20,"index":"上证50","pe":11.2,"pb":1.1,"div_yield":3.8},
    {"code":"510710","name":"博时上证50ETF","issuer":"博时",
     "scale":90,"years":15,"index":"上证50","pe":11.2,"pb":1.1,"div_yield":3.8},
    {"code":"159328","name":"华夏中证A500ETF","issuer":"华夏",
     "scale":400,"years":1,"index":"中证A500","pe":14.0,"pb":1.6,"div_yield":2.8},
    {"code":"159687","name":"嘉实中证A500ETF","issuer":"嘉实",
     "scale":300,"years":1,"index":"中证A500","pe":14.0,"pb":1.6,"div_yield":2.8},
    {"code":"159338","name":"南方中证A500ETF","issuer":"南方",
     "scale":250,"years":1,"index":"中证A500","pe":14.0,"pb":1.6,"div_yield":2.8},
    {"code":"159593","name":"易方达中证A500ETF","issuer":"易方达",
     "scale":200,"years":1,"index":"中证A500","pe":14.0,"pb":1.6,"div_yield":2.8},
    {"code":"510500","name":"南方中证500ETF","issuer":"南方",
     "scale":320,"years":11,"index":"中证500","pe":22.0,"pb":1.8,"div_yield":1.5},
    {"code":"512500","name":"华夏中证500ETF","issuer":"华夏",
     "scale":150,"years":8,"index":"中证500","pe":22.0,"pb":1.8,"div_yield":1.5},
    {"code":"512010","name":"华夏中证1000ETF","issuer":"华夏",
     "scale":85,"years":4,"index":"中证1000","pe":28.5,"pb":2.2,"div_yield":1.2},
    {"code":"159915","name":"易方达创业板ETF","issuer":"易方达",
     "scale":280,"years":13,"index":"创业板指","pe":38.0,"pb":4.5,"div_yield":0.5},
    {"code":"588000","name":"华夏科创板50ETF","issuer":"华夏",
     "scale":200,"years":4,"index":"科创50","pe":45.0,"pb":4.5,"div_yield":0.4},
    {"code":"588080","name":"易方达科创板50ETF","issuer":"易方达",
     "scale":160,"years":4,"index":"科创50","pe":45.0,"pb":4.5,"div_yield":0.4},
    # ── 红利/价值 ──────────────────────────────────────────────────────
    {"code":"515180","name":"华夏中证红利ETF","issuer":"华夏",
     "scale":120,"years":5,"index":"中证红利","pe":8.5,"pb":0.9,"div_yield":5.2},
    {"code":"159905","name":"易方达中证红利ETF","issuer":"易方达",
     "scale":95,"years":14,"index":"中证红利","pe":8.8,"pb":0.95,"div_yield":5.0},
    {"code":"517400","name":"博时红利ETF","issuer":"博时",
     "scale":55,"years":3,"index":"中证红利","pe":8.5,"pb":0.9,"div_yield":5.0},
    {"code":"159628","name":"嘉实央企红利ETF","issuer":"嘉实",
     "scale":55,"years":3,"index":"央企红利","pe":7.8,"pb":0.85,"div_yield":5.5},
    {"code":"510880","name":"华泰柏瑞红利ETF","issuer":"华泰柏瑞",
     "scale":70,"years":16,"index":"上证红利","pe":9.2,"pb":1.0,"div_yield":4.8},
    # ── 金融/地产 ──────────────────────────────────────────────────────
    {"code":"512880","name":"国泰证券ETF","issuer":"国泰",
     "scale":180,"years":9,"index":"中证全指证券","pe":18.0,"pb":1.6,"div_yield":2.1},
    {"code":"512000","name":"华夏银行ETF","issuer":"华夏",
     "scale":150,"years":8,"index":"中证银行","pe":5.5,"pb":0.55,"div_yield":5.5},
    {"code":"515000","name":"华夏中证银行ETF","issuer":"华夏",
     "scale":100,"years":5,"index":"中证银行","pe":5.5,"pb":0.55,"div_yield":5.5},
    {"code":"159931","name":"易方达中证证券ETF","issuer":"易方达",
     "scale":80,"years":6,"index":"中证证券","pe":18.5,"pb":1.7,"div_yield":2.0},
    # ── 医药/医疗 ──────────────────────────────────────────────────────
    {"code":"512120","name":"华夏医疗ETF","issuer":"华夏",
     "scale":100,"years":6,"index":"中证医疗","pe":35.0,"pb":3.5,"div_yield":0.5},
    {"code":"159929","name":"广发中证医药ETF","issuer":"广发",
     "scale":120,"years":7,"index":"中证医药","pe":30.0,"pb":3.0,"div_yield":0.6},
    # ── 科技/半导体 ────────────────────────────────────────────────────
    {"code":"512480","name":"招商科技ETF","issuer":"招商",
     "scale":90,"years":5,"index":"中证科技100","pe":40.0,"pb":4.0,"div_yield":0.3},
    {"code":"159995","name":"华夏芯片ETF","issuer":"华夏",
     "scale":300,"years":4,"index":"中证半导体","pe":50.0,"pb":4.5,"div_yield":0.2},
    {"code":"159813","name":"国联安半导体ETF","issuer":"国联安",
     "scale":80,"years":3,"index":"中证半导体","pe":50.0,"pb":4.5,"div_yield":0.2},
    # ── 消费 ──────────────────────────────────────────────────────────
    {"code":"159928","name":"华夏中证消费ETF","issuer":"华夏",
     "scale":80,"years":8,"index":"中证消费","pe":22.0,"pb":3.0,"div_yield":1.5},
    {"code":"515170","name":"华夏中证白酒ETF","issuer":"华夏",
     "scale":150,"years":4,"index":"中证白酒","pe":20.0,"pb":5.0,"div_yield":1.8},
    # ── 新能源 ────────────────────────────────────────────────────────
    {"code":"516160","name":"华夏新能源ETF","issuer":"华夏",
     "scale":60,"years":3,"index":"中证新能源","pe":22.0,"pb":2.0,"div_yield":1.2},
    {"code":"562790","name":"嘉实光伏ETF","issuer":"嘉实",
     "scale":50,"years":3,"index":"中证光伏","pe":18.0,"pb":1.8,"div_yield":1.0},
    # ── 军工 ──────────────────────────────────────────────────────────
    {"code":"512660","name":"华夏军工ETF","issuer":"华夏",
     "scale":70,"years":7,"index":"中证军工","pe":55.0,"pb":3.5,"div_yield":0.4},
    # ── 原材料 ────────────────────────────────────────────────────────
    {"code":"515220","name":"华夏煤炭ETF","issuer":"华夏",
     "scale":60,"years":4,"index":"中证煤炭","pe":10.0,"pb":1.2,"div_yield":5.0},
    {"code":"159870","name":"华夏有色金属ETF","issuer":"华夏",
     "scale":50,"years":3,"index":"中证有色金属","pe":18.0,"pb":1.8,"div_yield":2.0},
]

# 行业分类关键词（ETF名称匹配）
INDUSTRY_MAP: list[tuple[str, list[str]]] = [
    ("宽基",    ["沪深300","中证500","中证1000","上证50","创业板","A500","科创50","全A"]),
    ("红利/价值",["红利","央企","国企","价值"]),
    ("金融/地产",["银行","证券","保险","地产","金融"]),
    ("医药/医疗",["医药","医疗","生物","健康","药"]),
    ("科技/半导体",["芯片","半导体","科技","信息","电子","通信","科创"]),
    ("消费",    ["消费","食品","饮料","零售","白酒"]),
    ("新能源",  ["新能源","光伏","风电","电池","储能"]),
    ("军工",    ["军工","航天","国防"]),
    ("原材料",  ["钢铁","煤炭","有色","化工","资源"]),
]

ALL_TABS = ["全部", "宽基", "红利/价值", "科技/半导体", "消费", "医药/医疗",
            "新能源", "金融/地产", "军工", "原材料", "其他"]

_HTTP_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                  "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
}

_CHART_LAYOUT = dict(
    paper_bgcolor="rgba(0,0,0,0)",
    plot_bgcolor="rgba(0,0,0,0)",
    font=dict(color="white"),
)

# ═══════════════════════════════════════════════
# 辅助函数
# ═══════════════════════════════════════════════

def classify_etf(name: str) -> str:
    """根据ETF名称自动归类行业"""
    for category, keywords in INDUSTRY_MAP:
        if any(kw in name for kw in keywords):
            return category
    return "其他"


def find_index_key(index_name: str) -> str | None:
    """将任意指数名称匹配到内部标准键"""
    # 精确匹配优先
    for key in HIST_PE_MEAN:
        if key in index_name:
            return key
    # 宽松匹配（A500 须在通用 500 之前检查）
    if "A500" in index_name or "a500" in index_name.lower():
        return "中证A500"
    if "科创" in index_name and "50" in index_name:
        return "科创50"
    if "300" in index_name and "沪深" in index_name:
        return "沪深300"
    if "1000" in index_name:
        return "中证1000"
    if "500" in index_name:
        return "中证500"
    if "50" in index_name and "上证" in index_name:
        return "上证50"
    if "创业" in index_name:
        return "创业板指"
    if "红利" in index_name:
        if "央企" in index_name:
            return "央企红利"
        if "上证" in index_name:
            return "上证红利"
        return "中证红利"
    return None


# ═══════════════════════════════════════════════
# 数据层
# ═══════════════════════════════════════════════

@st.cache_data(ttl=86400)
def _fetch_csindex_pe(index_key: str) -> tuple:
    """
    中证官网 indexCsiDsPe API：获取指定指数的历史PE序列。
    返回 (dates_list, values_list, error_str_or_None)
    dates 为 pd.Timestamp，values 为 float，升序排列。
    TTL=24h（每天只拉一次）。
    """
    code = CSINDEX_CODE_MAP.get(index_key)
    if not code:
        return [], [], f"{index_key} 无中证代码映射"

    url = f"https://www.csindex.com.cn/csindex-home/perf/indexCsiDsPe?indexCode={code}"
    try:
        resp = requests.get(url, headers=_CSINDEX_HEADERS, timeout=12)
        data = resp.json()
        if data.get("code") != "200":
            return [], [], f"API返回非200: {data.get('msg')}"
        rows = data.get("data") or []
        if not rows:
            return [], [], "API返回空数据"

        dates, values = [], []
        for row in rows:
            raw_date = str(row.get("tradeDate", "")).replace("-", "")
            pe = row.get("peg")
            if len(raw_date) == 8 and pe and float(pe) > 0:
                dates.append(pd.Timestamp(raw_date))
                values.append(float(pe))

        if not dates:
            return [], [], "解析后无有效数据"

        # 确保升序
        pairs = sorted(zip(dates, values), key=lambda x: x[0])
        return [p[0] for p in pairs], [p[1] for p in pairs], None

    except Exception as e:
        return [], [], str(e)


@st.cache_data(ttl=86400)
def _fetch_price_drawdown(index_key: str) -> float | None:
    """10年最大回撤（绝对值），via yfinance ETF代理"""
    ticker = INDEX_TICKER_MAP.get(index_key)
    if not ticker:
        return None
    try:
        import yfinance as yf
        df = yf.download(ticker, period="10y", auto_adjust=True, progress=False)
        if df.empty:
            return None
        prices = df["Close"]
        if hasattr(prices, "columns"):       # MultiIndex guard (newer yfinance)
            prices = prices.iloc[:, 0]
        rolling_max = prices.cummax()
        dd = (prices - rolling_max) / rolling_max
        return round(abs(float(dd.min())) * 100, 1)
    except Exception:
        return None


@st.cache_data(ttl=86400)
def _fetch_danjuan_data() -> dict:
    """蛋卷估值API，返回 {index_code: record} 字典，pe_percentile 为 0-1 小数"""
    try:
        resp = requests.get(_DANJUAN_URL, headers=_DANJUAN_HEADERS, timeout=12)
        body = resp.json()
        items = (body.get("data") or {}).get("items") or body.get("data") or []
        if not isinstance(items, list):
            return {}
        return {item["index_code"]: item for item in items if item.get("index_code")}
    except Exception:
        return {}


def get_index_pe_series(index_name: str) -> tuple:
    """
    返回 (dates, values, source, note)，日期升序，values[-1]=最新值。
    - 有中证代码映射的指数：调用中证官网API，source="实时"
    - 无映射（创业板指/央企红利）：返回空，由 enrich_valuation 走静态估算
    """
    key = find_index_key(index_name)
    if key is None:
        return [], [], "无数据", "未匹配到已知指数"

    if key not in CSINDEX_CODE_MAP:
        return [], [], "无数据", f"{key} 无专属历史PE（中证官网不支持），改用静态估算"

    dates, values, err = _fetch_csindex_pe(key)
    if err:
        return [], [], "无数据", f"中证API失败：{err}"

    # 截取近10年（含2015牛市/2018调整/2022熊市，基准更均衡）
    cutoff = pd.Timestamp(datetime.today() - timedelta(days=365 * 10))
    pairs = [(d, v) for d, v in zip(dates, values) if d >= cutoff]
    if len(pairs) < 100:
        # 数据太少（如A500只有1.5年）：用全量数据，加注释
        pairs = list(zip(dates, values))
        note = f"历史数据不足10年（共{len(pairs)}条），百分位仅供参考"
    else:
        note = None

    d_out = [p[0] for p in pairs]
    v_out = [p[1] for p in pairs]
    return d_out, v_out, "实时", note


# ═══════════════════════════════════════════════
# 百分位计算
# ═══════════════════════════════════════════════

def calc_percentile(current: float, series: list) -> float:
    """计算当前值在历史序列中的百分位（高于多少%历史值）"""
    arr = [x for x in series if x and x > 0]
    if not arr:
        return 50.0
    return round(sum(1 for x in arr if x < current) / len(arr) * 100, 1)


def _pe_percentile_static(pe: float | None, index_key: str | None) -> float | None:
    """非宽基指数PE百分位静态估算：基于历史均值/最低值线性插值"""
    if pe is None or pe <= 0 or index_key is None:
        return None
    mean = HIST_PE_MEAN.get(index_key)
    min_v = HIST_PE_MIN.get(index_key)
    if mean is None or min_v is None:
        return None
    max_v = mean * 2.8
    if pe <= min_v:  return 5.0
    if pe >= max_v:  return 95.0
    if pe <= mean:   return round((pe - min_v) / (mean - min_v) * 50, 1)
    return round(50 + (pe - mean) / (max_v - mean) * 45, 1)


def _pb_percentile_static(pb: float, index_key: str | None) -> float:
    mean_pb = HIST_PB_MEAN.get(index_key, 1.5) if index_key else 1.5
    min_pb  = mean_pb * 0.6
    max_pb  = mean_pb * 2.0
    if pb <= min_pb:  return 5.0
    if pb >= max_pb:  return 95.0
    if pb <= mean_pb: return round((pb - min_pb) / (mean_pb - min_pb) * 50, 1)
    return round(50 + (pb - mean_pb) / (max_pb - mean_pb) * 45, 1)


# ─── 综合评分（参考TSS四阶段理论）────────────────

def calc_composite_score(pe_pct, drawdown_pct, div_yield) -> float | None:
    """
    综合评分 0-10：PE分位(0-5) + 最大回撤(0-3) + 股息率(0-2)
    PE分位用幂函数非线性放大，极低PE奖励更多；阈值参考TSS 7.5分主升浪线
    """
    if pe_pct is None:
        return None
    pe_norm   = max(0.0, (100.0 - float(pe_pct))) / 100.0
    pe_score  = 5.0 * (pe_norm ** 1.3)                          # 0-5，非线性
    dd_score  = 3.0 * min(float(drawdown_pct or 0), 60.0) / 60.0  # 0-3
    div_score = 2.0 * min(float(div_yield or 0), 5.0) / 5.0       # 0-2
    return round(min(pe_score + dd_score + div_score, 10.0), 1)


def phase_from_score(score) -> tuple[str, str]:
    """四阶段标签（label, hex_color）"""
    if score is None:
        return "–", "#6b7280"
    if score >= 7.5: return "🔥 主升浪候选", "#dc2626"
    if score >= 5.5: return "🎯 布局时机",   "#22c55e"
    if score >= 3.5: return "👁 持仓观察",   "#f59e0b"
    return             "⚠️ 谨慎回避",        "#6b7280"


# ═══════════════════════════════════════════════
# 数据管道
# ═══════════════════════════════════════════════

def apply_filters(records: list[dict], min_scale: float, min_years: float,
                  broad_only: bool, allow_industry: bool,
                  issuers_set: set[str]) -> list[dict]:
    broad_kws = ["沪深300","中证500","中证1000","上证50","上证180",
                 "红利","央企","国企","科创50","创业板","A500","300","500","1000"]
    filtered = []
    for r in records:
        # 发行人过滤
        if not any(iss in r["issuer"] for iss in issuers_set):
            continue
        # 行业ETF开关
        cat = classify_etf(r["name"])
        is_broad = cat in ("宽基", "红利/价值")
        if broad_only and not is_broad:
            continue
        if not allow_industry and not is_broad:
            continue
        # 规模和年限门槛（行业ETF宽松）
        scale_thr = 20 if (allow_industry and not is_broad) else min_scale
        years_thr = 2  if (allow_industry and not is_broad) else min_years
        if r["scale"] < scale_thr:
            continue
        if r["years"] < years_thr:
            continue
        r["_category"] = cat
        filtered.append(r)
    return filtered


def enrich_valuation(record: dict, hist_pe_map: dict,
                     drawdown_map: dict | None = None,
                     danjuan_map: dict | None = None) -> dict:
    """
    PE数据策略（三层）：
    1. csindex实时：沪深300/中证500/中证1000/上证50/中证A500/科创50/中证红利/上证红利
    2. 蛋卷实时：创业板指（pe_percentile直接使用，×100转为百分制）
    3. 无数据：display_source="离线"，调用方负责过滤不展示
    """
    r = dict(record)
    index = r.get("index", "")
    index_key = find_index_key(index)

    # ── PE历史序列（只有宽基代理指数才有实时数据）──
    hist_entry = hist_pe_map.get(index_key, ([], [], "无数据", None)) if index_key else ([], [], "无数据", None)
    dates, series, hist_source, hist_note = hist_entry
    r["pe_hist_note"] = hist_note
    r["pe_hist_source"] = hist_source

    if series and hist_source == "实时":
        # 层1：csindex实时路径
        valid_time = [x for x in series if x and x > 0]
        valid_sorted = sorted(valid_time)
        pe = valid_time[-1]
        r["pe"] = pe
        r["pe_source"] = "实时"
        r["pe_pct"] = calc_percentile(pe, valid_sorted)
        r["pe_mean"] = round(float(np.mean(valid_sorted)), 2)
        r["pe_min"]  = round(float(np.min(valid_sorted)), 2)
        r["pe_series_dates"]  = dates
        r["pe_series_values"] = valid_time
        r["display_source"] = "实时"
        r["use_pb_proxy"] = False
        r["proxy_pct"] = r["pe_pct"]

    elif danjuan_map and index_key in danjuan_map:
        # 层2：蛋卷实时路径（pe_percentile 是 0-1 小数）
        dj  = danjuan_map[index_key]
        pe  = float(dj["pe"])  if dj.get("pe")  else None
        dj_pe_pct = float(dj["pe_percentile"]) if dj.get("pe_percentile") else None
        r["pe"] = pe
        r["pe_source"] = "蛋卷"
        r["pe_pct"] = round(dj_pe_pct * 100, 1) if dj_pe_pct is not None else None
        r["pe_mean"] = HIST_PE_MEAN.get(index_key, 15.0) if index_key else 15.0
        r["pe_min"]  = HIST_PE_MIN.get(index_key, 10.0)  if index_key else 10.0
        r["pe_series_dates"]  = []
        r["pe_series_values"] = []
        r["display_source"]  = "蛋卷"
        r["pe_hist_source"]  = "蛋卷"
        r["pe_hist_note"]    = "PE百分位来源：蛋卷估值，无历史走势图"
        if pe and pe > 0 and r["pe_pct"] is not None:
            r["use_pb_proxy"] = False
            r["proxy_pct"] = r["pe_pct"]
        else:
            r["use_pb_proxy"] = True
            r["proxy_pct"] = None
        # 覆盖 pb / div_yield（蛋卷数据更准）
        if dj.get("pb") and float(dj["pb"]) > 0:
            r["pb"] = float(dj["pb"])
        if dj.get("yeild") and float(dj["yeild"]) > 0:
            r["div_yield"] = round(float(dj["yeild"]) * 100, 2)

    else:
        # 层3：无真实数据 → 离线标记（调用方过滤）
        pe = r.get("pe")
        r["pe"] = pe
        r["pe_source"] = "离线"
        r["pe_pct"] = _pe_percentile_static(pe, index_key)
        r["pe_mean"] = HIST_PE_MEAN.get(index_key, 15.0) if index_key else 15.0
        r["pe_min"]  = HIST_PE_MIN.get(index_key, 10.0)  if index_key else 10.0
        r["pe_series_dates"]  = []
        r["pe_series_values"] = []
        r["display_source"] = "离线"
        if r["pe_pct"] is not None:
            r["use_pb_proxy"] = False
            r["proxy_pct"] = r["pe_pct"]
        else:
            r["use_pb_proxy"] = True
            r["proxy_pct"] = None

    pe_eff = r["pe"]
    r["pe_vs_mean_pct"] = round((pe_eff - r["pe_mean"]) / r["pe_mean"] * 100, 1) if (pe_eff and r["pe_mean"]) else 0.0
    r["pe_vs_min_pct"]  = round((pe_eff - r["pe_min"])  / r["pe_min"]  * 100, 1) if (pe_eff and r["pe_min"])  else 0.0

    # ── PB ──
    pb = r.get("pb") or (HIST_PB_MEAN.get(index_key, 1.2) if index_key else 1.2)
    r["pb"] = pb
    r["pb_pct"] = _pb_percentile_static(pb, index_key)

    if r.get("use_pb_proxy"):
        r["proxy_pct"] = r["pb_pct"]

    # ── 股息率 ──
    div = r.get("div_yield") or (HIST_DIV_MEAN.get(index_key, 2.0) if index_key else 2.0)
    r["div_yield"] = div
    r["div_yield_mean"] = HIST_DIV_MEAN.get(index_key, 2.0) if index_key else 2.0

    # ── 估值状态 ──
    pct = r["proxy_pct"]
    if pct is None:
        r["valuation_status"] = "无PE数据"
        r["status_color"] = "gray"
    elif pct < 30:
        r["valuation_status"] = "低估"
        r["status_color"] = "green"
    elif pct < 70:
        r["valuation_status"] = "适中"
        r["status_color"] = "orange"
    else:
        r["valuation_status"] = "高估"
        r["status_color"] = "red"

    r["drawdown_pct"]    = (drawdown_map.get(index_key) if (drawdown_map and index_key) else None)
    r["composite_score"] = calc_composite_score(r.get("proxy_pct"), r["drawdown_pct"], r.get("div_yield"))
    r["phase_label"], r["phase_color"] = phase_from_score(r["composite_score"])
    return r


# ═══════════════════════════════════════════════
# UI组件
# ═══════════════════════════════════════════════

def source_badge(source: str) -> str:
    color = SOURCE_COLORS.get(source, "#6b7280")
    labels = {"实时": "实时", "蛋卷": "蛋卷", "东财": "东财", "离线": "离线", "无数据": "无数据"}
    label = labels.get(source, source)
    return (f'<span style="background:{color};color:white;padding:1px 8px;'
            f'border-radius:10px;font-size:0.72em;font-weight:700">{label}</span>')


def status_badge(status: str) -> str:
    colors = {"低估": "#22c55e", "适中": "#f97316", "高估": "#ef4444", "无PE数据": "#6b7280"}
    c = colors.get(status, "#6b7280")
    return (f'<span style="background:{c};color:white;padding:2px 10px;'
            f'border-radius:12px;font-size:0.8em;font-weight:700">{status}</span>')


def percentile_bar(label: str, value: float, pct: float, unit: str = "x", note: str = None):
    color = "#22c55e" if pct < 30 else ("#f97316" if pct < 70 else "#ef4444")
    note_html = f'<span style="color:#9ca3af;font-size:0.72em"> ⚠️{note}</span>' if note else ""
    st.markdown(f"""
    <div style="margin-bottom:8px">
      <div style="display:flex;justify-content:space-between;margin-bottom:2px">
        <span style="font-weight:600">{label}{note_html}</span>
        <span>{value:.1f}{unit}&nbsp;<span style="color:{color};font-size:0.85em">
        历史{pct:.0f}%分位</span></span>
      </div>
      <div style="background:#e5e7eb;border-radius:4px;height:6px">
        <div style="background:{color};width:{min(pct,100):.0f}%;height:6px;border-radius:4px"></div>
      </div>
    </div>""", unsafe_allow_html=True)


def score_badge(r: dict) -> str:
    """综合评分 + 四阶段标签（空心边框风格，区别于实心的 status_badge）"""
    score = r.get("composite_score")
    label, color = phase_from_score(score)
    score_str = f"{score:.1f}" if score is not None else "–"
    return (
        f'<span style="border:1.5px solid {color};color:{color};padding:1px 9px;'
        f'border-radius:12px;font-size:0.78em;font-weight:700">'
        f'{label}&nbsp;{score_str}分</span>'
    )


def drawdown_bar(value: float):
    """蓝色进度条：距10年最高点的价格回撤"""
    st.markdown(f"""
    <div style="margin-bottom:8px">
      <div style="display:flex;justify-content:space-between;margin-bottom:2px">
        <span style="font-weight:600">10年最大回撤</span>
        <span style="color:#3b82f6;font-size:0.85em">↓{value:.1f}%</span>
      </div>
      <div style="background:#e5e7eb;border-radius:4px;height:6px">
        <div style="background:#3b82f6;width:{min(value,100):.0f}%;height:6px;border-radius:4px"></div>
      </div>
    </div>""", unsafe_allow_html=True)


# ═══════════════════════════════════════════════
# 卡片内折叠图表
# ═══════════════════════════════════════════════

def render_valuation_charts(r: dict, key_prefix: str = ""):
    """估值分析图表组合"""
    pct = r.get("proxy_pct")
    use_pb = r.get("use_pb_proxy", False)
    pe = r.get("pe")

    if pct is None:
        st.info("⚠️ 暂无历史PE/PB数据，无法生成估值图表。请刷新数据重试。")
        return

    if use_pb:
        st.caption("⚠️ 该指数暂无历史PE数据，以下图表基于 **PB历史百分位** 代替PE分位判断。")

    dates  = r.get("pe_series_dates", [])
    values = r.get("pe_series_values", [])

    c1, c2 = st.columns([2, 1])

    # ── PE/PB 走势图 ──────────────────────────────
    with c1:
        if dates and len(dates) == len(values) and len(dates) > 10:
            cutoff_5yr = pd.Timestamp(datetime.today() - timedelta(days=365 * 5))
            pairs = [(d, v) for d, v in zip(dates, values)
                     if pd.Timestamp(d) >= cutoff_5yr and v > 0]
            if not pairs:
                pairs = list(zip(dates[-1250:], values[-1250:]))

            d_x = [p[0] for p in pairs]
            d_y = [p[1] for p in pairs]
            pct30_val = sorted(values)[max(0, int(len(values) * 0.30) - 1)]

            fig = go.Figure()
            fig.add_trace(go.Scatter(
                x=d_x + d_x[::-1],
                y=[pct30_val] * len(d_x) + [0.0] * len(d_x),
                fill="toself", fillcolor="rgba(34,197,94,0.12)",
                line=dict(color="rgba(0,0,0,0)"),
                showlegend=False, hoverinfo="skip",
            ))
            metric_label = "PB" if use_pb else "PE"
            fig.add_trace(go.Scatter(
                x=d_x, y=d_y, mode="lines",
                name=f"历史{metric_label}",
                line=dict(color="#60a5fa", width=1.5),
                hovertemplate="%{x|%Y-%m-%d}<br>" + metric_label + ": %{y:.1f}x<extra></extra>",
            ))
            if pe:
                fig.add_hline(y=pe, line_dash="dash", line_color="#ef4444", line_width=1.5,
                              annotation_text=f" 当前 {pe:.1f}x",
                              annotation_font_color="#ef4444", annotation_font_size=11)
            fig.add_hline(y=pct30_val, line_color="#22c55e", line_width=0.8,
                          annotation_text=f" 低估线 {pct30_val:.1f}x",
                          annotation_font_color="#22c55e", annotation_font_size=10)
            fig.update_layout(
                **_CHART_LAYOUT,
                title=dict(text=f"{metric_label}历史走势（近5年）",
                           font=dict(color="white", size=13)),
                height=300,
                margin=dict(l=50, r=90, t=50, b=30),
                showlegend=False,
                xaxis=dict(gridcolor="rgba(255,255,255,0.08)"),
                yaxis=dict(gridcolor="rgba(255,255,255,0.08)", title=f"{metric_label} (x)"),
            )
            st.plotly_chart(fig, use_container_width=True, key=f"val_trend_{key_prefix}")
        else:
            st.info("历史数据加载中，请刷新页面。")

    # ── 仪表盘 ──────────────────────────────────
    with c2:
        bar_color = "#22c55e" if pct < 30 else ("#f97316" if pct < 70 else "#ef4444")
        fig_g = go.Figure(go.Indicator(
            mode="gauge+number",
            value=pct,
            number={"suffix": "%", "font": {"size": 22, "color": "white"}},
            gauge={
                "axis": {"range": [0, 100], "tickwidth": 1,
                         "tickcolor": "rgba(255,255,255,0.4)"},
                "bar": {"color": bar_color, "thickness": 0.3},
                "bgcolor": "rgba(0,0,0,0)", "borderwidth": 0,
                "steps": [
                    {"range": [0, 30],  "color": "rgba(34,197,94,0.2)"},
                    {"range": [30, 70], "color": "rgba(249,115,22,0.2)"},
                    {"range": [70, 100],"color": "rgba(239,68,68,0.2)"},
                ],
            },
            title={"text": "历史分位", "font": {"color": "white", "size": 13}},
        ))
        fig_g.update_layout(**_CHART_LAYOUT, height=200,
                            margin=dict(l=20, r=20, t=50, b=10))
        st.plotly_chart(fig_g, use_container_width=True, key=f"val_gauge_{key_prefix}")

    # ── 关键数据卡片 ─────────────────────────────
    m1, m2, m3 = st.columns(3)
    pe_mean = r.get("pe_mean", pe or 15)
    pe_vs_mean = r.get("pe_vs_mean_pct", 0)
    pe_vs_min  = r.get("pe_vs_min_pct", 0)
    div  = r.get("div_yield", 0)
    div_m = r.get("div_yield_mean", 0)
    pe_str = f"{pe:.1f}x" if pe else "N/A"
    m1.metric("PE vs 历史均值", pe_str,
              delta=f"{pe_vs_mean:+.1f}% (均值{pe_mean:.1f}x)",
              delta_color="inverse")
    m2.metric("当前股息率", f"{div:.1f}%",
              delta=f"均值 {div_m:.1f}%", delta_color="normal")
    m3.metric("距历史最低PE", f"+{pe_vs_min:.1f}%",
              help="当前PE比历史最低PE高多少，越小越接近历史底部")

    if r.get("pe_hist_note"):
        st.caption(f"⚠️ {r['pe_hist_note']}")


def render_safety_charts(r: dict, all_records: list, key_prefix: str = ""):
    """安全性评估图表组合"""
    scale  = r.get("scale", 0)
    issuer = r.get("issuer", "")
    years  = r.get("years", 0)
    index  = r.get("index", "")

    top5 = {"华夏", "易方达", "南方", "嘉实", "博时"}
    top10 = set(ISSUERS)
    idx_key = find_index_key(index) or ""

    scale_s  = 100 if scale>=200 else (80 if scale>=100 else 60 if scale>=50 else 40)
    issuer_s = 100 if issuer in top5 else (80 if issuer in top10 else 60)
    years_s  = 100 if years>=10 else (80 if years>=5 else 60 if years>=3 else 40)
    liq_s    = 100 if scale>=300 else (80 if scale>=100 else 70 if scale>=50 else 60)
    idx_s    = 100 if idx_key in ("沪深300","上证50") else (
               90 if idx_key in ("中证A500","中证500") else 70)

    scores = [scale_s, issuer_s, years_s, liq_s, idx_s]
    cats   = ["规模安全","发行人信用","成立年限","流动性","指数知名度"]
    grade  = "AA" if sum(scores)/5>=90 else ("A" if sum(scores)/5>=75 else "B")

    c1, c2 = st.columns([1, 2])

    with c1:
        theta  = cats + [cats[0]]
        r_vals = scores + [scores[0]]
        fig_r  = go.Figure()
        fig_r.add_trace(go.Scatterpolar(
            r=[60]*6, theta=theta, mode="lines",
            line=dict(color="rgba(239,68,68,0.6)", dash="dash", width=1.5),
            name="警戒线(60)", fill="none"))
        fig_r.add_trace(go.Scatterpolar(
            r=r_vals, theta=theta, fill="toself",
            fillcolor="rgba(34,197,94,0.22)",
            line=dict(color="#22c55e", width=2),
            name="安全评分"))
        fig_r.update_layout(
            **_CHART_LAYOUT,
            polar=dict(
                radialaxis=dict(visible=True, range=[0,100],
                                tickcolor="rgba(255,255,255,0.35)",
                                gridcolor="rgba(255,255,255,0.12)"),
                angularaxis=dict(tickcolor="white",
                                 gridcolor="rgba(255,255,255,0.12)"),
                bgcolor="rgba(0,0,0,0)"),
            showlegend=True,
            legend=dict(orientation="h", y=-0.18, font=dict(size=10)),
            height=250, margin=dict(l=30, r=30, t=20, b=50))
        st.plotly_chart(fig_r, use_container_width=True, key=f"safety_radar_{key_prefix}")

    with c2:
        peers = sorted(
            [(rec["name"][:14], rec["scale"], rec["code"] == r["code"])
             for rec in all_records
             if (find_index_key(rec.get("index","")) or "") == idx_key
             and rec.get("scale", 0) > 0],
            key=lambda x: x[1])
        if peers:
            fig_b = go.Figure(go.Bar(
                x=[p[1] for p in peers], y=[p[0] for p in peers],
                orientation="h",
                marker=dict(color=["#f97316" if p[2] else "#4b5563" for p in peers]),
                text=[f"{p[1]:.0f}亿" for p in peers],
                textposition="outside", textfont=dict(color="white")))
            fig_b.update_layout(
                **_CHART_LAYOUT,
                title=dict(text="同类ETF规模对比", font=dict(color="white")),
                height=max(180, len(peers)*38),
                margin=dict(l=10, r=80, t=45, b=20),
                xaxis=dict(title="规模（亿元）", gridcolor="rgba(255,255,255,0.08)"),
                yaxis=dict(gridcolor="rgba(255,255,255,0.08)"))
            st.plotly_chart(fig_b, use_container_width=True, key=f"safety_bar_{key_prefix}")
        else:
            st.info("无同指数ETF数据可对比。")

    def badge(icon, lbl, val, ok=True):
        c = "#22c55e" if ok else "#f97316"
        return (f'<span style="display:inline-block;background:{c};color:white;'
                f'padding:4px 14px;border-radius:20px;font-size:0.82em;'
                f'font-weight:600;margin:3px 4px">{icon} {lbl}：{val}</span>')

    st.markdown(
        badge("🟢","规模",f"{scale:.0f}亿", scale>=100)
        + badge("🟢","发行人",issuer, issuer in top10)
        + badge("🟢","年限",f"{years:.0f}年", years>=5)
        + badge("🟢" if grade=="AA" else "🟡","综合评级",grade, grade=="AA"),
        unsafe_allow_html=True)


# ═══════════════════════════════════════════════
# ETF卡片
# ═══════════════════════════════════════════════

def render_etf_card(r: dict, all_records: list, tab_name: str = "全部"):
    col1, col2 = st.columns([3, 1])
    with col1:
        st.markdown(
            f"### {r['name']} "
            f"<span style='color:#6b7280;font-size:0.85em'>{r['code']}</span> "
            f"{status_badge(r['valuation_status'])} {score_badge(r)}",
            unsafe_allow_html=True)
        st.caption(
            f"发行人：{r['issuer']} | 规模：{r['scale']:.0f}亿 | "
            f"成立：{r['years']:.1f}年 | 跟踪：{r['index']} | 行业：{r.get('_category','')}")
    with col2:
        disp_src = r.get("display_source", "离线")
        st.markdown(
            f"<div style='text-align:right;margin-top:8px'>{source_badge(disp_src)}</div>",
            unsafe_allow_html=True)

    drawdown = r.get("drawdown_pct")
    _cols = st.columns(4) if drawdown is not None else st.columns(3)
    c1, c2, c3 = _cols[0], _cols[1], _cols[2]

    with c1:
        pct = r.get("proxy_pct")
        if pct is not None:
            label = "PE (TTM)" if not r.get("use_pb_proxy") else "PB（PE代理）"
            val = r.get("pe") or r.get("pb") or 0
            percentile_bar(label, val, pct,
                           note="PB代理" if r.get("use_pb_proxy") else None)
        else:
            pe_v = r.get("pe") or r.get("pb")
            st.markdown(
                f"**PE (TTM)：** {f'{pe_v:.1f}x' if pe_v else 'N/A'}<br>"
                f"<span style='color:#9ca3af;font-size:0.8em'>暂无历史数据</span>",
                unsafe_allow_html=True)
    with c2:
        percentile_bar("PB", r["pb"], r["pb_pct"])
    with c3:
        st.metric("股息率", f"{r['div_yield']:.1f}%",
                  delta=f"vs均值{r['div_yield_mean']:.1f}%", delta_color="normal")
    if drawdown is not None:
        with _cols[3]:
            drawdown_bar(drawdown)

    _kp = f"{r['code']}_{tab_name}"
    with st.expander("📈 为什么说它处于历史低位？"):
        render_valuation_charts(r, key_prefix=_kp)
    with st.expander("🛡️ 为什么不担心退市/清盘？"):
        render_safety_charts(r, all_records, key_prefix=_kp)

    st.divider()


# ═══════════════════════════════════════════════
# 比较图表
# ═══════════════════════════════════════════════

def render_score_chart(records: list[dict]):
    """综合评分排名柱状图，带四阶段分界线"""
    recs = sorted(
        [r for r in records if r.get("composite_score") is not None],
        key=lambda x: -(x["composite_score"] or 0)
    )
    if not recs:
        st.info("无综合评分数据。")
        return
    names  = [r["name"][:12] + "…" if len(r["name"]) > 12 else r["name"] for r in recs]
    scores = [r["composite_score"] for r in recs]
    colors = [r.get("phase_color", "#6b7280") for r in recs]

    fig = go.Figure(go.Bar(
        x=names, y=scores,
        marker_color=colors,
        text=[f"{s:.1f}" for s in scores],
        textposition="outside",
    ))
    for y, label, c in [
        (7.5, "主升浪候选 7.5", "#dc2626"),
        (5.5, "布局时机 5.5",   "#22c55e"),
        (3.5, "持仓观察 3.5",   "#f59e0b"),
    ]:
        fig.add_hline(y=y, line_dash="dash", line_color=c, line_width=1.2,
                      annotation_text=label, annotation_position="right",
                      annotation_font_color=c, annotation_font_size=11)
    fig.update_layout(
        **_CHART_LAYOUT,
        title="综合评分排名（PE分位↑ + 最大回撤↑ + 股息率↑，满分10分）",
        yaxis=dict(range=[0, 11.5], title="综合评分（分）",
                   gridcolor="rgba(255,255,255,0.08)"),
        xaxis=dict(gridcolor="rgba(255,255,255,0.08)"),
        xaxis_tickangle=-30, height=440,
        margin=dict(t=80, b=80, r=130),
    )
    st.plotly_chart(fig, use_container_width=True, key="score_chart")

    # 评分说明
    st.caption(
        "**评分构成**：PE历史百分位（0-5分，越低越高，非线性）"
        " + 10年最大回撤（0-3分，跌幅越大弹性越强）"
        " + 股息率（0-2分，≥5%满分）"
    )


def render_comparison_chart(records: list[dict]):
    recs = [r for r in records if r.get("proxy_pct") is not None]
    if not recs:
        st.info("无有效PE/PB数据可展示对比图。")
        return
    names   = [r["name"][:12] + "…" if len(r["name"]) > 12 else r["name"] for r in recs]
    pe_pcts = [r["proxy_pct"] for r in recs]
    pb_pcts = [r["pb_pct"] for r in recs]
    colors  = {"低估":"#22c55e","适中":"#f97316","高估":"#ef4444"}.get
    marker_colors = [colors(r["valuation_status"], "#6b7280") for r in recs]

    fig = go.Figure()
    fig.add_trace(go.Bar(name="PE历史百分位(%)", x=names, y=pe_pcts,
                         marker_color=marker_colors,
                         text=[f"{v:.0f}%" for v in pe_pcts], textposition="outside"))
    fig.add_trace(go.Bar(name="PB历史百分位(%)", x=names, y=pb_pcts,
                         marker_color=marker_colors, opacity=0.5,
                         text=[f"{v:.0f}%" for v in pb_pcts], textposition="outside"))
    fig.add_hline(y=30, line_dash="dash", line_color="green",
                  annotation_text="低估线30%", annotation_position="right")
    fig.add_hline(y=70, line_dash="dash", line_color="red",
                  annotation_text="高估线70%", annotation_position="right")
    fig.update_layout(**_CHART_LAYOUT, title="各ETF估值百分位横向对比",
                      barmode="group", yaxis=dict(range=[0,115], title="历史百分位(%)"),
                      xaxis_tickangle=-30, height=420,
                      legend=dict(orientation="h", yanchor="bottom", y=1.02),
                      margin=dict(t=80, b=60))
    st.plotly_chart(fig, use_container_width=True, key="comparison_bar_chart")


def render_scatter_chart(records: list[dict]):
    recs = [r for r in records if r.get("proxy_pct") is not None]
    if len(recs) < 2:
        return
    df = pd.DataFrame({
        "名称":    [r["name"] for r in recs],
        "PE历史百分位": [r["proxy_pct"] for r in recs],
        "股息率(%)": [r["div_yield"] for r in recs],
        "规模(亿)":  [r["scale"] for r in recs],
        "估值状态":  [r["valuation_status"] for r in recs],
    })
    fig = px.scatter(df, x="PE历史百分位", y="股息率(%)", size="规模(亿)",
                     color="估值状态", hover_name="名称",
                     color_discrete_map={"低估":"#22c55e","适中":"#f97316","高估":"#ef4444"},
                     title="PE历史百分位 vs 股息率（气泡大小=规模）")
    fig.add_vline(x=30, line_dash="dash", line_color="green")
    fig.add_vline(x=70, line_dash="dash", line_color="red")
    fig.update_layout(**_CHART_LAYOUT, height=380)
    st.plotly_chart(fig, use_container_width=True, key="scatter_chart")


def render_treemap(records: list[dict]):
    """估值地图：方块大小=规模，颜色=PE百分位"""
    recs = [r for r in records if r.get("scale", 0) > 0]
    if not recs:
        st.info("无数据可展示。")
        return
    df = pd.DataFrame({
        "名称":    [r["name"] for r in recs],
        "行业":    [r.get("_category","其他") for r in recs],
        "规模":    [max(r["scale"], 1) for r in recs],
        "PE百分位": [r.get("proxy_pct", 50) or 50 for r in recs],
        "PE":      [r.get("pe") or 0 for r in recs],
        "股息率":  [r.get("div_yield", 0) for r in recs],
        "估值状态":[r.get("valuation_status","") for r in recs],
    })
    df["颜色值"] = df["PE百分位"]
    fig = px.treemap(
        df, path=["行业","名称"], values="规模",
        color="颜色值",
        color_continuous_scale=[(0,"#22c55e"),(0.3,"#22c55e"),
                                 (0.3,"#f97316"),(0.7,"#f97316"),
                                 (0.7,"#ef4444"),(1,"#ef4444")],
        range_color=[0, 100],
        color_continuous_midpoint=50,
        custom_data=["PE","PE百分位","规模","股息率","估值状态"],
        title="估值地图（方块大小=规模，颜色=PE历史百分位）",
    )
    fig.update_traces(
        hovertemplate=(
            "<b>%{label}</b><br>"
            "PE: %{customdata[0]:.1f}x<br>"
            "PE百分位: %{customdata[1]:.0f}%<br>"
            "规模: %{customdata[2]:.0f}亿<br>"
            "股息率: %{customdata[3]:.1f}%<br>"
            "状态: %{customdata[4]}<extra></extra>"
        ),
        textfont=dict(size=11),
    )
    fig.update_layout(**_CHART_LAYOUT, height=500,
                      coloraxis_colorbar=dict(
                          title="PE分位%",
                          tickvals=[0,30,70,100],
                          ticktext=["0%","30%低估","70%","100%"]))
    st.plotly_chart(fig, use_container_width=True, key="treemap_chart")


def render_category_summary(records: list[dict]):
    """分类统计摘要行"""
    total = len(records)
    low   = sum(1 for r in records if r["valuation_status"] == "低估")
    mid   = sum(1 for r in records if r["valuation_status"] == "适中")
    high  = sum(1 for r in records if r["valuation_status"] == "高估")
    nope  = sum(1 for r in records if r["valuation_status"] == "无PE数据")
    valid_pcts = [r["proxy_pct"] for r in records if r.get("proxy_pct") is not None]
    avg_pct = round(sum(valid_pcts)/len(valid_pcts), 1) if valid_pcts else None
    avg_div = round(sum(r["div_yield"] for r in records)/total, 1) if total else 0

    cols = st.columns([1,1,1,1,2,2])
    cols[0].metric("ETF数量", total)
    cols[1].metric("🟢 低估", low)
    cols[2].metric("🟡 适中", mid)
    cols[3].metric("🔴 高估", high)
    cols[4].metric("平均PE分位", f"{avg_pct:.0f}%" if avg_pct else "N/A")
    cols[5].metric("平均股息率", f"{avg_div:.1f}%")
    if nope:
        st.caption(f"另有 {nope} 只ETF暂无PE/PB历史数据，不计入分位统计。")


def render_highlights(records: list[dict]):
    """今日看点：综合评分Top3 + 深度回撤Top3"""
    with_score = [r for r in records if r.get("composite_score") is not None]
    if not with_score:
        return

    top3_score    = sorted(with_score, key=lambda x: -(x["composite_score"] or 0))[:3]
    with_drawdown = [r for r in records if r.get("drawdown_pct") is not None]
    top3_drawdown = sorted(with_drawdown, key=lambda x: -x["drawdown_pct"])[:3]

    st.subheader("🔍 今日看点")
    col_l, col_r = st.columns(2)

    def _item(rank, name, main_line, main_color, sub_line, border):
        return (
            f'<div style="padding:10px 14px;margin:4px 0;border-left:3px solid {border};'
            f'background:rgba(255,255,255,0.04);border-radius:6px">'
            f'<div style="font-weight:600;font-size:0.95em">#{rank} {name[:16]}</div>'
            f'<div style="color:{main_color};font-size:0.88em;margin-top:2px">{main_line}</div>'
            f'<div style="color:#9ca3af;font-size:0.78em">{sub_line}</div>'
            f'</div>'
        )

    with col_l:
        st.markdown("**🏆 综合评分 Top3**（PE分位 + 回撤 + 股息率）")
        parts = []
        for i, r in enumerate(top3_score, 1):
            score = r["composite_score"]
            label, color = phase_from_score(score)
            pct = r.get("proxy_pct")
            pct_str = f"PE分位{pct:.0f}%  " if pct is not None else ""
            parts.append(_item(i, r["name"],
                               f"{label}  {score:.1f}分", color,
                               f"{pct_str}{r['index']} · {r['issuer']}", color))
        st.markdown("".join(parts), unsafe_allow_html=True)

    with col_r:
        if top3_drawdown:
            st.markdown("**📉 深度回撤 Top3**（10年最大跌幅，历史弹性最强）")
            parts = []
            for i, r in enumerate(top3_drawdown, 1):
                dd    = r["drawdown_pct"]
                score = r.get("composite_score")
                sub   = f"评分{score:.1f}分  ·  " if score is not None else ""
                parts.append(_item(i, r["name"],
                                   f"↓ {dd:.0f}%  历史最大回撤", "#3b82f6",
                                   f"{sub}{r['index']} · {r['issuer']}", "#3b82f6"))
            st.markdown("".join(parts), unsafe_allow_html=True)
        else:
            st.markdown("**📉 回撤数据**")
            st.caption("价格历史加载中，刷新页面后可查看。")

    st.divider()


# ═══════════════════════════════════════════════
# 主程序
# ═══════════════════════════════════════════════

def main():
    # ── 标题行 ───────────────────────────────────
    hc, tc = st.columns([4, 1])
    with hc:
        st.title("📊 A股ETF低估值筛选器")
        st.caption("聚焦头部基金公司的宽基与红利ETF，寻找历史低估值机会")
    with tc:
        st.markdown(
            f"<div style='text-align:right;color:#6b7280;font-size:0.8em;margin-top:20px'>"
            f"🕐 最后更新<br><b>{datetime.now().strftime('%Y-%m-%d %H:%M')}</b></div>",
            unsafe_allow_html=True)

    # ── 侧边栏 ───────────────────────────────────
    with st.sidebar:
        st.header("⚙️ 筛选条件")
        min_scale     = st.slider("规模下限（亿元）", 10, 500, 50, step=10)
        min_years     = st.slider("成立年限下限（年）", 1, 10, 1, step=1)
        max_pe_pct    = st.slider("PE历史百分位上限（%）", 10, 90, 70, step=5)
        only_low      = st.checkbox("只看低估（PE百分位 < 30%）", value=False)
        show_all_iss  = st.checkbox("不限发行人（含非国家队）", value=False)
        include_ind   = st.checkbox("包含行业ETF（规模≥20亿，成立≥2年）", value=False)
        st.divider()
        if st.button("🔄 刷新数据", help="清除缓存重新拉取PE/价格历史（约15秒）"):
            st.cache_data.clear()
            st.rerun()
        diag_expander = st.expander("🔍 数据诊断", expanded=False)

    # ── 数据加载 ─────────────────────────────────
    issuers_set = set(ISSUERS_EXTENDED) if show_all_iss else set(ISSUERS)
    raw_records = [
        {**item, "pe_source": "离线", "scale_source": "离线"}
        for item in FALLBACK_ETF_DATA
    ]
    filtered = apply_filters(
        raw_records, min_scale=min_scale, min_years=min_years,
        broad_only=False, allow_industry=include_ind,
        issuers_set=issuers_set,
    )

    # 收集需要PE历史的指数键
    unique_keys: set[str] = set()
    for r in filtered:
        k = find_index_key(r.get("index", ""))
        if k:
            unique_keys.add(k)

    hist_pe_map:  dict[str, tuple]       = {}
    drawdown_map: dict[str, float | None] = {}
    with st.spinner("正在加载市场数据（PE历史 + 价格回撤）…"):
        for k in unique_keys:
            hist_pe_map[k]  = get_index_pe_series(k)
            drawdown_map[k] = _fetch_price_drawdown(k)

    # 蛋卷API：为csindex不支持的指数补充pe_percentile
    danjuan_raw = _fetch_danjuan_data()
    danjuan_map = {
        key: danjuan_raw[code]
        for key, code in DANJUAN_INDEX_CODES.items()
        if code in danjuan_raw
    }

    enriched = [enrich_valuation(r, hist_pe_map, drawdown_map, danjuan_map) for r in filtered]
    # 只展示有真实数据（实时/蛋卷）的ETF，宁缺毋滥
    enriched = [r for r in enriched if r.get("display_source") != "离线"]

    # ── 数据来源状态提示 ─────────────────────────
    has_live = any(src == "实时" for _, _, src, _ in hist_pe_map.values())
    if not has_live:
        st.error("🔴 **无法连接中证指数官网**，PE历史数据获取失败。请检查网络或点击「🔄 刷新数据」。")
    if not danjuan_raw:
        st.warning("⚠️ 蛋卷API不可用，创业板指ETF暂不展示。")

    # ── 图例 ────────────────────────────────────
    legend_html = " &nbsp; ".join(
        f'{source_badge(s)} <span style="font-size:0.8em">{d}</span>'
        for s, d in [
            ("实时", "中证指数官网实时PE"),
            ("蛋卷", "蛋卷估值API（pe_percentile）"),
        ]
    )
    st.markdown(f"<div style='margin-bottom:8px'>{legend_html}</div>",
                unsafe_allow_html=True)

    render_highlights(enriched)

    # ── 二次过滤 ─────────────────────────────────
    def passes_filter(r):
        pct = r.get("proxy_pct")
        if pct is not None and pct > max_pe_pct:
            return False
        if only_low and r["valuation_status"] != "低估":
            return False
        return True

    display_records = [r for r in enriched if passes_filter(r)]
    display_records.sort(key=lambda x: (
        x.get("composite_score") is None,
        -(x.get("composite_score") or 0)
    ))

    # ── 统计摘要 ─────────────────────────────────
    total      = len(enriched)
    low_n      = sum(1 for r in enriched if r["valuation_status"] == "低估")
    mid_n      = sum(1 for r in enriched if r["valuation_status"] == "适中")
    high_n     = sum(1 for r in enriched if r["valuation_status"] == "高估")
    danjuan_n  = sum(1 for r in enriched if r.get("display_source") == "蛋卷")

    mc = st.columns(6)
    mc[0].metric("有效ETF（实时数据）", total, help="已过滤无真实数据的ETF")
    mc[1].metric("🟢 低估", low_n,  help="PE历史百分位 < 30%")
    mc[2].metric("🟡 适中", mid_n)
    mc[3].metric("🔴 高估", high_n)
    mc[4].metric("当前展示", len(display_records))
    mc[5].metric("蛋卷来源", danjuan_n, help="创业板指等csindex不支持的指数由蛋卷API提供")

    # ── 异常检测：不同指数的实时ETF PE值完全相同（说明共用了错误序列）──
    live_recs = [r for r in enriched if r.get("display_source") == "实时" and r.get("pe")]
    if live_recs:
        distinct_idx = {find_index_key(r.get("index", "")) for r in live_recs}
        live_pes = [round(r["pe"], 1) for r in live_recs]
        if len(distinct_idx) > 1 and len(set(live_pes)) == 1:
            st.error(
                f"⚠️ **数据异常**：{len(distinct_idx)} 个不同指数的实时PE完全相同"
                f"（均为 {live_pes[0]}x），请点击「🔄 刷新数据」重试。"
            )

    # ── 数据诊断面板（侧边栏）────────────────────
    with diag_expander:
        diag_rows = []
        for r in enriched:
            diag_rows.append({
                "名称": r["name"][:14],
                "PE值": f"{r.get('pe'):.1f}x" if r.get("pe") else "N/A",
                "PE百分位": f"{r.get('proxy_pct'):.0f}%" if r.get("proxy_pct") is not None else "N/A",
                "来源": r.get("display_source","?"),
                "状态": r.get("valuation_status","?"),
            })
        if diag_rows:
            st.dataframe(pd.DataFrame(diag_rows), hide_index=True, height=300)

    st.divider()

    # ── Tab视图 ──────────────────────────────────
    tabs = st.tabs(ALL_TABS)

    def _tab_records(cat: str) -> list[dict]:
        if cat == "全部":
            return display_records
        return [r for r in display_records if r.get("_category","") == cat]

    for tab_obj, tab_name in zip(tabs, ALL_TABS):
        with tab_obj:
            tab_recs = _tab_records(tab_name)

            if tab_name == "全部" and not tab_recs:
                st.info("没有满足当前筛选条件的ETF，请调整侧边栏参数。")
                continue

            if tab_name != "全部":
                render_category_summary(tab_recs)
                st.divider()

            if tab_name == "全部":
                # 全部Tab：下方加比较图表 + 估值地图
                for r in tab_recs:
                    render_etf_card(r, enriched, tab_name=tab_name)

                if tab_recs:
                    st.subheader("📊 横向对比分析")
                    t1, t2, t3, t4 = st.tabs(["综合评分排名", "PE/PB分位对比", "分位 vs 股息率", "估值地图"])
                    with t1:
                        render_score_chart(tab_recs)
                    with t2:
                        render_comparison_chart(tab_recs)
                    with t3:
                        render_scatter_chart(tab_recs)
                    with t4:
                        render_treemap(enriched)
            else:
                if not tab_recs:
                    st.info(f"当前筛选条件下无「{tab_name}」类ETF。")
                else:
                    for r in tab_recs:
                        render_etf_card(r, enriched, tab_name=tab_name)

    # ── 页脚 ─────────────────────────────────────
    st.divider()
    st.caption(
        "⚠️ 本工具仅供学习研究，不构成投资建议。"
        " | v3.5 综合评分（TSS四阶段）+ 数据源：中证官网 + 蛋卷API | 回撤：yfinance"
        f" | 渲染时间：{datetime.now().strftime('%H:%M:%S')}"
    )


if __name__ == "__main__":
    main()
