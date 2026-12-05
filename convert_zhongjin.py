import os
import re
import sys
import glob
import pandas as pd

# ================= 统一输入与输出目录配置 =================
INPUT_DIR = "./zhongjin"
DATA_ROOT = "./data"
# ==========================================================

SYMBOL_EXCHANGE = {
    "RB": "SHFE", "HC": "SHFE", "WR": "SHFE", "SS": "SHFE", "AL": "SHFE",
    "AO": "SHFE", "AD": "SHFE", "CU": "SHFE", "ZN": "SHFE", "PB": "SHFE",
    "NI": "SHFE", "SN": "SHFE", "AU": "SHFE", "AG": "SHFE", "FU": "SHFE",
    "BU": "SHFE", "RU": "SHFE", "BR": "SHFE", "SP": "SHFE", "OP": "SHFE",
    "SC": "INE", "LU": "INE", "NR": "INE", "BC": "INE", "EC": "INE",
    "TA": "CZCE", "MA": "CZCE", "FG": "CZCE", "SA": "CZCE", "SH": "CZCE",
    "PX": "CZCE", "PR": "CZCE", "PF": "CZCE", "PL": "CZCE", "UR": "CZCE",
    "SF": "CZCE", "SM": "CZCE", "SR": "CZCE", "CF": "CZCE", "CY": "CZCE",
    "AP": "CZCE", "CJ": "CZCE", "PK": "CZCE", "OI": "CZCE", "RM": "CZCE",
    "RS": "CZCE",
    "SI": "GFEX", "LC": "GFEX", "PS": "GFEX", "PT": "GFEX", "PD": "GFEX",
    "I": "DCE", "J": "DCE", "JM": "DCE", "A": "DCE", "B": "DCE",
    "M": "DCE", "Y": "DCE", "P": "DCE", "C": "DCE", "CS": "DCE",
    "JD": "DCE", "LH": "DCE", "RR": "DCE", "L": "DCE", "V": "DCE",
    "PP": "DCE", "EG": "DCE", "EB": "DCE", "PG": "DCE", "BZ": "DCE",
    "FB": "DCE", "LG": "DCE",
}


def read_zhongjin_xls(filepath):
    """兼容读取通达信/中金导出的 GB18030 制表符文本型 .xls 或标准 Excel 文件"""
    for enc in ["gb18030", "gbk", "utf-8-sig", "utf-8"]:
        try:
            with open(filepath, "r", encoding=enc, errors="strict") as f:
                raw_lines = [line.rstrip("\r\n") for line in f if line.strip()]
            if not raw_lines:
                continue

            header_idx = -1
            for i, line in enumerate(raw_lines[:20]):
                if ("日期" in line or "时间" in line) and ("开盘" in line or "收盘" in line):
                    header_idx = i
                    break

            if header_idx != -1:
                header_line = raw_lines[header_idx]
                sep = "\t" if "\t" in header_line else ("," if "," in header_line else None)
                if sep:
                    headers = [h.strip() for h in header_line.split(sep)]
                    split_fn = lambda s: [x.strip() for x in s.split(sep)]
                else:
                    headers = re.split(r"\s+", header_line.strip())
                    split_fn = lambda s: re.split(r"\s+", s.strip())

                # 过滤掉尾部空列名
                valid_col_count = len([h for h in headers if h])
                headers = headers[:valid_col_count]

                rows = []
                for line in raw_lines[header_idx + 1:]:
                    parts = split_fn(line)
                    if parts and re.match(r"^\d{4}[-/]\d{1,2}[-/]\d{1,2}$", parts[0]):
                        rows.append(parts[:valid_col_count])

                if rows:
                    return pd.DataFrame(rows, columns=headers[:len(rows[0])])
        except Exception:
            pass

    for eng in ["xlrd", "openpyxl"]:
        try:
            df = pd.read_excel(filepath, engine=eng)
            if not df.empty:
                return df
        except Exception:
            pass

    print(f"    ⚠️ 读取失败 {os.path.basename(filepath)}")
    return pd.DataFrame()


def parse_filename_info(filepath):
    """严格提取标准 4 位年月合约文件 (如 I2612.xls -> ('I', 12))，过滤主连/次主/加权"""
    stem = os.path.splitext(os.path.basename(filepath))[0].strip().upper()
    cn_prefix_map = {
        "铁矿": "I", "焦煤": "JM", "焦炭": "J", "豆粕": "M", "豆油": "Y",
        "棕榈": "P", "玉米": "C", "淀粉": "CS", "鸡蛋": "JD", "生猪": "LH",
        "塑料": "L", "PVC": "V", "聚丙烯": "PP", "乙二醇": "EG", "苯乙烯": "EB",
        "液化气": "PG", "纯苯": "BZ", "原木": "LG", "螺纹": "RB", "沪铝": "AL",
        "沪铜": "CU", "红枣": "CJ", "纯碱": "SA", "玻璃": "FG", "白糖": "SR",
    }
    for cn_name, code in cn_prefix_map.items():
        if stem.startswith(cn_name):
            stem = code + stem[len(cn_name):]
            break

    m = re.match(r"^([A-Z]{1,3})(\d{4})$", stem)
    if not m:
        return None, None
    sym = m.group(1)
    mm = int(m.group(2)[-2:])
    if not (1 <= mm <= 12):
        return None, None
    return sym, mm


def build_expiry_lookup(trading_days_series, min_year, max_year, market):
    """为每一个 (交割年, 交割月) 生成精确最后交易日"""
    expiry_lookup = {}
    for y in range(min_year, max_year + 3):
        for m in range(1, 13):
            m_days = trading_days_series[
                (trading_days_series.dt.year == y) & (trading_days_series.dt.month == m)
            ].tolist()

            if market in ("SHFE", "INE"):
                target_15 = pd.Timestamp(year=y, month=m, day=15)
                future_tdays = trading_days_series[trading_days_series >= target_15].tolist()
                if future_tdays:
                    expiry_lookup[(y, m)] = future_tdays[0]
                else:
                    bdays = pd.bdate_range(start=target_15, end=pd.Timestamp(year=y, month=m, day=25))
                    expiry_lookup[(y, m)] = bdays[0] if len(bdays) > 0 else target_15
            else:
                if len(m_days) >= 10:
                    expiry_lookup[(y, m)] = m_days[9]
                else:
                    bdays = pd.bdate_range(start=f"{y}-{m:02d}-01", end=f"{y}-{m:02d}-28")
                    expiry_lookup[(y, m)] = bdays[9] if len(bdays) >= 10 else pd.Timestamp(year=y, month=m, day=15)
    return expiry_lookup


def process_single_symbol(symbol_prefix, file_entries, force_rebuild=False):
    save_dir = os.path.join(DATA_ROOT, f"futures_data_{symbol_prefix}")
    master_path = os.path.join(save_dir, f"{symbol_prefix}_ALL_HISTORY.csv")
    abs_master_path = os.path.abspath(master_path)

    if not force_rebuild and os.path.exists(master_path) and os.path.getsize(master_path) > 100:
        out_mtime = os.path.getmtime(master_path)
        latest_src_mtime = max(os.path.getmtime(fp) for fp, _ in file_entries)
        if out_mtime >= latest_src_mtime:
            print(f"⏭️  [{symbol_prefix:<3}] 已经转换完成，自动跳过 ({len(file_entries)} 个源文件无变动)")
            print(f"    输出文件路径: {abs_master_path}")
            return

    market = SYMBOL_EXCHANGE.get(symbol_prefix, "DCE")
    all_dfs = []
    print(f"\n🔄 正在转换品种 [{symbol_prefix}] (交易所: {market} | 匹配到 {len(file_entries)} 个合约文件)...")

    for fp, mm in sorted(file_entries, key=lambda x: x[0]):
        fname = os.path.basename(fp)
        df = read_zhongjin_xls(fp)
        if df.empty:
            continue

        col_map = {}
        for c in df.columns:
            cs = str(c).strip()
            if "日期" in cs or "时间" in cs:
                col_map[c] = "date"
            elif "开盘" in cs:
                col_map[c] = "open"
            elif "最高" in cs:
                col_map[c] = "high"
            elif "最低" in cs:
                col_map[c] = "low"
            elif "收盘" in cs:
                col_map[c] = "close"
            elif cs == "成交量" or cs == "总量":
                col_map[c] = "volume"
            elif "持仓" in cs:
                col_map[c] = "hold"

        df = df.rename(columns=col_map)
        if "date" not in df.columns:
            df = df.rename(columns={df.columns[0]: "date"})
        if "hold" not in df.columns:
            df["hold"] = 0

        req_cols = ["date", "open", "high", "low", "close", "volume", "hold"]
        for rc in req_cols:
            if rc not in df.columns:
                df[rc] = 0

        df = df[req_cols].copy()
        df["date"] = pd.to_datetime(df["date"].astype(str).str.strip(), errors="coerce")
        df = df.dropna(subset=["date"]).drop_duplicates(subset=["date"])

        for num_c in ["open", "high", "low", "close", "volume", "hold"]:
            df[num_c] = pd.to_numeric(df[num_c], errors="coerce").fillna(0)

        if df.empty:
            continue

        df["contract_month"] = mm
        all_dfs.append(df)
        print(f"    读取 {fname:<14} -> {len(df):>5} 条 ({df['date'].min().strftime('%Y-%m-%d')} ~ {df['date'].max().strftime('%Y-%m-%d')})")

    if not all_dfs:
        print(f"⚠️  [{symbol_prefix}] 未提取到有效行情数据，跳过。")
        return

    full_df = pd.concat(all_dfs, ignore_index=True)
    trading_days = sorted(full_df["date"].unique())
    trading_days_series = pd.Series(trading_days)

    expiry_lookup = build_expiry_lookup(
        trading_days_series,
        int(full_df["date"].dt.year.min()),
        int(full_df["date"].dt.year.max()),
        market
    )

    # 按精确交割日边界还原每条日线所属的真实独立合约（如 2020-01-15 归 I202001，2020-01-16 归 I202101）
    def assign_contract_fields(row):
        d = row["date"]
        mm = int(row["contract_month"])
        exp_this_year = expiry_lookup[(d.year, mm)]
        cy = d.year if d <= exp_this_year else d.year + 1
        exp_date = expiry_lookup[(cy, mm)]
        return f"{symbol_prefix}{cy}{mm:02d}", cy, exp_date

    assigned = full_df.apply(assign_contract_fields, axis=1)
    full_df["contract"] = [a[0] for a in assigned]
    full_df["c_year"] = [a[1] for a in assigned]
    full_df["c_month"] = full_df["contract_month"].astype(int)
    full_df["expiry_date"] = [a[2] for a in assigned]
    full_df["days_to_expiry"] = (full_df["expiry_date"] - full_df["date"]).dt.days

    cols = ["date", "contract", "c_year", "c_month", "open", "high", "low", "close", "volume", "hold", "expiry_date", "days_to_expiry"]
    master_df = full_df[cols].sort_values(["date", "contract"]).drop_duplicates(subset=["date", "contract"])

    os.makedirs(save_dir, exist_ok=True)
    master_df.to_csv(master_path, index=False, encoding="utf-8-sig")

    has_hold = (master_df["hold"] > 0).any()
    rank_mode = "持仓量(hold)" if has_hold else "成交量(volume) [兼容无持仓量导出]"
    sample_contracts = sorted(master_df["contract"].unique())

    print("-" * 76)
    print(f"✅ [{symbol_prefix}] 转换完成！主力判定模式：{rank_mode}")
    print(f"   数据区间：{master_df['date'].min().strftime('%Y-%m-%d')} 至 {master_df['date'].max().strftime('%Y-%m-%d')} | 独立合约：{len(sample_contracts)} 个 | 总行数：{len(master_df)} 条")
    print(f"   合约范围：{sample_contracts[0]} ~ {sample_contracts[-1]}")
    print(f"   输出文件：{os.path.basename(master_path)}")
    print(f"   完整路径：{abs_master_path}")
    print("-" * 76)


def scan_and_convert_all(force_rebuild=False):
    os.makedirs(INPUT_DIR, exist_ok=True)
    all_files = sorted(
        glob.glob(os.path.join(INPUT_DIR, "*.xls*")) +
        glob.glob(os.path.join(INPUT_DIR, "*.txt"))
    )

    if not all_files:
        print(f"⚠️ 目录 {os.path.abspath(INPUT_DIR)} 下暂时没有任何 .xls 或 .txt 文件。")
        return

    grouped = {}
    ignored = []
    for fp in all_files:
        sym, mm = parse_filename_info(fp)
        if sym and mm:
            grouped.setdefault(sym, []).append((fp, mm))
        else:
            ignored.append(os.path.basename(fp))

    print("=" * 76)
    print(f"【中金/通达信导出文件批量自动转换器】")
    print(f"扫描目录：{os.path.abspath(INPUT_DIR)} (共发现 {len(grouped)} 个品种，{sum(len(v) for v in grouped.values())} 个有效合约文件)")
    if ignored:
        print(f"自动跳过非具体月份文件：{', '.join(ignored)}")
    print("=" * 76)

    for sym in sorted(grouped.keys()):
        process_single_symbol(sym, grouped[sym], force_rebuild=force_rebuild)

    print("\n🎉 所有目录内品种检查与转换完毕！")


if __name__ == "__main__":
    force = "--force" in sys.argv
    scan_and_convert_all(force_rebuild=force)