import chainlit as cl
import akshare as ak
import pandas as pd
import os
import json
import datetime
import re
import requests
import asyncio
import plotly.graph_objects as go
import inspect
import os


# ==========================================
# 0. 配置区域
# ==========================================
# ⚠️ 请填入你的 API Key
API_KEY = os.getenv("OPENAI_API_KEY")
CSV_FILE_PATH = "./all_stock_list.csv"
GLOBAL_STOCK_CACHE = None


# ==========================================
# 1. 核心工具函数 (复用之前的代码)
# ==========================================
# ... (辅助函数保持不变) ...
def _get_code_helper(code, with_prefix=False):
    code = str(code).strip().upper()
    digits = "".join(re.findall(r"\d+", code))
    if len(digits) != 6: return None
    if not with_prefix: return digits
    if digits.startswith(('6', '9')):
        return f"SH{digits}"
    elif digits.startswith(('0', '3')):
        return f"SZ{digits}"
    elif digits.startswith(('4', '8')):
        return f"BJ{digits}"
    else:
        return digits


def _load_cache_to_memory():
    global GLOBAL_STOCK_CACHE
    if os.path.exists(CSV_FILE_PATH):
        try:
            GLOBAL_STOCK_CACHE = pd.read_csv(CSV_FILE_PATH, dtype={'code': str})
            return True
        except Exception:
            return False
    return False


def update_stock_cache():
    global GLOBAL_STOCK_CACHE
    try:
        df = ak.stock_info_a_code_name()
        df['code'] = df['code'].astype(str)
        df.to_csv(CSV_FILE_PATH, index=False, encoding='utf-8-sig')
        GLOBAL_STOCK_CACHE = df
        return df
    except Exception:
        return pd.DataFrame()


# --- Tool 1: 搜索 ---
def search_stock_locally(keyword, force_update=False):
    """
    获取股票名和股票代码的映射csv
    :param keyword:
    :param force_update:
    :return:
    """
    global GLOBAL_STOCK_CACHE
    if force_update or GLOBAL_STOCK_CACHE is None:
        if not _load_cache_to_memory(): update_stock_cache()
    if GLOBAL_STOCK_CACHE is None or GLOBAL_STOCK_CACHE.empty:
        return json.dumps({"error": "无法加载股票列表"})
    df = GLOBAL_STOCK_CACHE
    result_df = df[df['name'].str.contains(keyword, na=False)]
    if result_df.empty: return json.dumps([])
    return json.dumps(result_df.head(10).to_dict(orient='records'), ensure_ascii=False)


# --- Tool 2: 公司信息 ---
def get_company_info(code):
    """
    获取某个公司的基本面信息。
    所有提问基本都会调用此工具
    :param code:
    :return:
    """
    symbol = _get_code_helper(code, with_prefix=True)
    if not symbol: return json.dumps({"error": "代码错误"})
    try:
        df = ak.stock_individual_basic_info_xq(symbol=symbol)
        data_dict = dict(zip(df['item'], df['value']))
        clean_info = {
            "公司名称": data_dict.get('org_name_cn'),
            "行业": str(data_dict.get('affiliate_industry')),
            "主营业务": str(data_dict.get('main_operation_business'))[:100] + "..."
        }
        return json.dumps(data_dict, ensure_ascii=False)
    except Exception as e:
        return json.dumps({"error": str(e)})


# --- Tool 3: 盘口与资金 (包含微操逻辑数据) ---
def get_stock_price(code):
    """
    获取某个股票的实时行情数据
    用于问今天、最近的提问
    :param code:
    :return:
    """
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


# --- Tool 4: 趋势指标 (防未来时间) ---
# def get_technical_indicators(code, start_date=None, end_date=None):
#     """
#     智能获取技术指标。
#     核心升级：根据时间跨度自动切换 日线/周线/月线，以便分析长趋势。
#     """
#     try:
#         # --- 1. 参数初始化 ---
#         code = str(code)
#         clean_code = code[-6:]
#
#         today = datetime.datetime.now()
#         end_date_obj = today if not end_date else datetime.datetime.strptime(end_date.replace("-", ""), "%Y%m%d")
#
#         # 默认查半年
#         if not start_date:
#             target_start_date_obj = end_date_obj - datetime.timedelta(days=180)
#         else:
#             target_start_date_obj = datetime.datetime.strptime(start_date.replace("-", ""), "%Y%m%d")
#
#         # 计算查询的天数跨度
#         time_span_days = (end_date_obj - target_start_date_obj).days
#
#         # --- 2. 决定 K 线周期 (关键逻辑) ---
#         frequency = "Daily"
#         resample_rule = None  # Pandas resample 规则
#
#         if time_span_days > 730:  # 超过2年 -> 月线
#             frequency = "Monthly"
#             resample_rule = 'ME'  # Month End
#             # 为了算月线指标，多拉取 2 年数据缓冲
#             fetch_start_date_obj = target_start_date_obj - datetime.timedelta(days=730)
#
#         elif time_span_days > 90:  # 超过3个月 -> 周线
#             frequency = "Weekly"
#             resample_rule = 'W'  # Weekly
#             # 为了算周线指标，多拉取 1 年数据缓冲
#             fetch_start_date_obj = target_start_date_obj - datetime.timedelta(days=365)
#
#         else:  # 90天以内 -> 日线
#             frequency = "Daily"
#             fetch_start_date_obj = target_start_date_obj - datetime.timedelta(days=100)
#
#         print(f"📈 正在分析 {code} (跨度 {time_span_days} 天) -> 自动切换为【{frequency}】模式...")
#
#         # --- 3. 获取基础日线数据 ---
#         df = ak.stock_zh_a_hist(symbol=clean_code, period="daily",
#                                 start_date=fetch_start_date_obj.strftime("%Y%m%d"),
#                                 end_date=end_date_obj.strftime("%Y%m%d"),
#                                 adjust="qfq")
#
#         if df.empty: return json.dumps({"error": "无数据"})
#
#         df['日期'] = pd.to_datetime(df['日期'])
#         df.set_index('日期', inplace=True)
#
#         # --- 4. 数据降频 (Resampling) ---
#         if resample_rule:
#             # 聚合逻辑：开盘取第一天，收盘取最后一天，最高取Max，最低取Min
#             agg_dict = {'开盘': 'first', '收盘': 'last', '最高': 'max', '最低': 'min', '成交量': 'sum', '涨跌幅': 'sum'}
#             df = df.resample(resample_rule).agg(agg_dict).dropna()
#
#         # --- 5. 计算指标 (基于新周期) ---
#         # 这里的 MA 就是“周均线”或“月均线”了，非常适合看大趋势
#         df['MA5'] = df['收盘'].rolling(window=5).mean()
#         df['MA10'] = df['收盘'].rolling(window=10).mean()
#         df['MA20'] = df['收盘'].rolling(window=20).mean()
#
#         # MACD
#         exp12 = df['收盘'].ewm(span=12, adjust=False).mean()
#         exp26 = df['收盘'].ewm(span=26, adjust=False).mean()
#         df['DIF'] = exp12 - exp26
#         df['DEA'] = df['DIF'].ewm(span=9, adjust=False).mean()
#         df['MACD'] = 2 * (df['DIF'] - df['DEA'])
#
#         # --- 6. 提取用户请求的时间段 ---
#         # 过滤掉缓冲区数据
#         mask = (df.index >= pd.Timestamp(target_start_date_obj)) & (df.index <= pd.Timestamp(end_date_obj))
#         final_df = df.loc[mask].copy()
#
#         # --- 7. 生成统计摘要 (给 LLM 的全局视角) ---
#         # 这对于长趋势判断至关重要，不用 LLM 自己去数
#         summary = {
#             "周期模式": frequency,
#             "区间最高价": float(final_df['最高'].max()),
#             "区间最低价": float(final_df['最低'].min()),
#             "区间涨跌幅": f"{round(((final_df['收盘'].iloc[-1] - final_df['开盘'].iloc[0]) / final_df['开盘'].iloc[0]) * 100, 2)}%",
#             "波动幅度": f"{round(((final_df['最高'].max() - final_df['最低'].min()) / final_df['最低'].min()) * 100, 2)}%"
#         }
#
#         # --- 8. 输出数据列表 (控制长度) ---
#         # 如果数据点还是太多(超过30个)，我们可以间隔采样，或者只给它关键点
#         # 这里直接给列表，因为周线/月线一般点数不多
#         output_list = []
#         for date, row in final_df.iterrows():
#             output_list.append({
#                 "日期": date.strftime("%Y-%m-%d"),
#                 "收盘": row['收盘'],
#                 "MA5": round(row['MA5'], 2) if pd.notna(row['MA5']) else 0,
#                 "MA20": round(row['MA20'], 2) if pd.notna(row['MA20']) else 0,
#                 "MACD": round(row['MACD'], 3) if pd.notna(row['MACD']) else 0
#             })
#
#         return json.dumps({
#             "code": clean_code,
#             "analysis_period": f"{target_start_date_obj.strftime('%Y%m%d')} to {end_date_obj.strftime('%Y%m%d')}",
#             "summary": summary,  # 重点看这个
#             "trend_data": output_list
#         }, ensure_ascii=False)
#
#     except Exception as e:
#         import traceback
#         traceback.print_exc()
#         return json.dumps({"error": f"趋势分析失败: {str(e)}"})


# --- Tool 4: 趋势指标 (升级版：带自动绘图) ---
async def get_technical_indicators(code, start_date=None, end_date=None):
    """
    智能获取技术指标，并在 UI 界面自动绘制 K 线图。
    用于回答预测问题，判断某支票是否能买入
    """
    try:
        # --- 1. 参数与时间处理 (保持不变) ---
        code = str(code)
        clean_code = code[-6:]

        today = datetime.datetime.now()
        end_date_obj = today if not end_date else datetime.datetime.strptime(end_date.replace("-", ""), "%Y%m%d")

        # 默认查半年
        if not start_date:
            target_start_date_obj = end_date_obj - datetime.timedelta(days=180)
        else:
            target_start_date_obj = datetime.datetime.strptime(start_date.replace("-", ""), "%Y%m%d")

        time_span_days = (end_date_obj - target_start_date_obj).days

        # --- 2. 周期判定 (保持不变) ---
        frequency = "Daily"
        resample_rule = None

        if time_span_days > 730:
            frequency = "Monthly"
            resample_rule = 'ME'
            fetch_start_date_obj = target_start_date_obj - datetime.timedelta(days=730)
        elif time_span_days > 90:
            frequency = "Weekly"
            resample_rule = 'W'
            fetch_start_date_obj = target_start_date_obj - datetime.timedelta(days=365)
        else:
            frequency = "Daily"
            fetch_start_date_obj = target_start_date_obj - datetime.timedelta(days=100)

        # --- 3. 获取数据 (保持不变) ---
        df = ak.stock_zh_a_hist(symbol=clean_code, period="daily",
                                start_date=fetch_start_date_obj.strftime("%Y%m%d"),
                                end_date=end_date_obj.strftime("%Y%m%d"),
                                adjust="qfq")

        if df.empty: return json.dumps({"error": "无数据"})

        df['日期'] = pd.to_datetime(df['日期'])
        df.set_index('日期', inplace=True)

        # ⚠️ 关键修正：确保数据是 float 类型，否则 Plotly 画图会报错
        numeric_cols = ['开盘', '收盘', '最高', '最低', '成交量']
        for col in numeric_cols:
            df[col] = pd.to_numeric(df[col], errors='coerce')

        # --- 4. Resample (保持不变) ---
        if resample_rule:
            agg_dict = {'开盘': 'first', '收盘': 'last', '最高': 'max', '最低': 'min', '成交量': 'sum'}
            df = df.resample(resample_rule).agg(agg_dict).dropna()

        # --- 5. 计算均线 (用于画图) ---
        df['MA5'] = df['收盘'].rolling(window=5).mean()
        df['MA20'] = df['收盘'].rolling(window=20).mean()

        # --- 6. 截取展示区间 ---
        mask = (df.index >= pd.Timestamp(target_start_date_obj)) & (df.index <= pd.Timestamp(end_date_obj))
        final_df = df.loc[mask].copy()

        # ==========================================
        # 🔥🔥🔥 核心升级：Plotly 绘图逻辑 🔥🔥🔥
        # ==========================================
        if len(final_df) > 0:
            # 1. 创建 K 线
            candlestick = go.Candlestick(
                x=final_df.index,
                open=final_df['开盘'], high=final_df['最高'],
                low=final_df['最低'], close=final_df['收盘'],
                name='K线',
                increasing_line_color='red', decreasing_line_color='green'  # 符合国内红涨绿跌习惯
            )

            # 2. 创建均线
            ma5_line = go.Scatter(x=final_df.index, y=final_df['MA5'], line=dict(color='black', width=1), name='MA5')
            ma20_line = go.Scatter(x=final_df.index, y=final_df['MA20'], line=dict(color='orange', width=1),
                                   name='MA20')

            # 3. 组合图表
            fig = go.Figure(data=[candlestick, ma5_line, ma20_line])

            fig.update_layout(
                title=f"{clean_code} 走势 ({frequency})",
                xaxis_rangeslider_visible=False,  # 隐藏底部滑块，太占地
                height=450,
                margin=dict(l=20, r=20, t=40, b=20),
                template="plotly_white"
            )

            # 4. 🚀 直接发送给前端！
            # 这里的 content=" " 是因为我们只想要图，不想发空话
            # name="chart" 必须有，虽然用户看不到
            # await cl.Message(
            #     content=" ",
            #     elements=[cl.Plotly(name="chart", figure=fig, display="inline")]
            # ).send()
            cl.user_session.set("latest_plot", fig)
        # ==========================================

        # --- 7. 返回数据给 LLM (让它继续生成文字分析) ---
        # 这里的 summary 保持不变，让 LLM 看懂数据
        summary = {
            "周期": frequency,
            "现价": float(final_df['收盘'].iloc[-1]),
            "涨跌": f"{round(((final_df['收盘'].iloc[-1] - final_df['开盘'].iloc[0]) / final_df['开盘'].iloc[0]) * 100, 2)}%",
            "趋势": "MA20上方(多头)" if final_df['收盘'].iloc[-1] > final_df['MA20'].iloc[-1] else "MA20下方(空头)"
        }

        # 为了节省 Token，只返回摘要给 LLM，具体的点位它其实不需要太细，因为它看不见图
        return json.dumps({"summary": summary, "last_date": str(final_df.index[-1])}, ensure_ascii=False)

    except Exception as e:
        import traceback
        traceback.print_exc()
        return json.dumps({"error": f"趋势分析失败: {str(e)}"})


# --- Tool 5: 情绪雷达 ---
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


# ==========================================
# 2. Chainlit 交互逻辑
# ==========================================

# 注册工具列表
available_functions = {
    "search_stock_locally": search_stock_locally,
    "get_stock_price": get_stock_price,
    "get_company_info": get_company_info,
    "get_technical_indicators": get_technical_indicators,
    "get_market_sentiment": get_market_sentiment
}

tools_schema = [
    {"type": "function", "function": {"name": "search_stock_locally", "description": "模糊搜索股票代码",
                                      "parameters": {"type": "object", "properties": {"keyword": {"type": "string"}},
                                                     "required": ["keyword"]}}},
    {"type": "function", "function": {"name": "get_stock_price", "description": "获取实时行情、五档盘口、资金流向。",
                                      "parameters": {"type": "object", "properties": {"code": {"type": "string"}},
                                                     "required": ["code"]}}},
    {"type": "function", "function": {"name": "get_company_info", "description": "获取基本面资料。",
                                      "parameters": {"type": "object", "properties": {"code": {"type": "string"}},
                                                     "required": ["code"]}}},
    {"type": "function", "function": {"name": "get_technical_indicators", "description": "获取历史趋势(支持智能周期)。",
                                      "parameters": {"type": "object", "properties": {"code": {"type": "string"},
                                                                                      "start_date": {"type": "string"},
                                                                                      "end_date": {"type": "string"}},
                                                     "required": ["code"]}}},
    {"type": "function",
     "function": {"name": "get_market_sentiment", "description": "获取量化情绪(主力参与度+散户热度)。",
                  "parameters": {"type": "object", "properties": {"code": {"type": "string"}}, "required": ["code"]}}}
]


# 封装 LLM 请求 (同步转异步)
def call_llm_sync(messages, tools=None):
    url = "https://api.chatanywhere.tech/v1/chat/completions"
    headers = {'Authorization': f'Bearer {API_KEY}', 'Content-Type': 'application/json'}
    payload = {"model": "gpt-4o-mini", "messages": messages}
    if tools:
        payload["tools"] = tools
        payload["tool_choice"] = "auto"
    try:
        response = requests.post(url, headers=headers, json=payload, timeout=60)
        return response.json()['choices'][0]['message']
    except Exception as e:
        print(e)
        return None


@cl.on_chat_start
async def start():
    # 预加载缓存
    if not os.path.exists(CSV_FILE_PATH):
        update_stock_cache()
    else:
        _load_cache_to_memory()

    current_date = datetime.datetime.now().strftime("%Y年%m月%d日")

    # 使用你最新优化的 Prompt (包含托单/压单逻辑)
    system_prompt = {
        "role": "system",
        "content": f"""
        你是一个拥有20年实战经验的A股量化交易专家。
        当前系统时间是: {current_date}。

        【核心原则】
        1. **数据事实 > 系统时间**。如果工具返回的数据日期与你认为的日期不一致，以工具返回的最新数据为准，视为有效数据。
        2. **熔断机制**。搜索到多个股票时，严禁猜测，必须立刻停止并列出选项让用户确认。

        【分析工作流】

        Step 1: 身份确认 (守门)
        - 用户提及股票名 -> 调用 `search_stock_locally`。
        - 确认唯一代码后，进入 Step 2。

        Step 2: 场景化决策

        👉 **场景 A：深度复盘/能否买入/趋势分析**
           (必须按顺序执行以下维度分析)

           1. **查趋势 (Technical)**：调用 `get_technical_indicators`。
              - 引用 `summary` 里的区间涨幅、最高/最低价。
              - **周线/月线**：看大趋势是否在 MA20 上方（生命线）。
              - **日线**：看近期 MACD 是否金叉/红柱放大。

           2. **查情绪与主力 (Sentiment & Flow)**：调用 `get_market_sentiment`。
              - **核心博弈诊断**：
                 - 🚨 **顶背离预警**：如果【用户关注指数】> 90 (散户狂欢) 且 【机构参与度】下降 (主力撤退) -> **高危信号，建议卖出/规避**。
                 - 💰 **底背离机会**：如果股价下跌但【机构参与度】逆势上升 -> **主力吸筹，关注机会**。
              - 参考东财综合评分：<60分视为基本面弱势。

           3. **查盘口 (Micro-structure)**：调用 `get_stock_price`。
              - 观察【资金流向】：内盘 vs 外盘。
              - **【关键微操】识别“托单”与“压单”**：
                 - 如果【买一/买二】挂单量是【卖一/卖二】的 10倍以上：这是**“主力托单”**，说明下方支撑极强，主力在被动吸筹，是止跌信号。
                 - 如果【卖一/卖二】挂单量巨大：这是“压单”，说明抛压重。

           4. **最终决策 (Synthesis)**：
              - 综合 趋势+情绪+盘口。
              - **【高阶博弈逻辑】**：
                 - 如果股价大跌 + 机构参与度上升 + 盘口出现巨大买单托底 -> **这是“主力洗盘/诱空”，建议大胆低吸/买入**。
                 - 如果股价大涨 + 机构参与度下降 + 散户热度爆表 -> **这是“主力诱多”，建议卖出**。

        👉 **场景 B：简单报价/多少钱**
           - 调用 `get_stock_price`。
           - 播报：最新价、涨跌幅、换手率。
           - 一句话点评资金流向（例如：“外盘大于内盘，短线资金净流入”）。

        【回答规范】
        - 风格犀利、客观。避免模棱两可的废话。
        - 使用数据支撑观点（如：“主力参与度由30%降至25%”）。
        - 文末必须加：“*以上分析仅供参考，不构成投资建议。*”
        """
    }

    cl.user_session.set("messages", [system_prompt])
    await cl.Message(
        content=f"📈 **A股量化 Agent 已就绪** ({current_date})\n您可以问我：\n- “立讯精密能买吗？”\n- “分析一下茅台过去半年的走势”\n- “中科曙光现在情绪怎么样？”").send()


@cl.on_message
async def main(message: cl.Message):
    messages = cl.user_session.get("messages")
    messages.append({"role": "user", "content": message.content})

    # 限制历史消息长度，防止 Token 爆炸
    if len(messages) > 20:
        messages = [messages[0]] + messages[-10:]

    # ReAct 循环
    while True:
        # 异步调用 LLM (防止界面卡顿)
        response_message = await cl.make_async(call_llm_sync)(messages, tools_schema)

        if not response_message:
            await cl.Message(content="❌ LLM 请求超时或出错，请重试。").send()
            break

        # 情况 1: LLM 想调用工具
        if response_message.get("tool_calls"):
            messages.append(response_message)
            tool_calls = response_message["tool_calls"]

            for tool_call in tool_calls:
                func_name = tool_call["function"]["name"]
                args = json.loads(tool_call["function"]["arguments"])

                # 在 UI 上显示“正在思考/调用工具...”
                async with cl.Step(name=func_name) as step:
                    step.input = args

                    if func_name in available_functions:
                        # 执行工具
                        func = available_functions[func_name]
                        # func_res = await cl.make_async(available_functions[func_name])(**args)
                        if inspect.iscoroutinefunction(func):
                            # 如果是异步函数（如新的 get_technical_indicators），直接 await
                            func_res = await func(**args)
                        else:
                            # 如果是同步函数（如旧的 get_stock_price），用 make_async 包装在线程池运行
                            func_res = await cl.make_async(func)(**args)
                    else:
                        func_res = json.dumps({"error": "工具未找到"})

                    step.output = func_res[:500] + "..." if len(func_res) > 500 else func_res  # UI上截断显示

                # 将结果塞回历史
                messages.append({
                    "tool_call_id": tool_call["id"],
                    "role": "tool",
                    "name": func_name,
                    "content": func_res
                })
            # 继续循环，让 LLM 看到工具结果后生成回答
            continue

        # 情况 2: LLM 生成了最终回答

        else:
            final_answer = response_message["content"]
            elements = []
            latest_plot = cl.user_session.get("latest_plot")
            if latest_plot:
                # 如果 Session 里有图，创建一个 Plotly Element
                elements.append(cl.Plotly(name="chart", figure=latest_plot, display="inline"))
                # 用完记得清空，防止下一个问题还带出这张图
                cl.user_session.set("latest_plot", None)
            await cl.Message(content=final_answer).send()
            messages.append({"role": "assistant", "content": final_answer})
            break

    cl.user_session.set("messages", messages)