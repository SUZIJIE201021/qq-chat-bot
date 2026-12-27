"""QQ 官方机器人 AI 聊天程序。

部署在 Railway 上 24 小时运行：
- 私聊机器人 -> AI 回复
- 群里 @机器人 -> AI 回复

需要的环境变量（在 Railway 的 Variables 里填，不要写进代码）：
- QQ_APPID        QQ 开放平台机器人的 AppID
- QQ_APPSECRET    QQ 开放平台机器人的 AppSecret
- ZHIPU_API_KEY   智谱开放平台的 API Key（免费模型 glm-4.7-flash）
可选：
- BOT_PERSONA     机器人的人设，例如：你是一个说话幽默的群友
- AI_MODEL        模型名，默认 glm-4.7-flash（免费）
"""

import asyncio
import os
import re
from collections import defaultdict, deque

import httpx
import botpy
from botpy.message import C2CMessage, GroupMessage

QQ_APPID = os.environ["QQ_APPID"]
QQ_APPSECRET = os.environ["QQ_APPSECRET"]
ZHIPU_API_KEY = (os.environ.get("ZHIPU_API_KEY") or os.environ["ZAI_API_KEY"]).strip()
AI_MODEL = os.environ.get("AI_MODEL", "glm-4.7-flash")
BOT_PERSONA = os.environ.get(
    "BOT_PERSONA",
    "你是一个友好的 QQ 聊天机器人，说话自然、简洁，像朋友聊天一样，不要用 markdown 格式。",
)

AI_URL = "https://open.bigmodel.cn/api/paas/v4/chat/completions"

# 每个会话保留最近 10 轮对话，重启后清空
history: dict[str, deque] = defaultdict(lambda: deque(maxlen=20))


def clean_text(text: str) -> str:
    """去掉群聊里 @机器人 的标记。"""
    text = re.sub(r"<@!?\d+>", "", text or "")
    return text.strip()


async def ask_ai(session_id: str, user_text: str) -> str:
    messages = [{"role": "system", "content": BOT_PERSONA}]
    messages.extend(history[session_id])
    messages.append({"role": "user", "content": user_text})

    # 主模型繁忙（429）时自动重试，并切换到另一个免费模型兜底
    models = [AI_MODEL, "glm-4-flash-250414"]
    last_error = None
    reply = None
    async with httpx.AsyncClient(timeout=60) as client:
        for model in models:
            for attempt in range(3):
                resp = await client.post(
                    AI_URL,
                    headers={"Authorization": f"Bearer {ZHIPU_API_KEY}"},
                    json={"model": model, "messages": messages},
                )
                if resp.status_code == 200:
                    reply = resp.json()["choices"][0]["message"]["content"].strip()
                    break
                last_error = f"智谱返回 {resp.status_code}: {resp.text[:300]}"
                if resp.status_code != 429:
                    break
                await asyncio.sleep(2 * (attempt + 1))
            if reply:
                break
    if not reply:
        raise RuntimeError(last_error or "智谱无响应")

    history[session_id].append({"role": "user", "content": user_text})
    history[session_id].append({"role": "assistant", "content": reply})
    return reply


class ChatBot(botpy.Client):
    async def on_c2c_message_create(self, message: C2CMessage):
        """私聊消息。"""
        text = clean_text(message.content)
        if not text:
            return
        session_id = f"c2c:{message.author.user_openid}"
        try:
            reply = await ask_ai(session_id, text)
        except Exception as e:
            print(f"AI 调用失败: {e}", flush=True)
            reply = "我这边有点卡，稍后再跟我聊吧。"
        await self.api.post_c2c_message(
            openid=message.author.user_openid,
            msg_type=0,
            msg_id=message.id,
            content=reply,
        )

    async def on_group_at_message_create(self, message: GroupMessage):
        """群聊里 @机器人 的消息。"""
        text = clean_text(message.content)
        if not text:
            text = "你好"
        session_id = f"group:{message.group_openid}:{message.author.member_openid}"
        try:
            reply = await ask_ai(session_id, text)
        except Exception as e:
            print(f"AI 调用失败: {e}", flush=True)
            reply = "我这边有点卡，稍后再跟我聊吧。"
        await self.api.post_group_message(
            group_openid=message.group_openid,
            msg_type=0,
            msg_id=message.id,
            content=reply,
        )


if __name__ == "__main__":
    intents = botpy.Intents(public_messages=True)
    client = ChatBot(intents=intents)
    client.run(appid=QQ_APPID, secret=QQ_APPSECRET)
