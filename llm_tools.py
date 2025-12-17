import akshare as ak
import pandas as pd
import os
import json
import datetime
import re

CSV_FILE_PATH = "./all_stock_list.csv"


def _get_code_helper(code, with_prefix=False):
    """
    统一处理股票代码格式。
    with_prefix=False -> 返回纯数字 "603019"
    with_prefix=True  -> 返回带前缀 "SH603019"
    """
    code = str(code).strip().upper()
    digits = "".join(re.findall(r"\d+", code))

    if len(digits) != 6:
        return None

    if not with_prefix:
        return digits

    # 简单的A股前缀判断规则
    if digits.startswith(('6', '9')):
        return f"SH{digits}"
    elif digits.startswith(('0', '3')):
        return f"SZ{digits}"
    elif digits.startswith(('4', '8')):
        return f"BJ{digits}"
    else:
        return digits


def update_stock_cache():
    """
    强制从 AkShare 联网拉取最新的 A 股列表，并保存到本地 CSV。
    """

    print("🔄 正在从网络拉取最新 A 股列表，这可能需要几秒钟...")
    try:
        # 获取 A 股所有股票的代码和名称
        df = ak.stock_info_a_code_name()

        # 强制将 'code' 列转换为字符串，防止保存时 000001 变成 1
        df['code'] = df['code'].astype(str)

        # 保存到 CSV，不保存索引
        df.to_csv(CSV_FILE_PATH, index=False, encoding='utf-8-sig')
        print(f"✅ 列表已更新并保存至: {CSV_FILE_PATH} (共 {len(df)} 条数据)")
        return df
    except Exception as e:
        print(f"❌ 拉取数据失败: {e}")
        return pd.DataFrame()


def search_stock_locally(keyword, force_update=False):
    """
    在本地 CSV 中进行模糊查询。

    参数:
    keyword (str): 搜索关键词，如 "中科" 或 "茅台"
    force_update (bool): 是否强制更新本地缓存

    返回:
    list: 包含匹配股票字典的列表，例如 [{'code': '603019', 'name': '中科曙光'}, ...]
    """

    # 1. 检查文件是否存在，或者是否要求强制更新
    if force_update or not os.path.exists(CSV_FILE_PATH):
        df = update_stock_cache()
    else:
        # 读取 CSV，重要：必须指定 code 列为字符串类型 (dtype)，否则 '000001' 会变成 1
        try:
            df = pd.read_csv(CSV_FILE_PATH, dtype={'code': str})
        except Exception:
            # 如果文件损坏，重新下载
            df = update_stock_cache()

    if df.empty:
        return "错误：无法获取股票列表数据"

    # 2. 执行模糊查询 (Case Insensitive: 忽略大小写，虽然中文一般不需要)
    # result 是一个新的 DataFrame
    result_df = df[df['name'].str.contains(keyword, na=False)]

    # 3. 格式化输出结果
    if result_df.empty:
        return []

    # 将结果转换为字典列表，方便 Agent 处理
    # records 格式: [{'code': '...', 'name': '...'}, {'code': '...', 'name': '...'}]
    return result_df.to_dict(orient='records')


def get_company_info(code):
    """
    获取上市公司基本资料（行业、主营业务、董事长等）。
    自动处理 SH/SZ 前缀。
    """
    print(f"🏢 正在查询 {code} 的公司资料...")

    symbol = _get_code_helper(code, True)
    try:
        # 调用 AkShare 接口
        df = ak.stock_individual_basic_info_xq(symbol=symbol)

        # --- 2. 数据清洗 (把 DataFrame 转成 字典) ---
        # 原始数据是 item, value 两列，我们需要转成 key: value 形式
        data_dict = dict(zip(df['item'], df['value']))

        # 我们只提取 LLM 需要的核心字段，避免 Token 浪费
        # 如果你想让它知道更多，可以在这里添加字段
        clean_info = {
            "公司名称": data_dict.get('org_name_cn'),
            "英文名称": data_dict.get('org_name_en'),
            "所属行业": data_dict.get('affiliate_industry'),  # 这里可能是一个字典字符串
            "主营业务": data_dict.get('main_operation_business'),
            "董事长": data_dict.get('chairman'),
            "员工人数": data_dict.get('staff_num'),
            "公司简介": data_dict.get('org_cn_introduction')[:200] + "..."  # 简介太长了，截取前200字
        }

        return json.dumps(clean_info, ensure_ascii=False)

    except Exception as e:
        return json.dumps({"error": f"查询公司资料失败，可能是代码格式错误或无此数据: {str(e)}"})


def get_stock_price(code):
    """
    获取个股的买卖五档盘口数据（深度数据）。
    包含：卖五到卖一、买一到买五的挂单价格和手数，以及内盘外盘数据。
    """
    print(f"📊 正在深入分析 {code} 的五档盘口...")
    try:
        # 注意：stock_bid_ask_em 通常只需要6位数字代码，不需要 SH/SZ 前缀
        # 如果代码带有前缀，我们需要去掉
        clean_code = code[-6:]
        print(clean_code)
        df = ak.stock_bid_ask_em(symbol=clean_code)

        if df.empty:
            return json.dumps({"error": "未获取到盘口数据，可能是非交易时间或代码错误"})

        # --- 数据清洗与重组 ---
        # 原始 df 是 'item' 和 'value' 两列
        data_map = dict(zip(df['item'], df['value']))

        # 辅助函数：格式化价格（保留2位）和手数（取整）
        def fmt_price(key):
            val = data_map.get(key, 0)
            return round(val, 2) if val else 0

        def fmt_vol(key):
            val = data_map.get(key, 0)
            return int(val) if val else 0

        # 组装一个结构清晰的字典给 LLM
        result = {
            "股票代码": clean_code,
            "最新价": fmt_price('最新'),
            "涨跌幅": f"{round(data_map.get('涨幅', 0), 2)}%",
            "卖盘压力": {
                "卖5": f"{fmt_price('sell_5')}元 / {fmt_vol('sell_5_vol')}手",
                "卖4": f"{fmt_price('sell_4')}元 / {fmt_vol('sell_4_vol')}手",
                "卖3": f"{fmt_price('sell_3')}元 / {fmt_vol('sell_3_vol')}手",
                "卖2": f"{fmt_price('sell_2')}元 / {fmt_vol('sell_2_vol')}手",
                "卖1": f"{fmt_price('sell_1')}元 / {fmt_vol('sell_1_vol')}手",
            },
            "买盘支撑": {
                "买1": f"{fmt_price('buy_1')}元 / {fmt_vol('buy_1_vol')}手",
                "买2": f"{fmt_price('buy_2')}元 / {fmt_vol('buy_2_vol')}手",
                "买3": f"{fmt_price('buy_3')}元 / {fmt_vol('buy_3_vol')}手",
                "买4": f"{fmt_price('buy_4')}元 / {fmt_vol('buy_4_vol')}手",
                "买5": f"{fmt_price('buy_5')}元 / {fmt_vol('buy_5_vol')}手",
            },
            "资金博弈": {
                "外盘(主动买入)": fmt_vol('外盘'),
                "内盘(主动卖出)": fmt_vol('内盘'),
                "量比": fmt_price('量比'),
                "换手率": f"{round(data_map.get('换手', 0), 2)}%"
            },
            "涨跌停": {
                "涨停价": fmt_price('涨停'),
                "跌停价": fmt_price('跌停')
            }
        }

        return json.dumps(result, ensure_ascii=False)

    except Exception as e:
        return json.dumps({"error": f"获取盘口失败: {str(e)}"})


def get_technical_indicators(code, start_date=None, end_date=None):
    """
    智能获取技术指标。
    核心升级：根据时间跨度自动切换 日线/周线/月线，以便分析长趋势。
    """
    try:
        # --- 1. 参数初始化 ---
        code = str(code)
        clean_code = code[-6:]

        today = datetime.datetime.now()
        end_date_obj = today if not end_date else datetime.datetime.strptime(end_date.replace("-", ""), "%Y%m%d")

        # 默认查半年
        if not start_date:
            target_start_date_obj = end_date_obj - datetime.timedelta(days=180)
        else:
            target_start_date_obj = datetime.datetime.strptime(start_date.replace("-", ""), "%Y%m%d")

        # 计算查询的天数跨度
        time_span_days = (end_date_obj - target_start_date_obj).days

        # --- 2. 决定 K 线周期 (关键逻辑) ---
        frequency = "Daily"
        resample_rule = None  # Pandas resample 规则

        if time_span_days > 730:  # 超过2年 -> 月线
            frequency = "Monthly"
            resample_rule = 'ME'  # Month End
            # 为了算月线指标，多拉取 2 年数据缓冲
            fetch_start_date_obj = target_start_date_obj - datetime.timedelta(days=730)

        elif time_span_days > 90:  # 超过3个月 -> 周线
            frequency = "Weekly"
            resample_rule = 'W'  # Weekly
            # 为了算周线指标，多拉取 1 年数据缓冲
            fetch_start_date_obj = target_start_date_obj - datetime.timedelta(days=365)

        else:  # 90天以内 -> 日线
            frequency = "Daily"
            fetch_start_date_obj = target_start_date_obj - datetime.timedelta(days=100)

        print(f"📈 正在分析 {code} (跨度 {time_span_days} 天) -> 自动切换为【{frequency}】模式...")

        # --- 3. 获取基础日线数据 ---
        df = ak.stock_zh_a_hist(symbol=clean_code, period="daily",
                                start_date=fetch_start_date_obj.strftime("%Y%m%d"),
                                end_date=end_date_obj.strftime("%Y%m%d"),
                                adjust="qfq")

        if df.empty: return json.dumps({"error": "无数据"})

        df['日期'] = pd.to_datetime(df['日期'])
        df.set_index('日期', inplace=True)

        # --- 4. 数据降频 (Resampling) ---
        if resample_rule:
            # 聚合逻辑：开盘取第一天，收盘取最后一天，最高取Max，最低取Min
            agg_dict = {'开盘': 'first', '收盘': 'last', '最高': 'max', '最低': 'min', '成交量': 'sum', '涨跌幅': 'sum'}
            df = df.resample(resample_rule).agg(agg_dict).dropna()

        # --- 5. 计算指标 (基于新周期) ---
        # 这里的 MA 就是“周均线”或“月均线”了，非常适合看大趋势
        df['MA5'] = df['收盘'].rolling(window=5).mean()
        df['MA10'] = df['收盘'].rolling(window=10).mean()
        df['MA20'] = df['收盘'].rolling(window=20).mean()

        # MACD
        exp12 = df['收盘'].ewm(span=12, adjust=False).mean()
        exp26 = df['收盘'].ewm(span=26, adjust=False).mean()
        df['DIF'] = exp12 - exp26
        df['DEA'] = df['DIF'].ewm(span=9, adjust=False).mean()
        df['MACD'] = 2 * (df['DIF'] - df['DEA'])

        # --- 6. 提取用户请求的时间段 ---
        # 过滤掉缓冲区数据
        mask = (df.index >= pd.Timestamp(target_start_date_obj)) & (df.index <= pd.Timestamp(end_date_obj))
        final_df = df.loc[mask].copy()

        # --- 7. 生成统计摘要 (给 LLM 的全局视角) ---
        # 这对于长趋势判断至关重要，不用 LLM 自己去数
        summary = {
            "周期模式": frequency,
            "区间最高价": float(final_df['最高'].max()),
            "区间最低价": float(final_df['最低'].min()),
            "区间涨跌幅": f"{round(((final_df['收盘'].iloc[-1] - final_df['开盘'].iloc[0]) / final_df['开盘'].iloc[0]) * 100, 2)}%",
            "波动幅度": f"{round(((final_df['最高'].max() - final_df['最低'].min()) / final_df['最低'].min()) * 100, 2)}%"
        }

        # --- 8. 输出数据列表 (控制长度) ---
        # 如果数据点还是太多(超过30个)，我们可以间隔采样，或者只给它关键点
        # 这里直接给列表，因为周线/月线一般点数不多
        output_list = []
        for date, row in final_df.iterrows():
            output_list.append({
                "日期": date.strftime("%Y-%m-%d"),
                "收盘": row['收盘'],
                "MA5": round(row['MA5'], 2) if pd.notna(row['MA5']) else 0,
                "MA20": round(row['MA20'], 2) if pd.notna(row['MA20']) else 0,
                "MACD": round(row['MACD'], 3) if pd.notna(row['MACD']) else 0
            })

        return json.dumps({
            "code": clean_code,
            "analysis_period": f"{target_start_date_obj.strftime('%Y%m%d')} to {end_date_obj.strftime('%Y%m%d')}",
            "summary": summary,  # 重点看这个
            "trend_data": output_list
        }, ensure_ascii=False)

    except Exception as e:
        import traceback
        traceback.print_exc()
        return json.dumps({"error": f"趋势分析失败: {str(e)}"})



def get_market_sentiment(code):
    """
    获取东方财富“千股千评”核心数据：
    1. 机构参与度 (主力动向)
    2. 用户关注度 (散户热度)
    3. 综合评分 (市场总评)
    """
    clean_code = _get_code_helper(code, with_prefix=False)
    if not clean_code: return json.dumps({"error": "代码错误"})

    print(f"🌡️ 正在探测 {clean_code} 的市场情绪与主力动向...")

    result = {"code": clean_code, "source": "东方财富数据中心"}

    try:
        # --- 1. 获取机构参与度 (主力) ---
        # 接口: stock_comment_detail_zlkp_jgcyd_em
        df_inst = ak.stock_comment_detail_zlkp_jgcyd_em(symbol=clean_code)
        if not df_inst.empty:
            last_row = df_inst.iloc[-1]
            # 获取最近5天的平均值，判断主力是在加仓还是减仓
            recent_5_days = df_inst.tail(5)['机构参与度'].mean()
            result["机构参与度"] = {
                "数值": f"{round(last_row['机构参与度'], 2)}%",
                "日期": str(last_row['交易日']),
                "近5日趋势": f"{round(recent_5_days, 2)}% (用于对比)"
            }

        # --- 2. 获取用户关注指数 (散户热度) ---
        # 接口: stock_comment_detail_scrd_focus_em
        df_focus = ak.stock_comment_detail_scrd_focus_em(symbol=clean_code)
        if not df_focus.empty:
            last_row = df_focus.iloc[-1]
            result["散户热度(用户关注指数)"] = last_row['用户关注指数']

        # --- 3. 获取综合评分 (0-100) ---
        # 接口: stock_comment_detail_zhpj_lspf_em
        df_score = ak.stock_comment_detail_zhpj_lspf_em(symbol=clean_code)
        if not df_score.empty:
            last_row = df_score.iloc[-1]
            result["东财综合评分"] = last_row['评分']

        # --- 4. 市场参与意愿 (日度变化) ---
        # 接口: stock_comment_detail_scrd_desire_daily_em
        df_desire = ak.stock_comment_detail_scrd_desire_daily_em(symbol=clean_code)
        if not df_desire.empty:
            last_row = df_desire.iloc[-1]
            result["今日意愿"] = {
                "当日上升": last_row['当日意愿上升'],
                "5日变化": last_row['5日平均参与意愿变化']
            }

        return json.dumps(result, ensure_ascii=False)

    except Exception as e:
        # 有时候某个接口可能会因为个股原因返回空，不影响整体
        print(f"⚠️ 部分情绪数据获取失败: {e}")
        return json.dumps(result, ensure_ascii=False)  # 返回已获取到的部分

