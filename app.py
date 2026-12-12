import os
import glob
import hmac
import time
import datetime
from concurrent.futures import ThreadPoolExecutor, as_completed
import streamlit as st
import pandas as pd
import plotly.graph_objects as go
from plotly.subplots import make_subplots

from step2_backtest import SYMBOL_SPECS, DATA_ROOT, get_exact_roll_date_map
from convert_zhongjin import scan_and_convert_all
from update_latest import update_all

CACHE_DIR = os.path.join(DATA_ROOT, ".cache_parquet")
os.makedirs(CACHE_DIR, exist_ok=True)

# 永久有效账号名单（包含你自己的账号 xuan，以及原有老客户账号；如需增删永久账号，可直接在 Secrets 的 [lifetime_users] 配置）
DEFAULT_LIFETIME_USERS = {
    "xuan",
}

st.set_page_config(
    page_title="商品合约结构历史回测工作台 | Nordic Capital Notes",
    page_icon="📈",
    layout="wide"
)


# ================= 账号密码与按月订阅鉴权模块 =================
def _parse_expire_date(raw_val):
    """将到期日字符串（YYYY-MM-DD）解析为 date 对象；空值或 'forever'/'permanent' 视为永久"""
    if raw_val is None:
        return None
    s = str(raw_val).strip()
    if not s or s.lower() in {"forever", "permanent", "lifetime", "none", "null"}:
        return None
    try:
        return datetime.date.fromisoformat(s)
    except ValueError:
        return None


def get_auth_config():
    """
    仅从 Streamlit Secrets 读取账号密码、订阅到期日与永久白名单：
    - [users]：username = "password"
    - [subscriptions]：username = "YYYY-MM-DD"（有到期日按月/按期控制；未写或永久名单内则永久有效）
    - [lifetime_users]：username = true（可选，额外补充永久有效账号）
    """
    users_map = {}
    subs_map = {}
    lifetime_set = set(DEFAULT_LIFETIME_USERS)

    try:
        if "users" in st.secrets:
            users_map = {str(k).strip(): str(v) for k, v in dict(st.secrets["users"]).items()}
        if "subscriptions" in st.secrets:
            subs_map = {str(k).strip(): str(v).strip() for k, v in dict(st.secrets["subscriptions"]).items()}
        if "lifetime_users" in st.secrets:
            for k, v in dict(st.secrets["lifetime_users"]).items():
                uname = str(k).strip()
                if bool(v):
                    lifetime_set.add(uname)
                else:
                    lifetime_set.discard(uname)
    except Exception:
        pass

    return users_map, subs_map, lifetime_set


def evaluate_user_access(username, users_db, subs_db, lifetime_set, today):
    """
    返回 (is_valid, status_msg, expire_date)
    - expire_date 为 None 表示永久有效
    """
    if username not in users_db:
        return False, "账号不存在或未授权。", None

    if username in lifetime_set:
        return True, "永久有效", None

    raw_exp = subs_db.get(username, "")
    exp_date = _parse_expire_date(raw_exp)
    if exp_date is None:
        # 未设置具体到期日的既有账号，视为永久有效（兼容原有老客户）
        return True, "永久有效", None

    if today > exp_date:
        return False, f"您的订阅已于 {exp_date} 到期，如需继续使用请联系客服续费。", exp_date

    rem_days = (exp_date - today).days
    return True, f"有效期至 {exp_date}（剩 {rem_days} 天）", exp_date


def check_authentication():
    """渲染登录门禁页；校验独立账号密码与订阅有效期"""
    users_db, subs_db, lifetime_set = get_auth_config()
    today = datetime.date.today()

    if st.session_state.get("authenticated", False):
        curr_user = st.session_state.get("current_user", "")
        ok, msg, exp_date = evaluate_user_access(curr_user, users_db, subs_db, lifetime_set, today)
        if not ok:
            st.session_state["authenticated"] = False
            st.session_state.pop("current_user", None)
            st.session_state.pop("current_access_label", None)
            st.session_state.pop("current_expire_date", None)
            st.session_state["auth_error"] = msg
        else:
            st.session_state["current_access_label"] = msg
            st.session_state["current_expire_date"] = exp_date
            return True

    st.markdown("<br>", unsafe_allow_html=True)
    _, center_col, _ = st.columns([1, 1.3, 1])

    with center_col:
        st.markdown("## 🔐 商品合约结构历史回测工作台")
        st.caption("授权账号专用访问入口 · 请输入您的独立账号与密码")

        auth_err = st.session_state.pop("auth_error", None)
        if auth_err:
            st.warning(f"⏳ {auth_err}")

        with st.form("login_form", clear_on_submit=False):
            username = st.text_input("授权账号", placeholder="请输入分配的独立账号").strip()
            password = st.text_input("访问密码", type="password", placeholder="请输入访问密码")
            submitted = st.form_submit_button("登 录 系 统", width="stretch", type="primary")

            if submitted:
                if not users_db:
                    st.error("❌ 系统尚未配置有效账号，请联系管理员。")
                elif username in users_db and hmac.compare_digest(str(password), str(users_db[username])):
                    ok, msg, exp_date = evaluate_user_access(username, users_db, subs_db, lifetime_set, today)
                    if ok:
                        st.session_state["authenticated"] = True
                        st.session_state["current_user"] = username
                        st.session_state["current_access_label"] = msg
                        st.session_state["current_expire_date"] = exp_date
                        st.rerun()
                    else:
                        st.error(f"❌ {msg}")
                else:
                    st.error("❌ 账号或密码错误，请核对后重试。")

    return False


if not check_authentication():
    st.stop()


# ================= 顶部标题 =================
st.title("📈 商品合约结构历史回测工作台")

# ================= 扫描本地可用品种 =================
local_files = sorted(glob.glob(os.path.join(DATA_ROOT, "futures_data_*", "*_ALL_HISTORY.csv")))
available_codes = [os.path.basename(fp).replace("_ALL_HISTORY.csv", "").upper() for fp in local_files]

if not available_codes:
    st.error("未在 ./data/ 目录下检测到任何历史数据文件！")
    st.stop()

code_labels = {c: SYMBOL_SPECS.get(c, (c, 10, 5000))[0] for c in available_codes}


def _read_code_latest_date(code):
    """读取单个品种历史 CSV 的最大交易日期"""
    fp = os.path.join(DATA_ROOT, f"futures_data_{code}", f"{code}_ALL_HISTORY.csv")
    if not os.path.exists(fp):
        return None
    try:
        tail_df = pd.read_csv(fp, usecols=["date"]).tail(200)
        if not tail_df.empty:
            d_max = pd.to_datetime(tail_df["date"], errors="coerce").max()
            if pd.notna(d_max):
                return d_max.date()
    except Exception:
        try:
            full_d = pd.to_datetime(pd.read_csv(fp, usecols=["date"])["date"], errors="coerce").max()
            if pd.notna(full_d):
                return full_d.date()
        except Exception:
            pass
    return None


def _format_eta(remaining_sec):
    """将剩余秒数格式化为易读中文"""
    if remaining_sec <= 1:
        return "不到 1 秒"
    sec_int = int(round(remaining_sec))
    if sec_int < 60:
        return f"约 {sec_int} 秒"
    mins, secs = divmod(sec_int, 60)
    if mins < 60:
        return f"约 {mins} 分 {secs:02d} 秒"
    hours, mins = divmod(mins, 60)
    return f"约 {hours} 小时 {mins:02d} 分"


@st.cache_data(show_spinner=False)
def get_data_freshness_status(codes_tuple, mtimes_tuple):
    """快速读取各品种历史文件尾部日期，统计最新交易日与距今天数"""
    latest_dates_per_code = {}
    for code, _ in zip(codes_tuple, mtimes_tuple):
        d_val = _read_code_latest_date(code)
        if d_val is not None:
            latest_dates_per_code[code] = d_val

    if not latest_dates_per_code:
        return None, 0, 0, {}

    market_latest_date = max(latest_dates_per_code.values())
    lag_days = max(0, (datetime.date.today() - market_latest_date).days)
    behind_count = sum(1 for d in latest_dates_per_code.values() if d < market_latest_date)
    return market_latest_date, lag_days, behind_count, latest_dates_per_code


# ================= 侧边栏：全局共享策略与资金参数 =================
with st.sidebar:
    user_col1, user_col2 = st.columns([2.2, 1])
    user_col1.markdown(f"👤 当前用户：**`{st.session_state.get('current_user', 'VIP')}`**")
    access_label = st.session_state.get("current_access_label", "")
    if access_label:
        user_col1.caption(access_label)
    if user_col2.button("退出", width="stretch"):
        st.session_state["authenticated"] = False
        st.session_state.pop("current_user", None)
        st.session_state.pop("current_access_label", None)
        st.session_state.pop("current_expire_date", None)
        st.rerun()

    st.divider()
    st.header("⚙️ 全局策略参数（单品种 & 汇总共用）")

    strategy_dir = st.radio(
        "1. 交易方向模式（多 / 空）",
        options=["discount_long", "premium_short"],
        format_func=lambda x: "贴水做多 (远月低于近月买入)" if x == "discount_long" else "升水做空 (远月高于近月卖出)"
    )

    threshold_pct = st.slider("2. 开仓年化升贴水阈值 (%)", min_value=2.0, max_value=40.0, value=10.0, step=1.0) / 100.0
    close_pct = st.slider("3. 平仓年化升贴水阈值 (%)", min_value=-5.0, max_value=5.0, value=0.0, step=0.5) / 100.0
    roll_days = st.number_input("4. 交割前1月倒数第几个交易日挪仓", min_value=1, max_value=15, value=5)

    st.divider()
    st.subheader("💰 资金与杠杆参数")
    margin_rate = st.slider("5. 保证金比例 (%)", min_value=5, max_value=30, value=15) / 100.0
    lots = st.number_input("每次交易手数（单品种绝对盈亏用）", min_value=1, value=1)

    # ================= 数据更新与同步控制区 =================
    st.divider()
    st.subheader("📡 行情数据增量更新")

    fresh_mtimes = tuple(
        os.path.getmtime(os.path.join(DATA_ROOT, f"futures_data_{c}", f"{c}_ALL_HISTORY.csv"))
        for c in available_codes
        if os.path.exists(os.path.join(DATA_ROOT, f"futures_data_{c}", f"{c}_ALL_HISTORY.csv"))
    )
    market_latest_date, lag_days, behind_count, dates_map = get_data_freshness_status(tuple(available_codes), fresh_mtimes)

    if market_latest_date is not None:
        behind_note = f"，另有 {behind_count} 个品种滞后" if behind_count > 0 else "（全品种对齐）"
        if lag_days <= 1:
            st.success(f"✅ 最新数据日期：**`{market_latest_date}`**（距今 {lag_days} 天{behind_note}）")
        elif lag_days <= 4:
            st.warning(f"⚠️ 最新数据日期：**`{market_latest_date}`**（已 **{lag_days} 天**未更新{behind_note}，建议刷新）")
        else:
            st.error(f"🚨 最新数据日期：**`{market_latest_date}`**（已 **{lag_days} 天**未更新{behind_note}，请尽快刷新！）")
    else:
        st.info("ℹ️ 暂无法识别本地行情最新日期")

    skip_up_to_date = st.checkbox("⏭️ 跳过已对齐最新日的品种", value=True)
    force_all_refresh = st.checkbox("🔁 强制全量重刷所有品种（忽略已有日期）", value=False)

    if st.button("🔄 一键刷新行情数据", width="stretch"):
        target_today = datetime.date.today()
        ref_date = market_latest_date if (skip_up_to_date and not force_all_refresh and market_latest_date is not None) else None

        if force_all_refresh or not skip_up_to_date or ref_date is None:
            codes_to_update = list(available_codes)
            skipped_count = 0
        else:
            codes_to_update = []
            skipped_count = 0
            for c in available_codes:
                c_date = dates_map.get(c)
                if c_date is not None and (c_date >= ref_date or c_date >= target_today):
                    skipped_count += 1
                else:
                    codes_to_update.append(c)

        if not codes_to_update:
            st.info(f"✅ 所有 {len(available_codes)} 个品种均已对齐最新日期（`{market_latest_date}`），无需重复刷新！如需重刷请勾选「强制全量重刷」。")
        else:
            progress_bar = st.progress(0, text=f"正在准备更新 {len(codes_to_update)} 个品种（已跳过 {skipped_count} 个）...")
            start_ts = time.monotonic()
            total_u = len(codes_to_update)

            def on_batch_progress(done, total, sym, cn_name):
                actual_total = total if total > 0 else total_u
                pct = min(100, int(done / actual_total * 100)) if actual_total > 0 else 100
                elapsed = time.monotonic() - start_ts

                if done <= 0 or done >= actual_total:
                    eta_str = "即将完成" if done >= actual_total else "正在估算剩余时间..."
                else:
                    avg_sec = elapsed / done
                    eta_str = _format_eta(avg_sec * (actual_total - done))

                if done < actual_total:
                    progress_bar.progress(
                        pct,
                        text=f"进度: {done}/{actual_total}（跳过 {skipped_count}）| 当前: {sym} ({cn_name}) | 预计剩余: {eta_str}"
                    )
                else:
                    progress_bar.progress(
                        100,
                        text=f"✅ 更新完成: {actual_total}/{actual_total} 个品种（跳过 {skipped_count} 个，耗时 {_format_eta(elapsed)}）"
                    )

            update_all(codes_to_update, progress_callback=on_batch_progress)
            st.cache_data.clear()
            st.session_state.pop("multi_summary_store", None)
            st.success(f"增量刷新完成！本次更新 {len(codes_to_update)} 个品种，跳过 {skipped_count} 个已最新品种。")
            st.rerun()

    if os.path.exists("./zhongjin"):
        if st.button("📂 扫描并转换 zhongjin/ 新导出文件", width="stretch"):
            with st.spinner("正在扫描转换本地中金导出文件..."):
                scan_and_convert_all(force_rebuild=False)
                st.cache_data.clear()
            st.session_state.pop("multi_summary_store", None)
            st.success("扫描转换完成！")
            st.rerun()


# ================= 双层持久化数据加载与核心计算缓存 =================
@st.cache_data(show_spinner=False)
def load_symbol_data(code, file_mtime):
    """优先读取本地持久化 parquet 缓存（跨休眠/重启秒读），无缓存时解析 CSV 并落盘"""
    fp = os.path.join(DATA_ROOT, f"futures_data_{code}", f"{code}_ALL_HISTORY.csv")
    pq_fp = os.path.join(CACHE_DIR, f"{code}_{int(file_mtime)}.parquet")

    if os.path.exists(pq_fp):
        try:
            return pd.read_parquet(pq_fp)
        except Exception:
            pass

    df = pd.read_csv(fp)
    df["date"] = pd.to_datetime(df["date"])
    df["expiry_date"] = pd.to_datetime(df["expiry_date"])
    df["hold"] = pd.to_numeric(df["hold"], errors="coerce").fillna(0)
    df["volume"] = pd.to_numeric(df["volume"], errors="coerce").fillna(0)
    df["close"] = pd.to_numeric(df["close"], errors="coerce").fillna(0)
    df = df[df["close"] > 0].copy()

    for old_pq in glob.glob(os.path.join(CACHE_DIR, f"{code}_*.parquet")):
        if old_pq != pq_fp:
            try:
                os.remove(old_pq)
            except Exception:
                pass

    try:
        df.to_parquet(pq_fp, index=False)
    except Exception:
        pass
    return df


def _core_backtest_engine(df, strategy_dir, threshold_pct, close_pct, roll_days, multiplier, margin_rate, lots, min_dom_hold):
    """优化后的回测计算内核：减少循环内重复 DataFrame 构造与过滤开销"""
    if df.empty:
        return pd.DataFrame(), pd.DataFrame(), False

    use_hold = bool((df["hold"] > 0).any())
    min_near_val = 500 if use_hold else max(500, int(min_dom_hold * 0.1))

    clean_df = df[(df["volume"] > 0) & (df["close"] > 0)]
    if clean_df.empty:
        return pd.DataFrame(), pd.DataFrame(), use_hold

    trading_days = sorted(df["date"].unique())
    roll_date_map = get_exact_roll_date_map(df, trading_days, roll_days)

    work_df = df[["date", "contract", "close", "expiry_date", "days_to_expiry", "volume", "hold"]].copy()
    work_df["roll_date"] = work_df["contract"].map(roll_date_map)
    all_groups = dict(tuple(work_df.groupby("date")))

    clean_work = work_df[(work_df["volume"] > 0) & (work_df["close"] > 0)]
    valid_groups = dict(tuple(clean_work.groupby("date")))

    dir_sign = -1 if strategy_dir == "premium_short" else 1
    dir_label = "做空" if dir_sign == -1 else "做多"

    pos_contract, entry_price, entry_date, entry_spread_ann = None, 0.0, None, 0.0
    cum_pnl, cum_nominal_ret, cum_margin_ret = 0.0, 0.0, 0.0
    trades, daily_records = [], []

    for current_date in trading_days:
        date_str = current_date.strftime("%Y-%m-%d")
        raw_day = all_groups.get(current_date)
        v_day = valid_groups.get(current_date)

        price_map = {}
        roll_map_today = {}
        if raw_day is not None and not raw_day.empty:
            for row in raw_day.itertuples(index=False):
                c_code = row.contract
                price_map[c_code] = float(row.close)
                roll_map_today[c_code] = row.roll_date

        if v_day is None or v_day.empty:
            daily_records.append({
                "date": current_date,
                "cum_pnl": cum_pnl,
                "cum_nominal_ret": cum_nominal_ret * 100,
                "cum_margin_ret": cum_margin_ret * 100,
                "position": pos_contract or "空仓"
            })
            continue

        near_candidates = []
        dom_candidates = []
        for row in v_day.itertuples(index=False):
            r_val = float(row.hold) if use_hold else float(row.volume)
            if row.expiry_date > current_date and r_val >= min_near_val:
                near_candidates.append((row.expiry_date, row.contract, float(row.close), int(row.days_to_expiry)))
            if row.roll_date >= current_date and r_val >= min_dom_hold:
                dom_candidates.append((r_val, row.contract, float(row.close), int(row.days_to_expiry)))

        if not near_candidates or not dom_candidates:
            daily_records.append({
                "date": current_date,
                "cum_pnl": cum_pnl,
                "cum_nominal_ret": cum_nominal_ret * 100,
                "cum_margin_ret": cum_margin_ret * 100,
                "position": pos_contract or "空仓"
            })
            continue

        near_candidates.sort(key=lambda x: x[0])
        dom_candidates.sort(key=lambda x: x[0], reverse=True)

        _, near_contract, near_price, near_days = near_candidates[0]
        _, dom_contract, dom_price, dom_days = dom_candidates[0]

        if dom_contract == near_contract or (dom_days - near_days) <= 0 or near_price <= 0 or dom_price <= 0:
            spread_ann = 0.0
        else:
            spread_ann = ((dom_price - near_price) / near_price) * (365.0 / (dom_days - near_days))

        def close_pos(c_code, exit_p, reason):
            nonlocal cum_pnl, cum_nominal_ret, cum_margin_ret, pos_contract
            if entry_price <= 0 or exit_p <= 0:
                pos_contract = None
                return
            pnl = (exit_p - entry_price) * multiplier * lots * dir_sign
            notional = entry_price * multiplier * lots
            nom_r = (pnl / notional) if notional > 0 else 0.0
            mar_r = (pnl / (notional * margin_rate)) if (notional * margin_rate) > 0 else 0.0
            cum_pnl += pnl
            cum_nominal_ret += nom_r
            cum_margin_ret += mar_r
            trades.append({
                "开仓日期": entry_date.strftime("%Y-%m-%d"),
                "平仓日期": date_str,
                "交易合约": c_code,
                "方向": dir_label,
                "开仓价": round(entry_price, 2),
                "平仓价": round(exit_p, 2),
                "开仓年化升贴水(%)": round(entry_spread_ann * 100, 2),
                "平仓年化升贴水(%)": round(spread_ann * 100, 2),
                "平仓原因": reason,
                "单笔盈亏(元)": round(pnl, 2),
                "总市值收益率(%)": round(nom_r * 100, 2),
                "保证金收益率(%)": round(mar_r * 100, 2),
                "累计盈亏(元)": round(cum_pnl, 2)
            })
            pos_contract = None

        is_open = (spread_ann <= -threshold_pct) if strategy_dir == "discount_long" else (spread_ann >= threshold_pct)
        is_close = (spread_ann >= close_pct) if strategy_dir == "discount_long" else (spread_ann <= close_pct)

        if pos_contract is not None and pos_contract in price_map:
            curr_p = price_map[pos_contract]
            curr_roll = roll_map_today[pos_contract]
            if is_close:
                close_pos(pos_contract, curr_p, f"升贴水回归({spread_ann*100:.2f}%)平仓")
            elif current_date >= curr_roll:
                old_c = pos_contract
                close_pos(old_c, curr_p, f"交割前1月倒数第{roll_days}日挪仓(至{dom_contract})")
                if dom_contract != old_c and dom_price > 0:
                    pos_contract = dom_contract
                    entry_price = dom_price
                    entry_date = current_date
                    entry_spread_ann = spread_ann

        if pos_contract is None and is_open and dom_price > 0:
            pos_contract = dom_contract
            entry_price = dom_price
            entry_date = current_date
            entry_spread_ann = spread_ann

        f_pnl, f_nom, f_mar = 0.0, 0.0, 0.0
        if pos_contract is not None and entry_price > 0 and pos_contract in price_map:
            cp = price_map[pos_contract]
            if cp > 0:
                f_pnl = (cp - entry_price) * multiplier * lots * dir_sign
                notional = entry_price * multiplier * lots
                f_nom = (f_pnl / notional) if notional > 0 else 0.0
                f_mar = (f_pnl / (notional * margin_rate)) if (notional * margin_rate) > 0 else 0.0

        daily_records.append({
            "date": current_date,
            "cum_pnl": cum_pnl + f_pnl,
            "cum_nominal_ret": (cum_nominal_ret + f_nom) * 100,
            "cum_margin_ret": (cum_margin_ret + f_mar) * 100,
            "position": pos_contract or "空仓"
        })

    return pd.DataFrame(trades), pd.DataFrame(daily_records), use_hold


@st.cache_data(show_spinner=False, max_entries=300)
def cached_single_backtest(code, file_mtime, start_d, end_d, strategy_dir, threshold_pct, close_pct, roll_days, multiplier, margin_rate, lots, min_dom_hold):
    raw_df = load_symbol_data(code, file_mtime)
    filtered_df = raw_df[(raw_df["date"].dt.date >= start_d) & (raw_df["date"].dt.date <= end_d)]
    return _core_backtest_engine(
        filtered_df, strategy_dir, threshold_pct, close_pct, roll_days, multiplier, margin_rate, lots, min_dom_hold
    )


# ================= 双标签页主界面 =================
tab_single, tab_multi = st.tabs(["📊 单品种深度回测", "🌐 全市场多品种汇总对比（同图无杠杆累计收益率）"])

# -------------------------------------------------------------------------
# TAB 1: 单品种深度回测
# -------------------------------------------------------------------------
with tab_single:
    sel_col1, sel_col2, sel_col3, sel_col4 = st.columns([2, 1, 1, 1])
    with sel_col1:
        selected_code = st.selectbox(
            "选择回测品种",
            options=available_codes,
            format_func=lambda x: f"{x} - {code_labels[x]}"
        )
    default_name, default_mult, default_hold = SYMBOL_SPECS.get(selected_code, (selected_code, 10, 5000))

    with sel_col2:
        multiplier = st.number_input("每手合约乘数", min_value=1, value=int(default_mult), key=f"mult_{selected_code}")
    with sel_col3:
        min_dom_hold = st.number_input("主力活跃门槛 (手)", min_value=100, value=int(default_hold), step=500, key=f"hold_{selected_code}")
    with sel_col4:
        st.markdown("<br>", unsafe_allow_html=True)
        if st.button(f"⚡ 刷新 {selected_code} 数据", width="stretch"):
            with st.spinner(f"正在拉取 {selected_code} 最新行情..."):
                update_all([selected_code])
                st.cache_data.clear()
            st.session_state.pop("multi_summary_store", None)
            st.rerun()

    load_status_box = st.empty()
    load_status_box.info(f"⏳ 正在加载 **{default_name} ({selected_code})** 历史行情底库，请稍候...")

    target_fp = os.path.join(DATA_ROOT, f"futures_data_{selected_code}", f"{selected_code}_ALL_HISTORY.csv")
    file_mtime = os.path.getmtime(target_fp) if os.path.exists(target_fp) else 0
    raw_df = load_symbol_data(selected_code, file_mtime)

    min_d, max_d = raw_df["date"].min().date(), raw_df["date"].max().date()

    col_d1, col_d2 = st.columns(2)
    start_d = col_d1.date_input(
        "单品种回测起始日期（默认最早合约日期）",
        value=min_d,
        min_value=min_d,
        max_value=max_d,
        key=f"single_start_{selected_code}"
    )
    end_d = col_d2.date_input(
        "单品种回测结束日期",
        value=max_d,
        min_value=min_d,
        max_value=max_d,
        key=f"single_end_{selected_code}"
    )

    load_status_box.info(f"⚙️ 正在计算 **{default_name} ({selected_code})** `{start_d}` 至 `{end_d}` 跨期升贴水回测...")
    trades_df, daily_df, use_hold = cached_single_backtest(
        selected_code, file_mtime, start_d, end_d, strategy_dir, threshold_pct, close_pct, roll_days, multiplier, margin_rate, lots, min_dom_hold
    )
    load_status_box.empty()

    st.caption(f"📊 当前品种 **{default_name}** 本地数据库覆盖区间：`{min_d}` 至 `{max_d}`（共 `{raw_df['contract'].nunique()}` 个独立合约 · 已启用共享缓存）")

    m1, m2, m3, m4, m5 = st.columns(5)
    win_rate = (trades_df["单笔盈亏(元)"] > 0).mean() * 100 if not trades_df.empty else 0.0
    hold_ratio = (daily_df["position"] != "空仓").mean() * 100 if not daily_df.empty else 0.0

    m1.metric("累计净盈亏 (元)", f"{daily_df['cum_pnl'].iloc[-1]:,.0f}" if not daily_df.empty else "0")
    m2.metric("总市值累计收益率", f"{daily_df['cum_nominal_ret'].iloc[-1]:.2f}%" if not daily_df.empty else "0%")
    m3.metric(f"保证金累计收益率 ({margin_rate*100:.0f}%)", f"{daily_df['cum_margin_ret'].iloc[-1]:.2f}%" if not daily_df.empty else "0%")
    m4.metric("交易笔数 / 胜率", f"{len(trades_df)} 笔 / {win_rate:.1f}%")
    m5.metric("主力识别模式 / 持仓占比", f"{'持仓量' if use_hold else '成交量'} / {hold_ratio:.1f}%")

    fig = make_subplots(
        rows=2, cols=1, shared_xaxes=True, vertical_spacing=0.08,
        subplot_titles=(f"{default_name} 累计净盈亏 ({lots}手/元)", "累计收益率曲线 (%)")
    )
    fig.add_trace(go.Scatter(x=daily_df["date"], y=daily_df["cum_pnl"], name="累计净盈亏(元)", line=dict(color="#1f77b4", width=2), fill="tozeroy"), row=1, col=1)
    fig.add_trace(go.Scatter(x=daily_df["date"], y=daily_df["cum_nominal_ret"], name="无杠杆总市值收益率(%)", line=dict(color="#2ca02c", width=2)), row=2, col=1)
    fig.add_trace(go.Scatter(x=daily_df["date"], y=daily_df["cum_margin_ret"], name="保证金收益率(%)", line=dict(color="#ff7f0e", width=2)), row=2, col=1)
    fig.update_layout(height=620, hovermode="x unified", margin=dict(l=20, r=20, t=40, b=20))
    st.plotly_chart(fig, width="stretch")

    st.subheader("📋 逐笔历史交易明细")
    if not trades_df.empty:
        csv_bytes = trades_df.to_csv(index=False, encoding="utf-8-sig").encode("utf-8-sig")
        st.download_button(
            label="⬇️ 下载完整交易明细 CSV",
            data=csv_bytes,
            file_name=f"trades_{selected_code}_{int(threshold_pct*100)}pct.csv",
            mime="text/csv"
        )
        st.dataframe(trades_df, width="stretch")
    else:
        st.info("当前参数组合下未触发任何交易，可尝试调低左侧「开仓年化升贴水阈值」。")

# -------------------------------------------------------------------------
# TAB 2: 全市场多品种汇总对比（带逐品种实时进度条）
# -------------------------------------------------------------------------
with tab_multi:
    st.markdown(
        "💡 **统一起跑线规则**：所有品种均从您设定的「汇总起始时间」当天**从 `0.00%` 重新开始累积无杠杆总市值收益率**（起始时间之前的历史收益不计入）；"
        "若某品种在起始时间之后才上市（如红枣 2019 年上市），则从其上市首个交易日起以 `0.00%` 起步参与横向对比。"
    )

    mc1, mc2, mc3 = st.columns([1.2, 1.2, 1.6])
    with mc1:
        multi_start_d = st.date_input(
            "📅 汇总图表起始时间",
            value=datetime.date(2020, 1, 1),
            min_value=datetime.date(1994, 1, 1),
            max_value=datetime.date.today(),
            key="multi_start"
        )
    with mc2:
        multi_end_d = st.date_input(
            "📅 汇总图表结束时间",
            value=datetime.date.today(),
            min_value=datetime.date(1994, 1, 1),
            max_value=datetime.date.today(),
            key="multi_end"
        )
    with mc3:
        select_all_toggle = st.checkbox("✅ 全选所有已入库品种", value=True)
        if select_all_toggle:
            chosen_multi_codes = available_codes
            st.caption(f"已自动纳入全部 **{len(chosen_multi_codes)}** 个商品品种（取消勾选可自定义挑选特定品种）")
        else:
            chosen_multi_codes = st.multiselect(
                "自定义选择要对比的品种",
                options=available_codes,
                default=available_codes[:10],
                format_func=lambda x: f"{x} - {code_labels[x]}"
            )

    plot_top_n = st.selectbox(
        "📈 图表展示线条数量（加快浏览器渲染，下方排行榜仍统计全部选中品种）",
        options=[15, 30, 999],
        index=0,
        format_func=lambda x: "显示收益排名前 15 个品种 + 等权平均线（推荐，最快）" if x == 15 else ("显示前 30 个品种 + 等权平均线" if x == 30 else "显示全部已选品种（线条较多，渲染较慢）")
    )

    if not chosen_multi_codes:
        st.warning("请至少选择一个商品品种进行汇总对比。")
    else:
        valid_tasks = [
            (code, os.path.getmtime(os.path.join(DATA_ROOT, f"futures_data_{code}", f"{code}_ALL_HISTORY.csv")))
            for code in chosen_multi_codes
            if os.path.exists(os.path.join(DATA_ROOT, f"futures_data_{code}", f"{code}_ALL_HISTORY.csv"))
        ]

        params_sig = (multi_start_d, multi_end_d, strategy_dir, threshold_pct, close_pct, roll_days, margin_rate)
        store = st.session_state.setdefault("multi_summary_store", {})
        if store.get("params_sig") != params_sig:
            store["params_sig"] = params_sig
            store["items"] = {}

        cached_items = store["items"]
        missing_tasks = [
            (c, m) for (c, m) in valid_tasks
            if c not in cached_items or cached_items[c]["mtime"] != m
        ]

        if missing_tasks:
            total_m = len(missing_tasks)
            done_m = 0
            start_calc_ts = time.monotonic()
            prog_bar = st.progress(0, text=f"⏳ 正在准备计算 {total_m} 个品种...")

            def _run_one_symbol(task_item):
                c_code, f_mtime = task_item
                cname, mult_c, hold_c = SYMBOL_SPECS.get(c_code, (c_code, 10, 5000))
                t_df, d_df, u_hold = cached_single_backtest(
                    c_code, f_mtime, multi_start_d, multi_end_d,
                    strategy_dir, threshold_pct, close_pct, roll_days, mult_c, margin_rate, 1, hold_c
                )
                if d_df is None or d_df.empty:
                    return c_code, None
                slim_d = d_df[["date", "cum_nominal_ret", "cum_margin_ret", "position"]].copy()
                return c_code, {
                    "mtime": f_mtime,
                    "code": c_code,
                    "cname": cname,
                    "slim_d": slim_d,
                    "start_str": d_df["date"].min().strftime("%Y-%m-%d"),
                    "end_str": d_df["date"].max().strftime("%Y-%m-%d"),
                    "final_nom": float(d_df["cum_nominal_ret"].iloc[-1]),
                    "final_mar": float(d_df["cum_margin_ret"].iloc[-1]),
                    "trade_count": int(len(t_df)),
                    "win_rate": float((t_df["单笔盈亏(元)"] > 0).mean() * 100) if not t_df.empty else 0.0,
                    "hold_ratio": float((d_df["position"] != "空仓").mean() * 100),
                    "use_hold": bool(u_hold)
                }

            with ThreadPoolExecutor(max_workers=2) as pool:
                fut_map = {pool.submit(_run_one_symbol, t): t[0] for t in missing_tasks}
                for fut in as_completed(fut_map):
                    c_code = fut_map[fut]
                    done_m += 1
                    cname = code_labels.get(c_code, c_code)
                    pct = int(done_m / total_m * 100) if total_m > 0 else 100
                    elapsed_calc = time.monotonic() - start_calc_ts
                    if done_m <= 0 or done_m >= total_m:
                        eta_calc_str = "即将完成" if done_m >= total_m else "正在估算剩余时间..."
                    else:
                        eta_calc_str = _format_eta((elapsed_calc / done_m) * (total_m - done_m))

                    prog_bar.progress(
                        pct,
                        text=f"⏳ 正在计算: {done_m} / {total_m}（刚完成：{c_code} - {cname}）| 预计剩余: {eta_calc_str}"
                    )
                    try:
                        _, rec = fut.result()
                        if rec is not None:
                            cached_items[c_code] = rec
                    except Exception:
                        pass

            prog_bar.progress(100, text=f"✅ 本次 {total_m} 个品种计算完成，正在生成图表与排行榜...")
            prog_bar.empty()

        multi_results = [cached_items[c] for c, _ in valid_tasks if c in cached_items]

        summary_rows = []
        equal_weight_series_list = []
        item_by_code = {}

        for item in multi_results:
            code = item["code"]
            item_by_code[code] = item
            s_ret = item["slim_d"].set_index("date")["cum_nominal_ret"].rename(code)
            equal_weight_series_list.append(s_ret)

            summary_rows.append({
                "品种代码": code,
                "品种名称": item["cname"],
                "区间起始日": item["start_str"],
                "区间结束日": item["end_str"],
                "无杠杆累计总市值收益率(%)": round(item["final_nom"], 2),
                f"保证金累计收益率({margin_rate*100:.0f}%)": round(item["final_mar"], 2),
                "交易笔数": item["trade_count"],
                "胜率(%)": round(item["win_rate"], 1),
                "资金占用率(%)": round(item["hold_ratio"], 1),
                "主力判定": "持仓量" if item["use_hold"] else "成交量"
            })

        summary_df = pd.DataFrame(summary_rows)
        if not summary_df.empty:
            summary_df = summary_df.sort_values("无杠杆累计总市值收益率(%)", ascending=False).reset_index(drop=True)
            summary_df.index += 1

        fig_multi = go.Figure()
        if not summary_df.empty:
            codes_to_plot = summary_df["品种代码"].head(plot_top_n).tolist()
            for code in codes_to_plot:
                it = item_by_code[code]
                fig_multi.add_trace(go.Scatter(
                    x=it["slim_d"]["date"],
                    y=it["slim_d"]["cum_nominal_ret"],
                    mode="lines",
                    name=f"{it['cname']}",
                    line=dict(width=1.4),
                    opacity=0.82
                ))

        if equal_weight_series_list:
            combined_df = pd.concat(equal_weight_series_list, axis=1).ffill().fillna(0.0)
            eq_avg_series = combined_df.mean(axis=1)
            fig_multi.add_trace(go.Scatter(
                x=eq_avg_series.index,
                y=eq_avg_series.values,
                mode="lines",
                name="★ 全品种等权平均累计收益率 (%)",
                line=dict(color="#111111", width=3.5)
            ))

        fig_multi.add_hline(y=0, line_dash="dash", line_color="gray", line_width=1)
        dir_txt = "贴水做多" if strategy_dir == "discount_long" else "升水做空"
        fig_multi.update_layout(
            title=f"全市场 {len(summary_df)} 个品种无杠杆累计总市值收益率对比 ({multi_start_d} 至 {multi_end_d} | {dir_txt} | 开仓阈值 {threshold_pct*100:.0f}% | 平仓 {close_pct*100:.1f}% | 挪仓倒数第{roll_days}日)",
            xaxis_title="交易日期",
            yaxis_title="无杠杆累计总市值收益率 (%)",
            height=650,
            hovermode="x",
            legend=dict(orientation="v", yanchor="top", y=1, xanchor="left", x=1.01),
            margin=dict(l=20, r=180, t=50, b=20)
        )
        st.plotly_chart(fig_multi, width="stretch")

        if not summary_df.empty:
            st.subheader("🏆 全品种区间无杠杆收益率横向排行榜")
            s1, s2, s3, s4 = st.columns(4)
            s1.metric("参与统计品种数", f"{len(summary_df)} 个")
            s2.metric("全品种平均累计收益率", f"{summary_df['无杠杆累计总市值收益率(%)'].mean():.2f}%")
            s3.metric("全品种中位数累计收益率", f"{summary_df['无杠杆累计总市值收益率(%)'].median():.2f}%")
            pos_ratio = (summary_df["无杠杆累计总市值收益率(%)"] > 0).mean() * 100
            s4.metric("区间正收益品种占比", f"{pos_ratio:.1f}%")

            csv_multi_bytes = summary_df.to_csv(index=True, index_label="排名", encoding="utf-8-sig").encode("utf-8-sig")
            st.download_button(
                label="⬇️ 导出全品种汇总对比排行榜 CSV",
                data=csv_multi_bytes,
                file_name=f"all_symbols_summary_{multi_start_d}_to_{multi_end_d}.csv",
                mime="text/csv"
            )
            st.dataframe(summary_df, width="stretch")

# ================= 页面右下角/底部署名 =================
st.divider()
st.markdown(
    "<div style='text-align: right; color: #666; font-size: 0.9em;'>"
    "策略研究与数据工具由 Nordic Capital Notes | 北欧资产配置笔记 提供支持 ｜ 微信公众号：<b>偶然成章</b>"
    "</div>",
    unsafe_allow_html=True
)