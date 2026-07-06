"""
企业微信消息回调处理
提供 Flask Blueprint，处理:
  - 自建应用消息:  加密XML → 解密 → text消息 → AI回复 → 加密返回
  - 微信客服事件:  加密XML → 解密 → event=kf_msg_or_event → sync_msg → send_msg

两种回调都走 POST /wecom/callback，都用加密 XML（<Encrypt> 字段）。
区别在于解密后的 MsgType: text(自建应用) vs event(微信客服)。
"""

import time
import xml.etree.ElementTree as ET
from flask import Blueprint, request, Response
from loguru import logger


def create_wecom_blueprint(crypto, handler, kf_client=None):
    """
    创建企业微信回调 Blueprint

    Args:
        crypto:   WXBizMsgCrypt 实例（加解密）
        handler:  MessageHandler 实例（消息路由处理器）
        kf_client: KfClient 实例（微信客服 API，可选）
    """
    bp = Blueprint("wecom", __name__)

    # ============================================================
    # URL 验证（自建应用 & 微信客服 首次配置时都会发 GET 请求）
    # ============================================================
    @bp.route("/wecom/callback", methods=["GET"])
    def verify_url():
        msg_signature = request.args.get("msg_signature", "")
        timestamp = request.args.get("timestamp", "")
        nonce = request.args.get("nonce", "")
        echostr = request.args.get("echostr", "")

        logger.info(f"URL 验证请求: timestamp={timestamp}")

        if not crypto.verify_signature(msg_signature, timestamp, nonce, echostr):
            logger.error("URL 验证签名失败")
            return Response("签名验证失败", status=403)

        try:
            plain_text = crypto.decrypt_echostr(echostr)
            logger.info("URL 验证成功")
            return Response(plain_text, mimetype="text/plain")
        except Exception as e:
            logger.error(f"echostr 解密失败: {e}")
            return Response(f"解密失败: {e}", status=500)

    # ============================================================
    # 接收消息（自建应用消息 + 微信客服事件，都是加密 XML）
    # ============================================================
    @bp.route("/wecom/callback", methods=["POST"])
    def receive_message():
        msg_signature = request.args.get("msg_signature", "")
        timestamp = request.args.get("timestamp", "")
        nonce = request.args.get("nonce", "")

        raw_body = request.data.decode("utf-8")

        try:
            # 1. 解密 XML（自建应用和微信客服都有 <Encrypt> 字段）
            root = ET.fromstring(raw_body)
            encrypt_element = root.find("Encrypt")

            if encrypt_element is None or not encrypt_element.text:
                logger.error("消息 XML 中缺少 Encrypt 字段")
                return "success"

            encrypted_msg = encrypt_element.text
            decrypted_xml = crypto.decrypt_message(
                encrypted_msg, msg_signature, timestamp, nonce
            )

            # 2. 解析解密后的 XML
            msg_data = _parse_message_xml(decrypted_xml)
            msg_type = msg_data.get("msg_type", "")

            logger.info(
                f"解密消息: MsgType={msg_type}, "
                f"From={msg_data.get('from_user_name', '')[:20]}..."
            )

            # ========================================================
            # 分支 A: 文本消息 → 自建应用 → 走 AI 生成回复 → 加密返回
            # ========================================================
            if msg_type == "text":
                reply_content = handler.handle(msg_data)

                if reply_content:
                    reply_xml = _build_reply_xml(msg_data, reply_content)
                    encrypted_reply = crypto.encrypt_message(reply_xml)
                    reply_timestamp = str(int(time.time()))
                    reply_sign = crypto._generate_signature(
                        reply_timestamp, nonce, encrypted_reply
                    )
                    reply = _build_encrypted_xml(
                        encrypted_reply, reply_sign, reply_timestamp, nonce
                    )
                    logger.info(f"自建应用回复: {reply_content[:50]}...")
                    return Response(reply, mimetype="application/xml")

                # 无回复，返回 success
                return "success"

            # ========================================================
            # 分支 B: 事件消息 → 微信客服 kf_msg_or_event
            # ========================================================
            elif msg_type == "event":
                event = msg_data.get("event", "")
                logger.info(f"收到事件: {event}")

                if event == "kf_msg_or_event" and kf_client:
                    # 从事件中获取 token，拉取消息
                    token_from_event = msg_data.get("token", "")
                    result = kf_client.sync_msg(token=token_from_event)

                    if result.get("errcode") == 0:
                        msg_list = result.get("msg_list", [])
                        has_more = result.get("has_more", 0)
                        logger.info(
                            f"sync_msg 成功: {len(msg_list)} 条消息, "
                            f"has_more={has_more}"
                        )

                        for msg in msg_list:
                            # origin=3 表示客户发送的消息
                            if msg.get("origin") == 3:
                                content = msg.get("text", {}).get("content", "")
                                external_userid = msg.get("external_userid", "")
                                open_kfid = msg.get("open_kfid", "")
                                msgid = msg.get("msgid", "")

                                if not content:
                                    continue

                                logger.info(
                                    f"微信客服消息 [{external_userid[:15]}...]: "
                                    f"{content[:50]}..."
                                )

                                # 走 AI 处理管线
                                kf_msg_data = {
                                    "from_user_name": external_userid,
                                    "content": content,
                                    "msg_type": "text",
                                    "msg_id": msgid,
                                    "open_kfid": open_kfid,
                                }
                                reply = handler.handle(kf_msg_data)

                                if reply and open_kfid:
                                    ok = kf_client.send_msg(
                                        touser=external_userid,
                                        open_kfid=open_kfid,
                                        msgid=msgid,
                                        content=reply,
                                    )
                                    if ok:
                                        logger.info(
                                            f"微信客服回复成功: {reply[:50]}..."
                                        )
                                    else:
                                        logger.error("微信客服回复失败")

                        # 如果 has_more=1，继续拉取（简单循环，最多5次防死循环）
                        loop_count = 0
                        next_cursor = result.get("next_cursor", "")
                        while result.get("has_more") == 1 and loop_count < 5:
                            loop_count += 1
                            result = kf_client.sync_msg(
                                cursor=next_cursor,
                                token=token_from_event,
                            )
                            if result.get("errcode") == 0:
                                for msg in result.get("msg_list", []):
                                    if msg.get("origin") == 3:
                                        content = msg.get("text", {}).get(
                                            "content", ""
                                        )
                                        external_userid = msg.get(
                                            "external_userid", ""
                                        )
                                        open_kfid = msg.get("open_kfid", "")
                                        msgid = msg.get("msgid", "")

                                        if not content:
                                            continue

                                        kf_msg_data = {
                                            "from_user_name": external_userid,
                                            "content": content,
                                            "msg_type": "text",
                                            "msg_id": msgid,
                                            "open_kfid": open_kfid,
                                        }
                                        reply = handler.handle(kf_msg_data)
                                        if reply and open_kfid:
                                            kf_client.send_msg(
                                                touser=external_userid,
                                                open_kfid=open_kfid,
                                                msgid=msgid,
                                                content=reply,
                                            )
                                next_cursor = result.get("next_cursor", "")
                            else:
                                logger.error(
                                    f"sync_msg 翻页失败: "
                                    f"errcode={result.get('errcode')}"
                                )
                                break
                    else:
                        errcode = result.get("errcode")
                        errmsg = result.get("errmsg", "")
                        logger.error(
                            f"sync_msg 失败: errcode={errcode}, errmsg={errmsg}"
                        )

                        # 48002 = api forbidden, 需要权限配置
                        if errcode == 48002:
                            logger.error(
                                "⚠️  sync_msg 返回 48002 (api forbidden) — "
                                "自建应用没有微信客服 API 权限！"
                            )

                # 其他事件（如 subscribe/unsubscribe）直接返回 success
                return "success"

            # ========================================================
            # 分支 C: 其他消息类型（图片/语音等）
            # ========================================================
            else:
                logger.info(f"未处理的消息类型: {msg_type}")

        except ET.ParseError as e:
            logger.error(f"XML 解析失败: {e}")
        except Exception as e:
            logger.error(f"处理消息异常: {e}", exc_info=True)

        # 所有异常情况返回 success，避免企业微信重复推送
        return "success"

    return bp


# ============================================================
# XML 解析 / 构造 工具函数
# ============================================================

def _parse_message_xml(xml_str: str) -> dict:
    """解析企业微信推送的消息 XML（自建应用 & 微信客服通用）"""
    root = ET.fromstring(xml_str)

    msg = {
        "to_user_name": _get_xml_text(root, "ToUserName"),
        "from_user_name": _get_xml_text(root, "FromUserName"),
        "create_time": _get_xml_text(root, "CreateTime"),
        "msg_type": _get_xml_text(root, "MsgType"),
        "msg_id": _get_xml_text(root, "MsgId"),
        "agent_id": _get_xml_text(root, "AgentID"),
    }

    msg_type = msg["msg_type"]

    if msg_type == "text":
        msg["content"] = _get_xml_text(root, "Content")
    elif msg_type == "image":
        msg["pic_url"] = _get_xml_text(root, "PicUrl")
        msg["media_id"] = _get_xml_text(root, "MediaId")
    elif msg_type == "voice":
        msg["media_id"] = _get_xml_text(root, "MediaId")
        msg["recognition"] = _get_xml_text(root, "Recognition")
    elif msg_type == "event":
        msg["event"] = _get_xml_text(root, "Event")
        msg["event_key"] = _get_xml_text(root, "EventKey")
        msg["token"] = _get_xml_text(root, "Token")
        msg["open_kfid"] = _get_xml_text(root, "OpenKfId")

    return msg


def _get_xml_text(element, tag: str) -> str:
    """安全地从 XML 元素获取文本"""
    child = element.find(tag)
    return child.text.strip() if child is not None and child.text else ""


def _build_reply_xml(msg_data: dict, content: str) -> str:
    """构造自建应用回复的 XML 明文"""
    return (
        f"<xml>"
        f"<ToUserName><![CDATA[{msg_data.get('from_user_name', '')}]]></ToUserName>"
        f"<FromUserName><![CDATA[{msg_data.get('to_user_name', '')}]]></FromUserName>"
        f"<CreateTime>{int(time.time())}</CreateTime>"
        f"<MsgType><![CDATA[text]]></MsgType>"
        f"<Content><![CDATA[{content}]]></Content>"
        f"</xml>"
    )


def _build_encrypted_xml(encrypt: str, msg_signature: str,
                         timestamp: str, nonce: str) -> str:
    """构造加密后的完整 XML 响应"""
    return (
        f"<xml>"
        f"<Encrypt><![CDATA[{encrypt}]]></Encrypt>"
        f"<MsgSignature><![CDATA[{msg_signature}]]></MsgSignature>"
        f"<TimeStamp>{timestamp}</TimeStamp>"
        f"<Nonce><![CDATA[{nonce}]]></Nonce>"
        f"</xml>"
    )
