# CLAUDE.md — 赛博分身 项目交接文档

> 最后更新: 2026-07-03 凌晨 | 当前状态: 微信客服消息接入调试中

---

## 项目概述

做一个 AI 分身：用我和朋友的微信聊天记录训练 Prompt，对接 DeepSeek，通过**企业微信 + 微信客服**接入微信，拥有我的性格和聊天习惯，可以被动回复 + 主动发消息。

---

## 当前进度总览

### ✅ 已完成

| 模块 | 文件 | 说明 |
|------|------|------|
| AI 核心 | `src/ai_core/` | DeepSeek 客户端 + Prompt 构造器 + 上下文管理 |
| 记忆系统 | `src/memory/` | 短期记忆 + 长期记忆（SQLite） |
| 企业微信 | `src/wechat_enterprise/callback.py` | 回调加解密（自建应用 + 微信客服 两种格式） |
| 企业微信 | `src/wechat_enterprise/send_message.py` | 自建应用消息发送（WeComSender） |
| 企业微信 | `src/wechat_enterprise/kf_client.py` | 微信客服 API（sync_msg + send_msg） |
| 调度器 | `src/scheduler/proactive.py` | 主动消息（每5分钟随机概率 + 勿扰 + 话题池） |
| 路由 | `src/router/handler.py` | 消息处理管线（含 8 个彩蛋） |
| 数据处理 | `src/data_processing/` | 清洗 → 结构化 → 性格提取（3万条，3971对） |
| 入口 | `main.py` | Flask 主程序 |
| 配置 | `.env` | 企业微信 + DeepSeek 凭据已填 |
| 隧道 | `tools/cloudflared.exe` | 公网访问已通 |
| 训练数据 | `data/processed/turns.jsonl` | 3971 对对话 |
| 性格画像 | `data/personality/` | style_profile.json + system_prompt_manual.txt |
| 彩蛋 | `easter_eggs.yaml` | 8 个触发词 |

### 🔄 调试中（当前卡点）

**微信客服消息回复还不通**：

- ✅ 回调 URL 已验证通过
- ✅ `kf_msg_or_event` 事件能收到
- ❌ `sync_msg` API 调用返回 `errcode=48002` (api forbidden)
- **根因**: 自建应用没有微信客服 API 的调用权限

**最后尝试的修复**（TODO明天）:
1. 在 kf.weixin.qq.com → 开发配置 → 查找 Secret
2. 在企业微信后台 → 应用管理 → 微信客服 → 选「企业内部开发」→ 选自建应用授权
3. 自建应用已配可信 IP `110.191.181.55`

---

## 启动命令

```bash
# 终端1: 启动 Flask
conda activate cyber-me
cd "D:\python_learning\Vscode的尝试\vscode的项目\赛博分身"
python main.py

# 终端2: 启动隧道（另一个终端窗口）
cd "D:\python_learning\Vscode的尝试\vscode的项目\赛博分身"
.\tools\cloudflared.exe tunnel --url http://localhost:5000
```

重启 Flask:
```bash
taskkill /f /im python.exe
conda activate cyber-me
cd "D:\python_learning\Vscode的尝试\vscode的项目\赛博分身"
python main.py
```

---

## 关键配置

### .env（已填写）
```
WECOM_CORP_ID=ww********************
WECOM_AGENT_ID=1000002
WECOM_SECRET=************************
WECOM_TOKEN=******************
WECOM_ENCODING_AES_KEY=*******************************************
DEEPSEEK_API_KEY=sk-********************************
DEEPSEEK_BASE_URL=https://api.deepseek.com
MY_NAME=泽观穆三
FRIEND_USER_ID=friend_user_id   ← 等跑通后填
```

### 当前 cloudflared URL
```
https://prostate-solving-interactions-vary.trycloudflare.com
```
(每次 cloudflared 重启都会变)

### 微信客服回调配置
- 平台: https://kf.weixin.qq.com/
- URL: `https://prostate-solving-interactions-vary.trycloudflare.com/wecom/callback`
- Token: `Mtoa4iGqUBk9i1nUm`
- EncodingAESKey: `kozAqnG4yybdClRCS6C7P0KflCOz5pKHN4ycA2QF2o8`

---

## 明天继续的步骤

### 优先级1: 解决 48002 权限

1. 打开 https://kf.weixin.qq.com/ → 看看「开发配置」里有没有 **Secret** 字段
   - 如果有: 复制到 `.env` 加一行 `WECOM_KF_SECRET=xxx`，我来改代码用这个 secret
   - 如果没有: 说明需要用自建应用的 secret，那问题在授权没生效

2. 企业微信后台 → 自建应用 → 随便改个描述 → 保存（触发配置刷新）
3. 等 5 分钟后发消息测试

### 优先级2: 如果 48002 持续

可能需要查看错误详情: https://open.work.weixin.qq.com/devtool/query?e=48002

### 优先级3: 跑通后的步骤

1. 填 `.env` 里的 `FRIEND_USER_ID`（从日志中获取）
2. 测试完整对话: 微信发"你好" → AI 自动回复
3. 校准 system_prompt_manual.txt（加更多对话样本）
4. 让朋友扫码正式使用

### 可选: 长期部署
- 买域名（~¥10/年）绑定 Cloudflare Tunnel → URL 固定
- 或买 VPS（¥68/年）直接部署

---

## 消息处理流程

```
微信用户发消息
  → 微信客服平台收到
  → POST 回调到 /wecom/callback（加密XML）
  → callback.decrypt_message() 解密
  → 识别 event=kf_msg_or_event
  → KfClient.sync_msg() 拉取消息内容
  → MessageHandler.handle() 生成 AI 回复
  → KfClient.send_msg() 发送回复
```

```
日志路径: logs/app.log
健康检查: http://localhost:5000/health
运行状态: http://localhost:5000/status
```

---

## 手动校准 AI 风格
编辑 `data/personality/system_prompt_manual.txt`（不会被自动覆盖）
直接加对话例子即可，比如:
```
例7：
她：你好烦
你：切 你才烦[捂脸]
```
