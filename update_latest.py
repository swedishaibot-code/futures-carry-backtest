import os
import sys
import time
import shutil
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
import akshare as ak
import pandas as pd
from step1_download_exchange import CATALOG, get_symbol_dir

MAX_SYMBOL_WORKERS = 4
MAX_CONTRACT_WORKERS = 2
_api_semaphore = threading.Semaphore(MAX_SYMBOL_WORKERS * MAX_CONTRACT_WORKERS)


def _fetch_single_contract_sina(symbol_prefix, market, code):
    """带并发信号量与轻量重试的单合约拉取"""
    mm = int(code[-2:])
    with _api_semaphore:
        df = None
        for attempt in range(2):
            try:
                df = ak.futures_zh_daily_sina(symbol=code)
                break
            except Exception:
                if market == "CZCE":
                    try:
                        code_3 = f"{symbol_prefix}{code[-3:]}"
                        df = ak.futures_zh_daily_sina(symbol=code_3)
                        break
                    except Exception:
                        pass
                time.sleep(0.3 * (attempt + 1))
        time.sleep(0.08)

    if df is not None and not df.empty:
        df["date"] = pd.to_datetime(df["date"])
        for col in ["open", "high", "low", "close", "volume", "hold"]:
            df[col] = pd.to_numeric(df[col], errors="coerce").fillna(0)
        df["raw_code"] = code
        df["contract_month"] = mm
        return df
    return None


def incremental_update_sina(symbol_prefix, market):
    """安全增量更新：自动备份原文件 + 保留历史底库 + 兼容无持仓量(中金)底库"""
    save_dir = get_symbol_dir(symbol_prefix)
    master_path = os.path.join(save_dir, f"{symbol_prefix}_ALL_HISTORY.csv")

    if not os.path.exists(master_path) or os.path.getsize(master_path) < 100:
        return f"⚠️ [{symbol_prefix}] 无有效历史底库，跳过"

    old_df = pd.read_csv(master_path)
    if old_df.empty:
        return f"⚠️ [{symbol_prefix}] 历史底库为空，跳过"

    # 写入前自动备份，防止任何意外覆盖
    shutil.copy2(master_path, master_path + ".bak")

    old_df["date"] = pd.to_datetime(old_df["date"])
    old_df["expiry_date"] = pd.to_datetime(old_df["expiry_date"])
    old_df["hold"] = pd.to_numeric(old_df["hold"], errors="coerce").fillna(0)
    old_max_date = old_df["date"].max()
    is_volume_only_base = not (old_df["hold"] > 0).any()

    now = pd.Timestamp.now()
    yy_list = [f"{now.year % 100:02d}", f"{(now.year + 1) % 100:02d}"]
    codes_4 = [f"{symbol_prefix}{yy}{m:02d}" for yy in yy_list for m in range(1, 13)]

    new_dfs = []
    with ThreadPoolExecutor(max_workers=MAX_CONTRACT_WORKERS) as inner_pool:
        futures = [inner_pool.submit(_fetch_single_contract_sina, symbol_prefix, market, c) for c in codes_4]
        for fut in as_completed(futures):
            res = fut.result()
            if res is not None:
                new_dfs.append(res)

    if not new_dfs:
        return f"⚠️ [{symbol_prefix}] 未拉取到新行情，保留原数据"

    raw_new = pd.concat(new_dfs, ignore_index=True)
    all_tdays = sorted(set(old_df["date"]).union(set(raw_new["date"])))
    td_series = pd.Series(all_tdays)

    split_list = []
    for (raw_code, mm), group in raw_new.groupby(["raw_code", "contract_month"]):
        group = group.sort_values("date").drop_duplicates(subset=["date"]).copy()
        group["cycle_id"] = (group["date"].diff().dt.days > 200).cumsum()

        for _, sub_df in group.groupby("cycle_id"):
            last_date = sub_df["date"].max()
            real_year = last_date.year + (1 if last_date.month == 12 and mm == 1 else 0)
            unique_contract = f"{symbol_prefix}{real_year}{mm:02d}"

            if market in ("SHFE", "INE"):
                target_15 = pd.Timestamp(year=real_year, month=mm, day=15)
                future_tdays = td_series[td_series >= target_15].tolist()
                if future_tdays:
                    expiry_date = future_tdays[0]
                else:
                    bdays = pd.bdate_range(start=target_15, end=pd.Timestamp(year=real_year, month=mm, day=25))
                    expiry_date = bdays[0] if len(bdays) > 0 else target_15
            else:
                m_days = td_series[(td_series.dt.year == real_year) & (td_series.dt.month == mm)].tolist()
                if len(m_days) >= 10:
                    expiry_date = m_days[9]
                else:
                    bdays = pd.bdate_range(start=f"{real_year}-{mm:02d}-01", end=f"{real_year}-{mm:02d}-28")
                    expiry_date = bdays[9] if len(bdays) >= 10 else pd.Timestamp(year=real_year, month=mm, day=15)

            sub_df = sub_df.copy()
            sub_df["contract"] = unique_contract
            sub_df["c_year"] = real_year
            sub_df["c_month"] = mm
            sub_df["expiry_date"] = expiry_date
            sub_df["days_to_expiry"] = (sub_df["expiry_date"] - sub_df["date"]).dt.days
            if is_volume_only_base:
                sub_df["hold"] = 0
            cols = ["date", "contract", "c_year", "c_month", "open", "high", "low", "close", "volume", "hold", "expiry_date", "days_to_expiry"]
            split_list.append(sub_df[cols])

    if not split_list:
        return f"⚠️ [{symbol_prefix}] 无有效拆分记录"

    new_formatted = pd.concat(split_list, ignore_index=True)
    # 仅追加比原历史库更新或近期的记录，绝不破坏早期中金历史
    merged_df = pd.concat([old_df, new_formatted], ignore_index=True)
    merged_df = merged_df.sort_values(["date", "contract"]).drop_duplicates(subset=["date", "contract"], keep="last")

    # 安全校验：合并后的行数绝不能少于原文件行数
    if len(merged_df) < len(old_df):
        return f"⚠️ [{symbol_prefix}] 合并后行数异常缩小，已自动中止写入并保留原文件"

    merged_df.to_csv(master_path, index=False, encoding="utf-8-sig")

    msg = f"✅ [{symbol_prefix:<3}] 更新完成 | 区间: {merged_df['date'].min().strftime('%Y-%m-%d')} ~ {merged_df['date'].max().strftime('%Y-%m-%d')} (原最新: {old_max_date.strftime('%Y-%m-%d')})"
    print(msg)
    return msg


def update_all(target_codes=None, progress_callback=None):
    candidates = target_codes if target_codes else list(CATALOG.keys())
    valid_tasks = []
    for sym in candidates:
        if sym not in CATALOG:
            continue
        master_path = os.path.join(get_symbol_dir(sym), f"{sym}_ALL_HISTORY.csv")
        if os.path.exists(master_path):
            cn_name, market, _ = CATALOG[sym]
            valid_tasks.append((sym, cn_name, market))

    total = len(valid_tasks)
    if total == 0:
        return

    if progress_callback:
        progress_callback(0, total, valid_tasks[0][0], valid_tasks[0][1])

    done_count = 0
    with ThreadPoolExecutor(max_workers=MAX_SYMBOL_WORKERS) as outer_pool:
        future_to_info = {
            outer_pool.submit(incremental_update_sina, sym, market): (sym, cn_name)
            for sym, cn_name, market in valid_tasks
        }
        for fut in as_completed(future_to_info):
            sym, cn_name = future_to_info[fut]
            done_count += 1
            try:
                fut.result()
            except Exception as e:
                print(f"❌ [{sym}] 更新异常: {e}")

            if progress_callback:
                progress_callback(done_count, total, sym, cn_name)


if __name__ == "__main__":
    t0 = time.time()
    targets = [s.strip().upper() for s in sys.argv[1:] if s.strip()]
    update_all(targets if targets else None)
    print(f"\n⏱️ 全部增量更新耗时: {time.time() - t0:.1f} 秒")
