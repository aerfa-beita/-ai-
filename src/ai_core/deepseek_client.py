"""
DeepSeek API 客户端
使用 OpenAI 兼容接口调用 DeepSeek
"""

import os
from openai import OpenAI
from loguru import logger


class DeepSeekClient:
    """DeepSeek API 客户端，兼容 OpenAI SDK"""

    def __init__(self, api_key: str = None, base_url: str = None):
        self.api_key = api_key or os.getenv("DEEPSEEK_API_KEY")
        self.base_url = base_url or os.getenv("DEEPSEEK_BASE_URL", "https://api.deepseek.com")

        if not self.api_key:
            raise ValueError("DEEPSEEK_API_KEY 未设置，请在 .env 文件或环境变量中配置")

        self.client = OpenAI(
            api_key=self.api_key,
            base_url=self.base_url,
        )
        logger.info(f"DeepSeek client 初始化完成，base_url={self.base_url}")

    def chat(
        self,
        messages: list[dict],
        system_prompt: str = None,
        model: str = "deepseek-chat",
        temperature: float = 0.8,
        max_tokens: int = 300,
        top_p: float = 0.9,
        frequency_penalty: float = 0.3,
        presence_penalty: float = 0.2,
    ) -> str:
        """
        发送聊天请求，返回回复文本

        Args:
            messages: 对话历史 [{"role": "user"/"assistant", "content": "..."}]
            system_prompt: 系统提示词（人设）
            model: 模型名称
            temperature: 温度参数
            max_tokens: 最大输出token数
            top_p: nucleus sampling
            frequency_penalty: 频率惩罚
            presence_penalty: 存在惩罚

        Returns:
            AI 回复的文本内容
        """
        # 构造完整消息列表
        full_messages = []
        if system_prompt:
            full_messages.append({"role": "system", "content": system_prompt})
        full_messages.extend(messages)

        try:
            response = self.client.chat.completions.create(
                model=model,
                messages=full_messages,
                temperature=temperature,
                max_tokens=max_tokens,
                top_p=top_p,
                frequency_penalty=frequency_penalty,
                presence_penalty=presence_penalty,
            )
            reply = response.choices[0].message.content
            logger.debug(f"DeepSeek 回复: {reply[:100]}...")
            return reply

        except Exception as e:
            logger.error(f"DeepSeek API 调用失败: {e}")
            raise

    def chat_with_retry(self, messages: list[dict], system_prompt: str = None,
                        max_retries: int = 3, **kwargs) -> str:
        """带重试的聊天请求"""
        import time
        for attempt in range(max_retries):
            try:
                return self.chat(messages, system_prompt, **kwargs)
            except Exception as e:
                logger.warning(f"第 {attempt + 1} 次调用失败: {e}")
                if attempt < max_retries - 1:
                    time.sleep(2 ** attempt)  # 指数退避
                else:
                    raise
