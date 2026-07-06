"""
企业微信消息发送 API
通过企业微信官方接口发送消息
"""

import requests
from loguru import logger


class WeComSender:
    """企业微信消息发送器"""

    # 企业微信 API 基础地址
    BASE_URL = "https://qyapi.weixin.qq.com/cgi-bin"

    def __init__(self, corp_id: str, agent_id: str, secret: str):
        """
        Args:
            corp_id: 企业ID
            agent_id: 应用AgentID
            secret: 应用Secret
        """
        self.corp_id = corp_id
        self.agent_id = agent_id
        self.secret = secret
        self._access_token = None

    def _get_access_token(self) -> str:
        """获取 access_token（带缓存，2小时有效）"""
        if self._access_token:
            return self._access_token

        url = f"{self.BASE_URL}/gettoken"
        params = {
            "corpid": self.corp_id,
            "corpsecret": self.secret,
        }
        resp = requests.get(url, params=params, timeout=10)
        data = resp.json()

        if data.get("errcode") == 0:
            self._access_token = data["access_token"]
            logger.info("access_token 获取成功")
            return self._access_token
        else:
            logger.error(f"获取 access_token 失败: {data}")
            raise RuntimeError(f"企业微信认证失败: {data.get('errmsg')}")

    def refresh_token(self):
        """强制刷新 token"""
        self._access_token = None
        return self._get_access_token()

    def send_text(self, user_id: str, content: str) -> bool:
        """
        发送文本消息

        Args:
            user_id: 接收者 UserID
            content: 消息内容

        Returns:
            是否发送成功
        """
        token = self._get_access_token()
        url = f"{self.BASE_URL}/message/send?access_token={token}"

        payload = {
            "touser": user_id,
            "msgtype": "text",
            "agentid": int(self.agent_id),
            "text": {
                "content": content,
            },
        }

        try:
            resp = requests.post(url, json=payload, timeout=10)
            data = resp.json()

            if data.get("errcode") == 0:
                logger.info(f"消息发送成功 -> {user_id[:10]}...: {content[:50]}...")
                return True
            else:
                logger.error(f"消息发送失败: {data}")

                # token 过期，刷新后重试一次
                if data.get("errcode") in (40014, 42001):
                    logger.info("access_token 过期，刷新后重试")
                    self.refresh_token()
                    return self.send_text(user_id, content)

                return False

        except requests.RequestException as e:
            logger.error(f"消息发送网络异常: {e}")
            return False

    def send_image(self, user_id: str, media_id: str) -> bool:
        """发送图片消息"""
        token = self._get_access_token()
        url = f"{self.BASE_URL}/message/send?access_token={token}"

        payload = {
            "touser": user_id,
            "msgtype": "image",
            "agentid": int(self.agent_id),
            "image": {
                "media_id": media_id,
            },
        }

        try:
            resp = requests.post(url, json=payload, timeout=10)
            data = resp.json()
            if data.get("errcode") == 0:
                logger.info(f"图片消息发送成功 -> {user_id[:10]}...")
                return True
            else:
                logger.error(f"图片发送失败: {data}")
                return False
        except requests.RequestException as e:
            logger.error(f"图片发送异常: {e}")
            return False

    def send_markdown(self, user_id: str, content: str) -> bool:
        """发送 Markdown 消息（企业微信支持部分 markdown 语法）"""
        token = self._get_access_token()
        url = f"{self.BASE_URL}/message/send?access_token={token}"

        payload = {
            "touser": user_id,
            "msgtype": "markdown",
            "agentid": int(self.agent_id),
            "markdown": {
                "content": content,
            },
        }

        try:
            resp = requests.post(url, json=payload, timeout=10)
            data = resp.json()
            if data.get("errcode") == 0:
                logger.info(f"Markdown 消息发送成功 -> {user_id[:10]}...")
                return True
            else:
                logger.error(f"Markdown 消息发送失败: {data}")
                return False
        except requests.RequestException as e:
            logger.error(f"Markdown 消息发送异常: {e}")
            return False
