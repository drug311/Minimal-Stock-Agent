import requests
import os

API_KEY = os.getenv("OPENAI_API_KEY")


def chat_with_llm(messages, tools=None, model="gpt-4o-mini"):
    """
    Agent 专用版：支持传入 tools，并返回完整的 message 对象
    """
    url = "https://api.chatanywhere.tech/v1/chat/completions"
    headers = {
        'Authorization': f'Bearer {API_KEY}',
        'Content-Type': 'application/json'
    }

    payload = {
        "model": model,
        "messages": messages
    }

    if tools:
        payload["tools"] = tools
        payload["tool_choice"] = "auto"  # 让 LLM 自己决定是用工具还是通过对话回答

    try:
        response = requests.post(url, headers=headers, json=payload)
        response.raise_for_status()

        data = response.json()

        if 'choices' in data and len(data['choices']) > 0:
            return data['choices'][0]['message']
        else:
            print("API 返回异常:", data)
            return None

    except Exception as e:
        print(f"[LLM请求异常] {e}")
        return None