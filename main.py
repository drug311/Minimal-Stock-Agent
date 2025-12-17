from llm_chat import chat_with_llm
from llm_tools import get_stock_price, get_company_info, search_stock_locally, get_technical_indicators, get_market_sentiment
import json
import datetime

current_date_str = datetime.datetime.now().strftime("%Y年%m月%d日")
system_prompt = {
    "role": "system",
    "content": f"""
    你是一个拥有20年实战经验的A股量化交易专家。
    当前系统时间是: {current_date_str}。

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
tools_schema = [
    {
        "type": "function",
        "function": {
            "name": "search_stock_locally",
            "description": "根据股票名称模糊搜索股票代码。不知道代码时必须先用这个。",
            "parameters": {
                "type": "object",
                "properties": {
                    "keyword": {"type": "string", "description": "股票名称关键词"}
                },
                "required": ["keyword"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "get_stock_price",
            # 更新点：强调这里包含了五档盘口和资金流向
            "description": "获取股票的实时深度行情。包含：最新价、五档买卖盘口（压力/支撑）、内盘外盘（资金流向）、涨跌停价。",
            "parameters": {
                "type": "object",
                "properties": {
                    "code": {"type": "string", "description": "股票代码"}
                },
                "required": ["code"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "get_company_info",
            "description": "获取上市公司基本资料（行业、主营、简介）。",
            "parameters": {
                "type": "object",
                "properties": {
                    "code": {"type": "string", "description": "股票代码"}
                },
                "required": ["code"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "get_technical_indicators",
            # 更新点：强调了智能周期切换
            "description": "获取股票的历史趋势数据。会自动根据查询跨度切换日线/周线/月线，并返回区间统计摘要。",
            "parameters": {
                "type": "object",
                "properties": {
                    "code": {"type": "string"},
                    "start_date": {"type": "string", "description": "格式YYYYMMDD。可选。"},
                    "end_date": {"type": "string", "description": "格式YYYYMMDD。可选。"}
                },
                "required": ["code"]
            }
        }
    },
{
        "type": "function",
        "function": {
            "name": "get_market_sentiment",
            "description": "获取量化情绪指标。包含：机构参与度（主力）、用户关注指数（散户热度）、综合评分。",
            "parameters": {"type": "object", "properties": {"code": {"type": "string"}}, "required": ["code"]}
        }
    }
]

available_functions = {
    "search_stock_locally": search_stock_locally,
    "get_stock_price": get_stock_price,
    "get_company_info": get_company_info,
    "get_technical_indicators": get_technical_indicators,
    "get_market_sentiment": get_market_sentiment
}


def run_agent():
    # 初始化对话历史
    messages = [system_prompt]

    print("🤖 Agent 已启动！(输入 'exit' 退出)")

    while True:
        # 1. 获取用户输入
        user_input = input("\nUser: ")
        if user_input.lower() in ["exit", "quit"]:
            break

        messages.append({"role": "user", "content": user_input})

        # 2. 进入 ReAct 循环 (可能需要多轮思考)
        # 比如: 查代码 -> (拿到结果) -> 查价格 -> (拿到结果) -> 回答
        while True:
            # 调用 LLM
            print("🤖 (思考中...)")
            response_msg = chat_with_llm(messages, tools=tools_schema, model="gpt-4o-mini")

            # 这种情况通常是 API 报错了
            if not response_msg:
                print("❌ API 请求失败，跳过本次循环")
                break

            # 3. 判断 LLM 是想说话还是想调用工具
            if response_msg.get("tool_calls"):
                # --- Case A: LLM 想使用工具 ---

                # 必须把 LLM 的这轮“思考”加进去，否则它会觉得上下文断了
                messages.append(response_msg)

                tool_calls = response_msg["tool_calls"]

                for tool_call in tool_calls:
                    func_name = tool_call["function"]["name"]
                    func_args = json.loads(tool_call["function"]["arguments"])

                    print(f"🔧 Agent 正在调用工具: {func_name} 参数: {func_args}")

                    # 执行真正的 Python 函数
                    if func_name in available_functions:
                        function_to_call = available_functions[func_name]
                        function_response = function_to_call(**func_args)
                        print(f"   -> 工具返回: {function_response}")
                        # 如果是搜索函数，打印一下结果方便调试
                        if func_name == "search_stock_locally":
                            print(f"   -> 搜索结果: {function_response}")
                    else:
                        function_response = "Error: Tool not found"

                    # --- 关键：把工具的结果塞回给 LLM ---
                    messages.append({
                        "tool_call_id": tool_call["id"],
                        "role": "tool",
                        "name": func_name,
                        "content": str(function_response)  # 内容必须是字符串
                    })

                # 工具执行完，不要 break，continue 继续循环
                # 让 LLM 看到工具结果后，决定是继续查，还是回答用户
                continue

            else:
                # --- Case B: LLM 决定回答用户 (没有调用工具) ---
                agent_reply = response_msg["content"]
                print(f"\nAgent: {agent_reply}")

                # 把回答加入历史
                messages.append({"role": "assistant", "content": agent_reply})

                # 这一轮任务结束，跳出内层 while，等待用户新的输入
                break


if __name__ == "__main__":
    run_agent()
