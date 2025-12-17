📈 Minimal-Stock-Agent | 极简A股量化智能体
拒绝过度封装，几百行代码入门 AI Agent

1. 目的 (Purpose)
为什么要写这个项目？
在学习 AI Agent 和 RAG 的过程中，我发现市面上的教程往往存在两个极端：

过于繁杂：视频教程动辄几十分钟，充斥着大量无关信息，效率极低。

过度封装：许多 Demo 强依赖 LangChain 等重型框架，虽然几行代码就能跑通，但开发者很难看懂底层到底发生了什么。

我的初衷是做一个最小化实战项目。

2. 实现 (Implementation)
本项目基于 ReAct (Reasoning + Acting) 范式，模拟了一个拥有 20 年经验的量化交易员。

🛠️ 技术栈
交互前端: Chainlit (原生支持Python异步的Chat UI)

数据源: AkShare (开源财经数据接口，覆盖A股全市场)

核心逻辑: 纯 Python 实现的ReAct循环 (无LangChain)
