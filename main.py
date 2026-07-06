"""
赛博分身 —— 主入口
Flask Web 服务，整合企业微信回调（自建应用 + 微信客服）+
AI核心 + 记忆系统 + 主动消息调度

启动:
  conda activate cyber-me
  python main.py

隧道（另一个终端）:
  ./tools/cloudflared.exe tunnel --url http://localhost:5000
"""

import os
import sys
import threading
from pathlib import Path

import yaml
from flask import Flask
from loguru import logger
from dotenv import load_dotenv

# 加载 .env
load_dotenv()

BASE_DIR = Path(__file__).parent
sys.path.insert(0, str(BASE_DIR))

# Windows 终端默认 GBK，不处理 emoji 会报 UnicodeEncodeError
# 把 stdout 替换为 UTF-8 编码的 wrapper
if sys.platform == "win32":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

# ---------- 日志 ----------
logger.remove()
logger.add(
    sys.stdout,
    level="INFO",
    format="<green>{time:HH:mm:ss}</green> | <level>{level: <7}</level> | <level>{message}</level>",
)
logger.add(
    "logs/app.log",
    level="DEBUG",
    rotation="10 MB",
    retention="30 days",
    encoding="utf-8",
)


def load_config() -> dict:
    """加载 config.yaml"""
    config_path = BASE_DIR / "config.yaml"
    if not config_path.exists():
        logger.error(f"配置文件不存在: {config_path}")
        sys.exit(1)
    with open(config_path, "r", encoding="utf-8") as f:
        return yaml.safe_load(f)


def create_app(config: dict):
    """创建 Flask 应用并初始化所有模块"""
    app = Flask(__name__)

    # ---- 凭据 ----
    corp_id = os.getenv("WECOM_CORP_ID", "")
    agent_id = os.getenv("WECOM_AGENT_ID", "")
    secret = os.getenv("WECOM_SECRET", "")
    token = os.getenv("WECOM_TOKEN", "")
    aes_key = os.getenv("WECOM_ENCODING_AES_KEY", "")
    deepseek_key = os.getenv("DEEPSEEK_API_KEY")
    deepseek_url = os.getenv("DEEPSEEK_BASE_URL", "https://api.deepseek.com")

    # ---- 1. 企业微信消息发送器 ----
    from src.wechat_enterprise.send_message import WeComSender
    sender = WeComSender(corp_id=corp_id, agent_id=agent_id, secret=secret)

    # ---- 2. DeepSeek AI ----
    from src.ai_core.deepseek_client import DeepSeekClient
    deepseek = DeepSeekClient(api_key=deepseek_key, base_url=deepseek_url)

    # ---- 3. Prompt 构造器（从真实人格数据加载）----
    from src.ai_core.prompt_builder import PromptBuilder
    prompt_builder = PromptBuilder()

    # ---- 4. 上下文管理 ----
    from src.ai_core.context_manager import ContextManager
    ctx_cfg = config.get("context", {})
    context_mgr = ContextManager(
        max_history_turns=ctx_cfg.get("max_history_turns", 30),
        summary_threshold=ctx_cfg.get("summary_threshold", 50),
    )

    # ---- 5. 长期记忆 ----
    from src.memory.long_term import LongTermMemory
    mem_cfg = config.get("memory", {})
    long_term_memory = LongTermMemory(
        db_path=mem_cfg.get("long_term_db", "data/long_term.db"),
        vector_db_path=mem_cfg.get("vector_db_path", "data/vector_db"),
    )

    # ---- 6. 消息路由 ----
    from src.router.handler import MessageHandler
    handler = MessageHandler(
        deepseek_client=deepseek,
        prompt_builder=prompt_builder,
        context_manager=context_mgr,
        long_term_memory=long_term_memory,
        message_sender=sender,
    )

    # ---- 7. 企业微信加解密 ----
    from src.wechat_enterprise.crypto import WXBizMsgCrypt
    crypto = WXBizMsgCrypt(token=token, encoding_aes_key=aes_key, corp_id=corp_id)

    # ---- 8. 微信客服客户端 ----
    # KF API 可能需要独立的 Secret（权限范围不同）
    # 如果设置了 WECOM_KF_SECRET 则用独立 token，否则复用自建应用的 token
    from src.wechat_enterprise.kf_client import KfClient

    kf_secret = os.getenv("WECOM_KF_SECRET", "")
    if kf_secret:
        # 使用独立的 KF Secret 获取 token
        import requests as _requests
        def _get_kf_token():
            resp = _requests.get(
                "https://qyapi.weixin.qq.com/cgi-bin/gettoken",
                params={"corpid": corp_id, "corpsecret": kf_secret},
                timeout=10,
            )
            data = resp.json()
            if data.get("errcode") == 0:
                return data["access_token"]
            else:
                raise RuntimeError(f"KF access_token 获取失败: {data}")
        kf = KfClient(access_token=_get_kf_token)
        logger.info("KF 客户端使用独立 Secret")
    else:
        # 复用自建应用的 token
        kf = KfClient(access_token=lambda: sender._get_access_token())
        logger.info("KF 客户端复用自建应用 token（如遇 48002，请设置 WECOM_KF_SECRET）")

    # ---- 注册路由 ----
    from src.wechat_enterprise.callback import create_wecom_blueprint
    wecom_bp = create_wecom_blueprint(crypto, handler, kf_client=kf)
    app.register_blueprint(wecom_bp)

    # 健康检查
    @app.route("/health")
    def health():
        return {"status": "ok", "service": "赛博分身"}

    # 运行状态
    @app.route("/status")
    def status():
        mem_count = context_mgr.get_message_count(
            os.getenv("FRIEND_USER_ID", "unknown")
        )
        return {
            "service": "赛博分身",
            "model": config.get("ai", {}).get("model", "deepseek-chat"),
            "memory_messages": mem_count,
            "long_term_facts": len(
                long_term_memory.get_important_facts(
                    os.getenv("FRIEND_USER_ID", "")
                )
            ),
            "easter_eggs": len(handler.easter_eggs),
        }

    # 首页
    @app.route("/")
    def index():
        return """
        <h1>🤖 赛博分身 — 运行中</h1>
        <p>企业微信回调: <code>/wecom/callback</code></p>
        <p>健康检查: <a href="/health">/health</a></p>
        <p>运行状态: <a href="/status">/status</a></p>
        """

    # ---- 存储引用 ----
    app.config["sender"] = sender
    app.config["deepseek"] = deepseek
    app.config["prompt_builder"] = prompt_builder
    app.config["context_mgr"] = context_mgr
    app.config["long_term_memory"] = long_term_memory
    app.config["kf_client"] = kf
    app.config["config"] = config

    # ---- 启动主动消息调度器（后台线程）----
    from src.scheduler.proactive import ProactiveScheduler
    proactive = ProactiveScheduler(
        config=config,
        deepseek_client=deepseek,
        prompt_builder=prompt_builder,
        context_manager=context_mgr,
        long_term_memory=long_term_memory,
        message_sender=sender,
    )

    scheduler_thread = threading.Thread(
        target=proactive.start, daemon=True, name="proactive-scheduler"
    )
    scheduler_thread.start()
    logger.info("主动消息调度器已在后台线程启动")

    app.config["proactive"] = proactive

    return app


# ---------- 程序入口 ----------
if __name__ == "__main__":
    config = load_config()
    app = create_app(config)

    port = int(os.getenv("PORT", 5000))
    debug = os.getenv("FLASK_DEBUG", "false").lower() == "true"

    logger.info(f"🚀 赛博分身启动 — http://0.0.0.0:{port}")
    logger.info(f"   回调URL: http://0.0.0.0:{port}/wecom/callback")
    logger.info(f"   主动消息: {'✅' if config.get('proactive', {}).get('enabled') else '❌'}")
    logger.info(f"   DeepSeek: {config.get('ai', {}).get('model', 'deepseek-chat')}")
    logger.info(f"   人格数据: data/personality/")

    app.run(host="0.0.0.0", port=port, debug=debug)
