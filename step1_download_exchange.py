import os
import sys
import glob
import time
import akshare as ak
import pandas as pd

# ================= 统一数据存储根目录 =================
DATA_ROOT = "./data"
# ====================================================

# 全市场五大商品交易所 77 个品种完整字典：{品种代码: (中文名, 交易所, 建议起始年份)}
CATALOG = {
    # ================= 1. 上期所 (SHFE) -> 官方全历史库 (20个) =================
    "RB": ("螺纹钢", "SHFE", 2009),
    "HC": ("热轧卷板", "SHFE", 2014),
    "WR": ("线材", "SHFE", 2009),
    "SS": ("不锈钢", "SHFE", 2019),
    "AL": ("沪铝", "SHFE", 2000),
    "AO": ("氧化铝", "SHFE", 2023),
    "AD": ("铸造铝合金", "SHFE", 2025),
    "CU": ("沪铜", "SHFE", 2000),
    "ZN": ("沪锌", "SHFE", 2007),
    "PB": ("沪铅", "SHFE", 2011),
    "NI": ("沪镍", "SHFE", 2015),
    "SN": ("沪锡", "SHFE", 2015),
    "AU": ("沪金", "SHFE", 2008),
    "AG": ("沪银", "SHFE", 2012),
    "FU": ("燃料油", "SHFE", 2004),
    "BU": ("石油沥青", "SHFE", 2013),
    "RU": ("天然橡胶", "SHFE", 2000),
    "BR": ("丁二烯橡胶", "SHFE", 2023),
    "SP": ("纸浆", "SHFE", 2018),
    "OP": ("胶版印刷纸", "SHFE", 2025),

    # ================= 2. 上海能源中心 (INE) -> 官方全历史库 (5个) =================
    "SC": ("原油", "INE", 2018),
    "LU": ("低硫燃料油", "INE", 2020),
    "NR": ("20号胶", "INE", 2019),
    "BC": ("国际铜", "INE", 2020),
    "EC": ("集运欧线", "INE", 2023),

    # ================= 3. 郑商所 (CZCE) -> 官方全历史库 (21个) =================
    "TA": ("PTA", "CZCE", 2006),
    "MA": ("甲醇", "CZCE", 2011),
    "FG": ("玻璃", "CZCE", 2012),
    "SA": ("纯碱", "CZCE", 2019),
    "SH": ("烧碱", "CZCE", 2023),
    "PX": ("对二甲苯", "CZCE", 2023),
    "PR": ("瓶片", "CZCE", 2024),
    "PF": ("短纤", "CZCE", 2020),
    "PL": ("丙烯", "CZCE", 2025),
    "UR": ("尿素", "CZCE", 2019),
    "SF": ("硅铁", "CZCE", 2014),
    "SM": ("锰硅", "CZCE", 2014),
    "SR": ("白糖", "CZCE", 2006),
    "CF": ("棉花", "CZCE", 2004),
    "CY": ("棉纱", "CZCE", 2017),
    "AP": ("苹果", "CZCE", 2017),
    "CJ": ("红枣", "CZCE", 2019),
    "PK": ("花生", "CZCE", 2021),
    "OI": ("菜籽油", "CZCE", 2007),
    "RM": ("菜粕", "CZCE", 2012),
    "RS": ("油菜籽", "CZCE", 2012),

    # ================= 4. 广期所 (GFEX) -> 新浪分合约引擎 (5个，全覆盖) =================
    "SI": ("工业硅", "GFEX", 2022),
    "LC": ("碳酸锂", "GFEX", 2023),
    "PS": ("多晶硅", "GFEX", 2024),
    "PT": ("铂", "GFEX", 2025),
    "PD": ("钯", "GFEX", 2025),

    # ================= 5. 大商所 (DCE) -> 新浪分合约引擎 (22个) =================
    "I":  ("铁矿石", "DCE", 2013),
    "J":  ("焦炭", "DCE", 2011),
    "JM": ("焦煤", "DCE", 2013),
    "A":  ("豆一", "DCE", 2000),
    "B":  ("豆二", "DCE", 2004),
    "M":  ("豆粕", "DCE", 2000),
    "Y":  ("豆油", "DCE", 2006),
    "P":  ("棕榈油", "DCE", 2007),
    "C":  ("玉米", "DCE", 2004),
    "CS": ("玉米淀粉", "DCE", 2014),
    "JD": ("鸡蛋", "DCE", 2013),
    "LH": ("生猪", "DCE", 2021),
    "RR": ("粳米", "DCE", 2019),
    "L":  ("塑料", "DCE", 2007),
    "V":  ("PVC", "DCE", 2009),
    "PP": ("聚丙烯", "DCE", 2014),
    "EG": ("乙二醇", "DCE", 2018),
    "EB": ("苯乙烯", "DCE", 2019),
    "PG": ("液化石油气", "DCE", 2020),
    "BZ": ("纯苯", "DCE", 2025),
    "FB": ("纤维板", "DCE", 2019),
    "LG": ("原木", "DCE", 2024),
}


def normalize_symbol(raw_sym):
    s = raw_sym.strip().upper()
    return "V" if s == "PVC" else s


def get_symbol_dir(symbol):
    return os.path.join(DATA_ROOT, f"futures_data_{symbol}")


def check_local_status(symbol):
    """精准检测 ./data/ 目录下本地数据完整性"""
    save_dir = get_symbol_dir(symbol)
    master_file = os.path.join(save_dir, f"{symbol}_ALL_HISTORY.csv")
    current_year = pd.Timestamp.now().year
    info = CATALOG.get(symbol)
    rec_start = info[2] if info else 2018
    market = info[1] if info else "SHFE"

    if market in ("SHFE", "INE", "CZCE"):
        expected_years = set(range(rec_start, current_year + 1))
        cached_years = set()

        yearly_files = glob.glob(os.path.join(save_dir, "raw_yearly", f"{symbol}_*.csv"))
        for yf in yearly_files:
            base = os.path.basename(yf)
            yr_str = base.replace(f"{symbol}_", "").replace(".csv", "")
            if yr_str.isdigit() and os.path.getsize(yf) > 100:
                cached_years.add(int(yr_str))

        if not cached_years and os.path.exists(master_file) and os.path.getsize(master_file) > 100:
            try:
                df_d = pd.read_csv(master_file, usecols=["date"])
                if not df_d.empty:
                    cached_years = set(pd.to_datetime(df_d["date"]).dt.year.unique())
            except Exception:
                pass

        if not cached_years:
            return "未下载"

        missing_years = sorted(list(expected_years - cached_years))
        min_y, max_y = min(cached_years), max(cached_years)

        if not missing_years and os.path.exists(master_file):
            return f"✅已完整({min_y}~{max_y})"
        elif missing_years:
            miss_preview = ",".join(str(y) for y in missing_years[:2])
            if len(missing_years) > 2:
                miss_preview += "..."
            return f"⚠️缺{len(missing_years)}年({miss_preview})"
        else:
            return f"⚠️已缓存{len(cached_years)}年"

    if os.path.exists(master_file) and os.path.getsize(master_file) > 100:
        try:
            df_d = pd.read_csv(master_file, usecols=["date"])
            if not df_d.empty:
                years = pd.to_datetime(df_d["date"]).dt.year
                min_y, max_y = int(years.min()), int(years.max())
                if min_y <= rec_start and max_y >= current_year:
                    return f"✅已完整({min_y}~{max_y})"
                else:
                    return f"⚠️部分({min_y}~{max_y})"
        except Exception:
            return "✅已下载"

    contract_cache = glob.glob(os.path.join(save_dir, "raw_contracts", f"{symbol}*.csv"))
    if contract_cache:
        return f"⚠️缓存({len(contract_cache)}合约)"

    return "未下载"


def get_user_params():
    os.makedirs(DATA_ROOT, exist_ok=True)
    if len(sys.argv) >= 2:
        symbol = normalize_symbol(sys.argv[1])
        info = CATALOG.get(symbol)
        if info:
            market, default_start = info[1], info[2]
        else:
            market = input("未内置该品种，请输入交易所代码 (SHFE / INE / CZCE / DCE / GFEX): ").strip().upper()
            default_start = 2018
        start_year = int(sys.argv[2]) if len(sys.argv) >= 3 else default_start
        end_year = int(sys.argv[3]) if len(sys.argv) >= 4 else 2026
        return symbol, market, start_year, end_year

    print("=" * 114)
    print(f"【全市场五大商品交易所 77品种通用下载器】  数据统一保存目录: {os.path.abspath(DATA_ROOT)}/")
    print("快捷用法：python step1_download_exchange.py SC 2018 2026   (支持空格批量输入，如: SC LU NR BC EC)")
    print("状态说明：✅已完整(起止年份齐全) | ⚠️缺N年/部分(重跑自动补抓) | 未下载")
    print("-" * 114)

    items = list(CATALOG.items())
    cols = 3
    rows = (len(items) + cols - 1) // cols
    for r in range(rows):
        row_strs = []
        for c in range(cols):
            idx = r + c * rows
            if idx < len(items):
                code, (cname, mkt, yr) = items[idx]
                st = check_local_status(code)
                cell = f" {code:<3}:{cname[:4]:<4}[{mkt:<4}] {st}"
                row_strs.append(f"{cell:<36}")
            else:
                row_strs.append(" " * 36)
        print(" | ".join(row_strs))
    print("=" * 114)

    while True:
        raw_in = input("\n请输入要下载的品种代码 (支持一次输入多个用空格隔开，如 SC AP LC I，直接回车退出): ").strip()
        if not raw_in:
            print("未输入品种代码，程序已退出。")
            sys.exit(0)
        codes_list = [normalize_symbol(x) for x in raw_in.split() if x.strip()]
        if codes_list:
            break

    if len(codes_list) > 1:
        return codes_list, None, None, None

    symbol = codes_list[0]
    cur_status = check_local_status(symbol)
    if cur_status.startswith("✅"):
        re_confirm = input(f"提示：{symbol} 本地状态为【{cur_status}】，是否仍要刷新最新交易日？(y确认，直接回车跳过退出): ").strip().lower()
        if re_confirm != "y":
            print("已取消重复下载，程序退出。")
            sys.exit(0)
    elif cur_status.startswith("⚠️"):
        print(f"检测到 {symbol} 当前为【{cur_status}】，将自动跳过已完整下载的年份，仅补抓缺失年份...")

    if symbol in CATALOG:
        cname, market, rec_start = CATALOG[symbol]
        engine_desc = "交易所官方全历史库" if market in ("SHFE", "INE", "CZCE") else "新浪分合约接口(绕开官网412拦截)"
        print(f"已自动识别：{cname} ({symbol}) 属于 {market} 交易所 -> 启用【{engine_desc}】")
    else:
        market = input("请输入所属交易所代码 (SHFE / INE / CZCE / DCE / GFEX): ").strip().upper()
        rec_start = 2018

    start_in = input(f"请输入起始年份 (直接回车默认 {rec_start}): ").strip()
    start_year = int(start_in) if start_in.isdigit() else rec_start

    end_in = input("请输入结束年份 (直接回车默认 2026): ").strip()
    end_year = int(end_in) if end_in.isdigit() else 2026

    return symbol, market, start_year, end_year


def fetch_year_official(symbol_prefix, market, year, cache_dir, max_retries=3):
    cache_file = os.path.join(cache_dir, f"{symbol_prefix}_{year}.csv")
    current_year = pd.Timestamp.now().year

    if os.path.exists(cache_file) and year < current_year:
        sub = pd.read_csv(cache_file)
        if not sub.empty:
            print(f"  [{year}年] 命中本地缓存，跳过下载 ({len(sub)} 条)")
            return sub

    s_date = f"{year}0101"
    e_date = f"{year}1231"

    for attempt in range(1, max_retries + 1):
        try:
            df = ak.futures_daily(start_date=s_date, end_date=e_date, market=market)
            if df is not None and not df.empty:
                df["symbol_upper"] = df["symbol"].astype(str).str.upper().str.strip()
                mask = df["symbol_upper"].str.match(rf"^{symbol_prefix}\d{{3,4}}$")
                sub = df[mask].copy()
                if not sub.empty:
                    sub.to_csv(cache_file, index=False, encoding="utf-8-sig")
                    print(f"  [{year}年] 成功获取 {symbol_prefix} 日线 {len(sub)} 条 (覆盖 {sub['symbol_upper'].nunique()} 个合约)")
                    return sub
            print(f"  [{year}年] 返回为空（第 {attempt}/{max_retries} 次尝试）")
        except Exception as e:
            print(f"  [{year}年] 拉取超时/中断（第 {attempt}/{max_retries} 次尝试）: {e}")

        if attempt < max_retries:
            time.sleep(attempt * 2.0)

    print(f"  ⚠️ [{year}年] 连续 {max_retries} 次拉取失败，暂时跳过（下次重跑会自动补抓）。")
    return None


def download_official_exchange(symbol_prefix, market, start_year, end_year):
    save_dir = get_symbol_dir(symbol_prefix)
    cache_dir = os.path.join(save_dir, "raw_yearly")
    os.makedirs(cache_dir, exist_ok=True)

    all_dfs = []
    failed_years = []
    print(f"\n正在从 {market} 官方历史库拉取 {symbol_prefix} ({start_year}~{end_year}) 完整行情...\n")

    for year in range(start_year, end_year + 1):
        sub = fetch_year_official(symbol_prefix, market, year, cache_dir, max_retries=3)
        if sub is not None and not sub.empty:
            all_dfs.append(sub)
        else:
            failed_years.append(year)
        time.sleep(0.5)

    if not all_dfs:
        print(f"\n⚠️ 未获取到 {symbol_prefix} 的有效数据。")
        return

    full_df = pd.concat(all_dfs, ignore_index=True)
    full_df.rename(columns={"open_interest": "hold"}, inplace=True)
    full_df["date"] = pd.to_datetime(full_df["date"].astype(str))

    for col in ["open", "high", "low", "close", "volume", "hold"]:
        full_df[col] = pd.to_numeric(full_df[col], errors="coerce").fillna(0)

    def parse_unique_contract(row):
        sym = row["symbol_upper"]
        digits = sym[len(symbol_prefix):]
        trade_year = row["date"].year

        if len(digits) == 4:
            yy, mm = int(digits[:2]), int(digits[2:])
            century = (trade_year // 100) * 100
            full_year = century + yy
            if full_year < trade_year - 1:
                full_year += 100
        else:
            y1, mm = int(digits[0]), int(digits[1:])
            decade = (trade_year // 10) * 10
            full_year = decade + y1
            if full_year < trade_year - 1:
                full_year += 10

        return f"{symbol_prefix}{full_year}{mm:02d}", full_year, mm

    parsed = full_df.apply(parse_unique_contract, axis=1)
    full_df["contract"] = [p[0] for p in parsed]
    full_df["c_year"] = [p[1] for p in parsed]
    full_df["c_month"] = [p[2] for p in parsed]

    trading_days = sorted(full_df["date"].unique())
    trading_days_series = pd.Series(trading_days)

    expiry_map = {}
    for (contract, cy, cm), _ in full_df.groupby(["contract", "c_year", "c_month"]):
        if market == "CZCE":
            month_days = trading_days_series[
                (trading_days_series.dt.year == cy) & (trading_days_series.dt.month == cm)
            ].tolist()
            expiry_map[contract] = month_days[9] if len(month_days) >= 10 else pd.Timestamp(year=cy, month=cm, day=15)
        else:
            target_15 = pd.Timestamp(year=cy, month=cm, day=15)
            future_tdays = trading_days_series[trading_days_series >= target_15].tolist()
            expiry_map[contract] = future_tdays[0] if future_tdays else target_15

    full_df["expiry_date"] = full_df["contract"].map(expiry_map)
    full_df["days_to_expiry"] = (full_df["expiry_date"] - full_df["date"]).dt.days

    cols = ["date", "contract", "c_year", "c_month", "open", "high", "low", "close", "volume", "hold", "expiry_date", "days_to_expiry"]
    full_df = full_df[cols].sort_values(["date", "contract"]).drop_duplicates(subset=["date", "contract"])

    master_path = os.path.join(save_dir, f"{symbol_prefix}_ALL_HISTORY.csv")
    full_df.to_csv(master_path, index=False, encoding="utf-8-sig")

    print("\n" + "=" * 72)
    print(f"🎉 {market} 交易所 {symbol_prefix} 全历史数据汇总完成！")
    print(f"真实数据区间：{full_df['date'].min().strftime('%Y-%m-%d')} 至 {full_df['date'].max().strftime('%Y-%m-%d')}")
    print(f"包含独立交割合约：{full_df['contract'].nunique()} 个 | 总日线数：{len(full_df)} 条")
    if failed_years:
        print(f"⚠️ 以下年份仍未拉取成功：{failed_years}（直接重跑本脚本即可只补抓这些年份）")
    print(f"汇总文件已保存至：{master_path}")
    print("=" * 72)


def download_sina_exchange(symbol_prefix, market, start_year, end_year):
    save_dir = get_symbol_dir(symbol_prefix)
    cache_dir = os.path.join(save_dir, "raw_contracts")
    os.makedirs(cache_dir, exist_ok=True)

    yy_list = sorted(list(set([f"{y % 100:02d}" for y in range(start_year, end_year + 2)])))
    months = [f"{m:02d}" for m in range(1, 13)]
    codes = [f"{symbol_prefix}{yy}{mm}" for yy in yy_list for mm in months]

    current_ym = pd.Timestamp.now().strftime("%y%m")
    all_dfs = []
    print(f"\n正在通过新浪财经接口拉取 {market} 品种 {symbol_prefix} ({start_year}~{end_year}) 合约数据（支持缓存）...\n")

    for idx, code in enumerate(codes, 1):
        yymm = code[len(symbol_prefix):]
        mm = int(yymm[2:])
        cache_file = os.path.join(cache_dir, f"{code}.csv")

        if os.path.exists(cache_file) and yymm < current_ym:
            df = pd.read_csv(cache_file)
            if not df.empty:
                df["raw_code"] = code
                df["contract_month"] = mm
                df["date"] = pd.to_datetime(df["date"])
                all_dfs.append(df)
                continue

        try:
            df = ak.futures_zh_daily_sina(symbol=code)
            if df is not None and not df.empty:
                df["date"] = pd.to_datetime(df["date"])
                for col in ["open", "high", "low", "close", "volume", "hold"]:
                    df[col] = pd.to_numeric(df[col], errors="coerce").fillna(0)
                df.to_csv(cache_file, index=False, encoding="utf-8-sig")
                df["raw_code"] = code
                df["contract_month"] = mm
                all_dfs.append(df)
                print(f"  [{idx}/{len(codes)}] 获取 {code}: {len(df)} 条 ({df['date'].min().strftime('%Y-%m-%d')} ~ {df['date'].max().strftime('%Y-%m-%d')})")
        except Exception:
            pass
        time.sleep(0.25)

    if not all_dfs:
        print(f"\n⚠️ 未获取到 {symbol_prefix} 的有效数据。")
        return

    full_df = pd.concat(all_dfs, ignore_index=True)
    trading_days = sorted(full_df["date"].unique())
    trading_days_series = pd.Series(trading_days)

    split_contracts = []
    for (raw_code, mm), group in full_df.groupby(["raw_code", "contract_month"]):
        group = group.sort_values("date").drop_duplicates(subset=["date"]).copy()
        group["cycle_id"] = (group["date"].diff().dt.days > 200).cumsum()

        for _, sub_df in group.groupby("cycle_id"):
            last_date = sub_df["date"].max()
            real_year = last_date.year
            if last_date.month == 12 and mm == 1:
                real_year += 1

            if real_year < start_year:
                continue

            unique_contract = f"{symbol_prefix}{real_year}{mm:02d}"
            month_days = trading_days_series[
                (trading_days_series.dt.year == real_year) & (trading_days_series.dt.month == mm)
            ].tolist()

            expiry_date = month_days[9] if len(month_days) >= 10 else pd.Timestamp(year=real_year, month=mm, day=15)

            sub_df = sub_df.copy()
            sub_df["contract"] = unique_contract
            sub_df["c_year"] = real_year
            sub_df["c_month"] = mm
            sub_df["expiry_date"] = expiry_date
            sub_df["days_to_expiry"] = (sub_df["expiry_date"] - sub_df["date"]).dt.days

            cols = ["date", "contract", "c_year", "c_month", "open", "high", "low", "close", "volume", "hold", "expiry_date", "days_to_expiry"]
            split_contracts.append(sub_df[cols])

    if not split_contracts:
        print(f"\n⚠️ 筛选年份后无有效数据。")
        return

    master_df = pd.concat(split_contracts, ignore_index=True).sort_values(["date", "contract"]).drop_duplicates(subset=["date", "contract"])
    master_path = os.path.join(save_dir, f"{symbol_prefix}_ALL_HISTORY.csv")
    master_df.to_csv(master_path, index=False, encoding="utf-8-sig")

    print("\n" + "=" * 72)
    print(f"🎉 {market} 交易所 {symbol_prefix} 数据汇总完成！(新浪分合约引擎)")
    print(f"真实数据区间：{master_df['date'].min().strftime('%Y-%m-%d')} 至 {master_df['date'].max().strftime('%Y-%m-%d')}")
    print(f"包含独立交割合约：{master_df['contract'].nunique()} 个 | 总日线数：{len(master_df)} 条")
    print(f"汇总文件已保存至：{master_path}")
    print("=" * 72)


def run_single(symbol, market, start_year, end_year):
    if market in ("SHFE", "INE", "CZCE"):
        download_official_exchange(symbol, market, start_year, end_year)
    else:
        download_sina_exchange(symbol, market, start_year, end_year)


if __name__ == "__main__":
    sym_or_list, mkt, s_year, e_year = get_user_params()

    if isinstance(sym_or_list, list):
        for sym in sym_or_list:
            if sym not in CATALOG:
                print(f"⚠️ 未在内置字典中找到 {sym}，已跳过。")
                continue
            _, m, sy = CATALOG[sym]
            run_single(sym, m, sy, 2026)
    else:
        run_single(sym_or_list, mkt, s_year, e_year)