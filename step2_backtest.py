import os
import sys
import glob
import platform
import pandas as pd
import numpy as np
import matplotlib.pyplot as plt
import matplotlib.dates as mdates

# ================= 统一路径配置 =================
DATA_ROOT = "./data"
OUTPUT_DIR = "./backtest_outputs"
# ================================================

# 全市场 77 个商品品种规格字典：{代码: (中文名称, 每手乘数, 建议活跃最低门槛)}
SYMBOL_SPECS = {
    # 1. 上期所 (SHFE)
    "RB": ("螺纹钢 (RB)", 10, 20000),
    "HC": ("热轧卷板 (HC)", 10, 10000),
    "WR": ("线材 (WR)", 10, 1000),
    "SS": ("不锈钢 (SS)", 5, 5000),
    "AL": ("沪铝 (AL)", 5, 5000),
    "AO": ("氧化铝 (AO)", 20, 5000),
    "AD": ("铸造铝合金 (AD)", 10, 1000),
    "CU": ("沪铜 (CU)", 5, 5000),
    "ZN": ("沪锌 (ZN)", 5, 5000),
    "PB": ("沪铅 (PB)", 5, 3000),
    "NI": ("沪镍 (NI)", 1, 5000),
    "SN": ("沪锡 (SN)", 1, 3000),
    "AU": ("沪金 (AU)", 1000, 3000),
    "AG": ("沪银 (AG)", 15, 10000),
    "FU": ("燃料油 (FU)", 10, 10000),
    "BU": ("石油沥青 (BU)", 10, 10000),
    "RU": ("天然橡胶 (RU)", 10, 5000),
    "BR": ("丁二烯橡胶 (BR)", 5, 3000),
    "SP": ("纸浆 (SP)", 10, 5000),
    "OP": ("胶版印刷纸 (OP)", 10, 1000),

    # 2. 上海能源中心 (INE)
    "SC": ("原油 (SC)", 1000, 3000),
    "LU": ("低硫燃料油 (LU)", 10, 5000),
    "NR": ("20号胶 (NR)", 10, 3000),
    "BC": ("国际铜 (BC)", 5, 1000),
    "EC": ("集运欧线 (EC)", 50, 2000),

    # 3. 郑商所 (CZCE)
    "TA": ("PTA (TA)", 5, 15000),
    "MA": ("甲醇 (MA)", 10, 15000),
    "FG": ("玻璃 (FG)", 20, 10000),
    "SA": ("纯碱 (SA)", 20, 10000),
    "SH": ("烧碱 (SH)", 30, 5000),
    "PX": ("对二甲苯 (PX)", 5, 3000),
    "PR": ("瓶片 (PR)", 15, 3000),
    "PF": ("短纤 (PF)", 5, 5000),
    "PL": ("丙烯 (PL)", 20, 1000),
    "UR": ("尿素 (UR)", 20, 5000),
    "SF": ("硅铁 (SF)", 5, 5000),
    "SM": ("锰硅 (SM)", 5, 5000),
    "SR": ("白糖 (SR)", 10, 10000),
    "CF": ("棉花 (CF)", 5, 10000),
    "CY": ("棉纱 (CY)", 5, 1000),
    "AP": ("苹果 (AP)", 10, 5000),
    "CJ": ("红枣 (CJ)", 5, 3000),
    "PK": ("花生 (PK)", 5, 5000),
    "OI": ("菜籽油 (OI)", 10, 10000),
    "RM": ("菜粕 (RM)", 10, 10000),
    "RS": ("油菜籽 (RS)", 10, 500),

    # 4. 广期所 (GFEX)
    "SI": ("工业硅 (SI)", 5, 5000),
    "LC": ("碳酸锂 (LC)", 1, 5000),
    "PS": ("多晶硅 (PS)", 3, 2000),
    "PT": ("铂 (PT)", 1000, 500),
    "PD": ("钯 (PD)", 1000, 500),

    # 5. 大商所 (DCE)
    "I":  ("铁矿石 (I)", 100, 5000),
    "J":  ("焦炭 (J)", 100, 3000),
    "JM": ("焦煤 (JM)", 60, 5000),
    "A":  ("豆一 (A)", 10, 5000),
    "B":  ("豆二 (B)", 10, 3000),
    "M":  ("豆粕 (M)", 10, 20000),
    "Y":  ("豆油 (Y)", 10, 10000),
    "P":  ("棕榈油 (P)", 10, 10000),
    "C":  ("玉米 (C)", 10, 20000),
    "CS": ("玉米淀粉 (CS)", 10, 5000),
    "JD": ("鸡蛋 (JD)", 10, 5000),
    "LH": ("生猪 (LH)", 16, 3000),
    "RR": ("粳米 (RR)", 10, 1000),
    "L":  ("塑料 (L)", 5, 10000),
    "V":  ("PVC (V)", 5, 10000),
    "PP": ("聚丙烯 (PP)", 5, 10000),
    "EG": ("乙二醇 (EG)", 10, 10000),
    "EB": ("苯乙烯 (EB)", 5, 5000),
    "PG": ("液化石油气 (PG)", 20, 3000),
    "BZ": ("纯苯 (BZ)", 10, 1000),
    "FB": ("纤维板 (FB)", 10, 500),
    "LG": ("原木 (LG)", 90, 2000),
}

# 全局固定策略参数
STRATEGY_MODE = "discount_long"   # 贴水做多模式
CLOSE_THRESHOLD = 0.00            # 贴水彻底消失 (>=0%) 平仓
MARGIN_RATE = 0.15                # 保证金比例 (15%)
LOTS = 1                          # 每次交易手数

if platform.system() == "Darwin":
    plt.rcParams["font.sans-serif"] = ["PingFang SC", "STHeiti", "Arial Unicode MS"]
else:
    plt.rcParams["font.sans-serif"] = ["SimHei", "Microsoft YaHei"]
plt.rcParams["axes.unicode_minus"] = False


def normalize_symbol(raw_sym):
    s = raw_sym.strip().upper()
    return "V" if s == "PVC" else s


def get_data_filepath(code):
    return os.path.join(DATA_ROOT, f"futures_data_{code}", f"{code}_ALL_HISTORY.csv")


def get_backtest_params():
    """支持命令行传参或交互式输入，自动检测 ./data/ 下已准备好的品种"""
    if len(sys.argv) >= 2:
        code = normalize_symbol(sys.argv[1])
        thresh = abs(float(sys.argv[2])) if len(sys.argv) >= 3 else 0.10
        roll_days = int(sys.argv[3]) if len(sys.argv) >= 4 else 5

        if code in SYMBOL_SPECS:
            name, mult, min_hold = SYMBOL_SPECS[code]
        else:
            name, mult, min_hold = f"{code} ({code})", 10, 5000

        return code, name, get_data_filepath(code), mult, min_hold, thresh, roll_days

    local_files = sorted(glob.glob(os.path.join(DATA_ROOT, "futures_data_*", "*_ALL_HISTORY.csv")))
    available_codes = []
    for fp in local_files:
        fname = os.path.basename(fp)
        c = fname.replace("_ALL_HISTORY.csv", "").upper()
        available_codes.append((c, fp))

    print("=" * 84)
    print("【商品期货跨期升贴水单品种回测引擎 (兼容持仓量/成交量双模式)】")
    print("快捷用法：python step2_backtest.py <品种代码> [开仓阈值如0.10] [挪仓天数如5]")
    print("-" * 84)
    if available_codes:
        print(f"检测到 {os.path.abspath(DATA_ROOT)}/ 下已就绪的品种 ({len(available_codes)} 个)：")
        cols = 2
        rows = (len(available_codes) + cols - 1) // cols
        for r in range(rows):
            row_parts = []
            for col_i in range(cols):
                idx = r + col_i * rows
                if idx < len(available_codes):
                    c, _ = available_codes[idx]
                    cname, mult, mhold = SYMBOL_SPECS.get(c, (c, 10, 5000))
                    cell = f"  {c:<4}-> {cname:<14} | 乘数:{mult:<4} | 门槛:{mhold}"
                    row_parts.append(f"{cell:<40}")
            print(" | ".join(row_parts))
    else:
        print(f"⚠️ {os.path.abspath(DATA_ROOT)}/ 下未检测到数据文件，请先运行 step1 或 convert_zhongjin.py。")
    print("=" * 84)

    while True:
        raw_code = input("\n请输入要回测的品种代码 (如 I / CJ / RB / AL，直接回车退出): ").strip()
        if not raw_code:
            print("未输入品种代码，程序已退出。")
            sys.exit(0)
        code = normalize_symbol(raw_code)
        if code.isalpha():
            break
        print("⚠️ 品种代码应为纯英文字母，请重新输入。")

    data_file = get_data_filepath(code)
    if code in SYMBOL_SPECS:
        name, mult, min_hold = SYMBOL_SPECS[code]
        print(f"已自动匹配参数：{name} | 每手乘数={mult} | 活跃门槛={min_hold}")
    else:
        name = f"{code} ({code})"
        m_in = input("未内置该品种乘数，请输入每手乘数 (默认 10): ").strip()
        mult = int(m_in) if m_in.isdigit() else 10
        h_in = input("请输入主力最低活跃门槛 (默认 5000): ").strip()
        min_hold = int(h_in) if h_in.isdigit() else 5000

    t_in = input("请输入年化贴水开仓阈值 (例如 0.10 代表 -10% 开仓，直接回车默认 0.10): ").strip()
    try:
        thresh = abs(float(t_in)) if t_in else 0.10
    except ValueError:
        thresh = 0.10

    r_in = input("请输入交割前1月倒数第几个交易日挪仓 (直接回车默认 5): ").strip()
    roll_days = int(r_in) if r_in.isdigit() else 5

    return code, name, data_file, mult, min_hold, thresh, roll_days


def get_exact_roll_date_map(df, trading_days, n_days_before):
    """按合约交割年月往前推1个自然月，提取该月倒数第 N 个交易日作为强制挪仓日"""
    trading_series = pd.Series(trading_days)
    roll_map = {}

    for contract, group in df.groupby("contract"):
        cy = int(group["c_year"].iloc[0])
        cm = int(group["c_month"].iloc[0])

        if cm == 1:
            prev_year, prev_month = cy - 1, 12
        else:
            prev_year, prev_month = cy, cm - 1

        month_tdays = trading_series[
            (trading_series.dt.year == prev_year) &
            (trading_series.dt.month == prev_month)
        ].tolist()

        if len(month_tdays) >= n_days_before:
            roll_map[contract] = month_tdays[-n_days_before]
        elif len(month_tdays) > 0:
            roll_map[contract] = month_tdays[0]
        else:
            roll_map[contract] = pd.Timestamp(year=prev_year, month=prev_month, day=20)

    return roll_map


def run_backtest(symbol_code, symbol_name, data_file, multiplier, min_dom_hold, threshold_pct, roll_days_before):
    if not os.path.exists(data_file):
        print(f"\n⚠️ 找不到数据文件：{os.path.abspath(data_file)}")
        print("请先运行 step1_download_exchange.py 或 convert_zhongjin.py 生成数据！")
        return

    df = pd.read_csv(data_file)
    df["date"] = pd.to_datetime(df["date"])
    df["expiry_date"] = pd.to_datetime(df["expiry_date"])
    df["hold"] = pd.to_numeric(df["hold"], errors="coerce").fillna(0)
    df["volume"] = pd.to_numeric(df["volume"], errors="coerce").fillna(0)
    df["close"] = pd.to_numeric(df["close"], errors="coerce")

    # 自动检测是否存在有效持仓量；若无持仓量（如中金导出），切换为按成交量(volume)判定主力，并提高近月流动性门槛过滤僵尸小月
    use_hold = (df["hold"] > 0).any()
    rank_col = "hold" if use_hold else "volume"
    min_near_val = 500 if use_hold else max(500, int(min_dom_hold * 0.1))
    rank_desc = "持仓量(hold)" if use_hold else "成交量(volume) [自动兼容无持仓量数据]"
    print(f"\n主力识别模式：{rank_desc} | 主力门槛 >= {min_dom_hold} | 近月基准门槛 >= {min_near_val}")

    trading_days = sorted(df["date"].unique())
    roll_date_map = get_exact_roll_date_map(df, trading_days, roll_days_before)
    df["roll_date"] = df["contract"].map(roll_date_map)

    grouped_by_date = dict(tuple(df.groupby("date")))
    dir_sign = -1 if STRATEGY_MODE == "premium_short" else 1
    dir_label = "做空" if dir_sign == -1 else "做多"

    pos_contract = None
    entry_price = 0.0
    entry_date = None
    entry_spread_ann = 0.0

    cum_pnl = 0.0
    cum_nominal_ret = 0.0
    cum_margin_ret = 0.0

    trades = []
    daily_records = []

    for current_date in trading_days:
        day_df = grouped_by_date[current_date].copy()
        date_str = current_date.strftime("%Y-%m-%d")

        # 1. 近月合约：尚未到期、当日有真实成交且达到近月活跃门槛的最近交割月合约
        active_for_near = day_df[
            (day_df["expiry_date"] > current_date) &
            (day_df["volume"] > 0) &
            (day_df[rank_col] >= min_near_val)
        ].sort_values("expiry_date")

        # 2. 主力合约：未到交割前挪仓日、有真实成交且达到活跃门槛的最大成交/持仓合约
        tradable_df = day_df[
            (day_df["roll_date"] >= current_date) &
            (day_df["volume"] > 0) &
            (day_df[rank_col] >= min_dom_hold)
        ].sort_values(rank_col, ascending=False)

        if active_for_near.empty or tradable_df.empty:
            daily_records.append({
                "date": current_date,
                "cum_pnl": cum_pnl,
                "cum_nominal_ret": cum_nominal_ret * 100,
                "cum_margin_ret": cum_margin_ret * 100,
                "position": pos_contract or "空仓"
            })
            continue

        near_row = active_for_near.iloc[0]
        dom_row = tradable_df.iloc[0]

        near_contract, near_price, near_days = near_row["contract"], float(near_row["close"]), int(near_row["days_to_expiry"])
        dom_contract, dom_price, dom_days = dom_row["contract"], float(dom_row["close"]), int(dom_row["days_to_expiry"])

        # 3. 年化升贴水计算
        if dom_contract == near_contract or (dom_days - near_days) <= 0 or near_price <= 0:
            spread_ann = 0.0
        else:
            spread_ann = ((dom_price - near_price) / near_price) * (365.0 / (dom_days - near_days))

        def close_position(c_code, exit_p, reason):
            nonlocal cum_pnl, cum_nominal_ret, cum_margin_ret, pos_contract
            pnl = (exit_p - entry_price) * multiplier * LOTS * dir_sign
            notional_val = entry_price * multiplier * LOTS
            margin_val = notional_val * MARGIN_RATE

            nom_ret = pnl / notional_val
            mar_ret = pnl / margin_val

            cum_pnl += pnl
            cum_nominal_ret += nom_ret
            cum_margin_ret += mar_ret

            trades.append({
                "开仓日期": entry_date.strftime("%Y-%m-%d"),
                "平仓日期": date_str,
                "交易合约": c_code,
                "方向": dir_label,
                "开仓价": round(entry_price, 2),
                "平仓价": round(exit_p, 2),
                "开仓年化升贴水": f"{entry_spread_ann*100:.2f}%",
                "平仓年化升贴水": f"{spread_ann*100:.2f}%",
                "平仓原因": reason,
                "单笔盈亏(元)": round(pnl, 2),
                "总市值收益率": f"{nom_ret*100:.2f}%",
                "保证金收益率": f"{mar_ret*100:.2f}%",
                "累计盈亏(元)": round(cum_pnl, 2)
            })
            pos_contract = None

        is_open_signal = (spread_ann <= -threshold_pct) if STRATEGY_MODE == "discount_long" else (spread_ann >= threshold_pct)
        is_close_signal = (spread_ann >= CLOSE_THRESHOLD) if STRATEGY_MODE == "discount_long" else (spread_ann <= CLOSE_THRESHOLD)

        # A. 持仓状态处理
        if pos_contract is not None:
            pos_rows = day_df[day_df["contract"] == pos_contract]
            if not pos_rows.empty:
                curr_pos_row = pos_rows.iloc[0]
                curr_pos_price = float(curr_pos_row["close"])
                curr_roll_date = curr_pos_row["roll_date"]

                if is_close_signal:
                    close_position(pos_contract, curr_pos_price, f"升贴水消失({spread_ann*100:.2f}%)平仓")
                elif current_date >= curr_roll_date:
                    old_c = pos_contract
                    close_position(old_c, curr_pos_price, f"交割前1月倒数第{roll_days_before}日挪仓(至{dom_contract})")
                    if dom_contract != old_c:
                        pos_contract = dom_contract
                        entry_price = dom_price
                        entry_date = current_date
                        entry_spread_ann = spread_ann

        # B. 空仓状态检查开仓
        if pos_contract is None and is_open_signal:
            pos_contract = dom_contract
            entry_price = dom_price
            entry_date = current_date
            entry_spread_ann = spread_ann

        # C. 每日浮动净值记录
        floating_pnl, floating_nom_ret, floating_mar_ret = 0.0, 0.0, 0.0
        if pos_contract is not None:
            pos_rows = day_df[day_df["contract"] == pos_contract]
            if not pos_rows.empty:
                curr_p = float(pos_rows.iloc[0]["close"])
                floating_pnl = (curr_p - entry_price) * multiplier * LOTS * dir_sign
                notional_val = entry_price * multiplier * LOTS
                floating_nom_ret = floating_pnl / notional_val
                floating_mar_ret = floating_pnl / (notional_val * MARGIN_RATE)

        daily_records.append({
            "date": current_date,
            "cum_pnl": cum_pnl + floating_pnl,
            "cum_nominal_ret": (cum_nominal_ret + floating_nom_ret) * 100,
            "cum_margin_ret": (cum_margin_ret + floating_mar_ret) * 100,
            "position": pos_contract if pos_contract else "空仓"
        })

    os.makedirs(OUTPUT_DIR, exist_ok=True)
    trades_df = pd.DataFrame(trades)
    daily_df = pd.DataFrame(daily_records)

    thresh_tag = f"{int(round(threshold_pct * 100))}pct"
    trades_out_path = os.path.join(OUTPUT_DIR, f"trades_detail_{symbol_code}_{thresh_tag}.csv")
    trades_df.to_csv(trades_out_path, index=False, encoding="utf-8-sig")

    hold_days = (daily_df["position"] != "空仓").sum()
    hold_ratio = hold_days / len(daily_df) * 100 if len(daily_df) > 0 else 0

    print("\n" + "=" * 76)
    print(f"【全历史回测摘要】 品种：{symbol_name} | 开仓阈值：年化贴水≤-{threshold_pct*100:.0f}%{dir_label}")
    print(f"数据来源：{os.path.abspath(data_file)}")
    print(f"数据跨度：{daily_df['date'].min().strftime('%Y-%m-%d')} 至 {daily_df['date'].max().strftime('%Y-%m-%d')} (共 {len(daily_df)} 交易日)")
    print(f"累计持仓天数：{hold_days} 天 (资金时间利用率：{hold_ratio:.1f}%)")
    print("-" * 76)
    if not trades_df.empty:
        win_rate = (trades_df["单笔盈亏(元)"] > 0).mean() * 100
        print(f"历史总成交段数（含挪仓）：{len(trades_df)} 笔 | 胜率：{win_rate:.2f}%")
        print(f"最终累计净盈亏（{LOTS}手）：{daily_df['cum_pnl'].iloc[-1]:,.2f} 元")
        print(f"最终累计总市值收益率：{daily_df['cum_nominal_ret'].iloc[-1]:.2f}%")
        print(f"最终累计保证金收益率（{MARGIN_RATE*100:.0f}%保证金）：{daily_df['cum_margin_ret'].iloc[-1]:.2f}%")
        print(f"\n详细交易明细已保存至：{os.path.abspath(trades_out_path)}")
        print("\n最近 10 笔历史交易预览：")
        print(trades_df.tail(10).to_string(index=False))
    else:
        print("当前参数阈值下历史上未触发符合条件的交易！")
    print("=" * 76)

    # 绘图
    fig, (ax1, ax2) = plt.subplots(2, 1, figsize=(14, 8), sharex=True)
    fig.suptitle(
        f"{symbol_name} 全历史跨期贴水策略回测 (年化贴水≤-{threshold_pct*100:.0f}%{dir_label} | 贴水消失平仓 | 交割前1月倒数第{roll_days_before}日挪仓)",
        fontsize=12, fontweight="bold"
    )

    ax1.plot(daily_df["date"], daily_df["cum_pnl"], color="#1f77b4", linewidth=1.4, label=f"累计净盈亏 ({LOTS}手/元)")
    ax1.axhline(0, color="gray", linestyle="--", linewidth=0.8)
    ax1.fill_between(daily_df["date"], 0, daily_df["cum_pnl"], where=(daily_df["cum_pnl"] >= 0), color="#1f77b4", alpha=0.12)
    ax1.fill_between(daily_df["date"], 0, daily_df["cum_pnl"], where=(daily_df["cum_pnl"] < 0), color="#d62728", alpha=0.12)
    ax1.set_ylabel("累计绝对收益 (元)", fontsize=11)
    ax1.grid(True, linestyle=":", alpha=0.6)
    ax1.legend(loc="upper left")

    ax2.plot(daily_df["date"], daily_df["cum_nominal_ret"], color="#2ca02c", linewidth=1.4, label="累计总市值收益率 (%) [无杠杆]")
    ax2.plot(daily_df["date"], daily_df["cum_margin_ret"], color="#ff7f0e", linewidth=1.4, label=f"累计保证金收益率 (%) [{MARGIN_RATE*100:.0f}%保证金]")
    ax2.axhline(0, color="gray", linestyle="--", linewidth=0.8)
    ax2.set_ylabel("累计收益率 (%)", fontsize=11)
    ax2.set_xlabel("交易日期", fontsize=11)
    ax2.grid(True, linestyle=":", alpha=0.6)
    ax2.legend(loc="upper left")

    span_years = daily_df["date"].dt.year.max() - daily_df["date"].dt.year.min()
    step_yr = 2 if span_years > 10 else 1
    ax2.xaxis.set_major_locator(mdates.YearLocator(step_yr))
    ax2.xaxis.set_major_formatter(mdates.DateFormatter("%Y"))
    plt.xticks(rotation=30)

    plt.tight_layout()
    chart_path = os.path.join(OUTPUT_DIR, f"backtest_result_{symbol_code}_{thresh_tag}.png")
    plt.savefig(chart_path, dpi=200)
    print(f"收益曲线图已保存至：{os.path.abspath(chart_path)}")
    plt.show()


if __name__ == "__main__":
    code, name, d_file, mult, m_hold, thresh, r_days = get_backtest_params()
    run_backtest(code, name, d_file, mult, m_hold, thresh, r_days)