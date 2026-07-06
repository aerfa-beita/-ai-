"""
企业微信 - 微信客服 API 客户端
==============================
处理微信客服的消息拉取（sync_msg）和消息发送（send_msg）。

微信客服和自建应用是两套系统:
  - 自建应用: 消息直接推送到回调，被动回复加密XML
  - 微信客服: 推送事件到回调 → 用 sync_msg 拉消息 → 用 send_msg 回复

API 文档: https://developer.work.weixin.qq.com/document/path/94670
"""

import requests
from loguru import logger


BASE_URL = "https://qyapi.weixin.qq.com/cgi-bin/kf"


class KfClient:
    """微信客服 API 客户端"""

    def __init__(self, access_token):
        """
        Args:
            access_token: 可以是 str（固定 token）或 callable（每次调用时获取新 token）
        """
        self._token_getter = access_token

    @property
    def token(self) -> str:
        """获取当前有效的 access_token"""
        if callable(self._token_getter):
            return self._token_getter()
        return self._token_getter

    def sync_msg(self, cursor: str = "", token: str = "",
                 limit: int = 100, open_kfid: str = "") -> dict:
        """
        拉取微信客服消息（单次最多 100 条）

        Args:
            cursor:    上次拉取的游标，首次为空
            token:     回调事件中带的 Token（首次为空则不用）
            limit:     拉取条数，最多 1000
            open_kfid: 客服账号 ID（可选，用于过滤）

        Returns:
            {
                "errcode": 0,
                "errmsg": "ok",
                "next_cursor": "下次拉取的游标",
                "has_more": 0/1,
                "msg_list": [
                    {
                        "msgid": "消息ID",
                        "open_kfid": "客服账号ID",
                        "external_userid": "外部用户ID",
                        "send_time": 1234567890,
                        "origin": 3,              # 3=客户发送
                        "msgtype": "text",
                        "text": {"content": "消息内容"},
                    }
                ]
            }
        """
        url = f"{BASE_URL}/sync_msg?access_token={self.token}"
        body = {
            "cursor": cursor,
            "token": token,
            "limit": limit,
            "voice_format": 0,
        }
        if open_kfid:
            body["open_kfid"] = open_kfid

        try:
            resp = requests.post(url, json=body, timeout=10)
            data = resp.json()

            if data.get("errcode") == 0:
                msg_count = len(data.get("msg_list", []))
                logger.info(
                    f"Kf sync_msg OK: {msg_count} 条消息, "
                    f"has_more={data.get('has_more')}, "
                    f"cursor={data.get('next_cursor', '')[:20]}..."
                )
                return data
            else:
                logger.error(f"Kf sync_msg 失败: {data}")
                return data
        except requests.RequestException as e:
            logger.error(f"Kf sync_msg 网络异常: {e}")
            return {"errcode": -1, "errmsg": str(e)}

    def send_msg(self, touser: str, open_kfid: str,
                 msgid: str = "", content: str = "",
                 msgtype: str = "text") -> bool:
        """
        回复微信客服消息

        Args:
            touser:    外部用户 ID (external_userid)
            open_kfid: 客服账号 ID
            msgid:     回复哪条消息的 ID（可选）
            content:   文本消息内容
            msgtype:   消息类型，默认 text

        Returns:
            是否发送成功
        """
        url = f"{BASE_URL}/send_msg?access_token={self.token}"

        body = {
            "touser": touser,
            "open_kfid": open_kfid,
            "msgtype": msgtype,
        }

        if msgid:
            body["msgid"] = msgid

        if msgtype == "text":
            body["text"] = {"content": content}
        elif msgtype == "image":
            body["image"] = {"media_id": content}

        try:
            resp = requests.post(url, json=body, timeout=10)
            data = resp.json()

            if data.get("errcode") == 0:
                logger.info(
                    f"Kf send_msg OK → {touser[:20]}...: {content[:50]}..."
                )
                return True
            else:
                logger.error(f"Kf send_msg 失败: {data}")
                return False
        except requests.RequestException as e:
            logger.error(f"Kf send_msg 网络异常: {e}")
            return False
