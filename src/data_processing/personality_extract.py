"""
性格特征提取模块
从聊天记录中分析"我"的语言风格、口头禅、emoji使用习惯等
"""

import json
import re
from collections import Counter
from pathlib import Path
from loguru import logger


class PersonalityExtractor:
    """从聊天记录中提取性格和语言特征"""

    def __init__(self, conversations_path: str, my_name: str = None):
        """
        Args:
            conversations_path: 结构化对话 JSON 路径
            my_name:            自己的名字/备注（用于筛选"我"的消息）
        """
        self.conversations_path = Path(conversations_path)
        if not self.conversations_path.exists():
            raise FileNotFoundError(f"文件不存在: {conversations_path}")

        self.my_name = my_name
        self.data = None
        self.my_messages = []
        self.friend_messages = []

    def extract(self) -> dict:
        """
        执行完整的性格特征提取

        Returns:
            性格画像 dict，可直接用于 PromptBuilder.update_from_analysis()
        """
        logger.info(f"开始性格特征提取: {self.conversations_path}")

        # 1. 加载数据
        self._load_data()

        # 2. 分离"我"和"朋友"的消息
        self._split_messages()

        my_msgs = self.my_messages
        if not my_msgs:
            logger.error("未找到'我'的消息，请检查数据或设置 MY_NAME 环境变量")
            return {}

        logger.info(f"分析 '我' 的消息: {len(my_msgs)} 条")

        # 3. 各项分析
        profile = {
            "name": self.my_name or "我",
            "style": {},
            "habits": {},
            "catchphrases": {},
            "stats": {},
        }

        # 语言风格分析
        profile["style"].update(self._analyze_style(my_msgs))

        # Emoji 分析
        profile["style"]["common_emojis"], profile["style"]["emote_frequency"] = \
            self._analyze_emoji(my_msgs)

        # 口头禅分析
        profile["catchphrases"] = self._analyze_catchphrases(my_msgs)

        # 聊天习惯分析
        profile["habits"].update(self._analyze_habits(my_msgs))

        # 统计信息
        profile["stats"] = self._compute_stats(my_msgs)

        # 4. 保存结果
        output_path = self.conversations_path.parent.parent / "personality"
        output_path.mkdir(parents=True, exist_ok=True)
        self._save(profile, output_path)

        logger.info(f"性格特征提取完成 -> {output_path}")
        return profile

    def _load_data(self):
        """加载结构化数据"""
        with open(self.conversations_path, "r", encoding="utf-8") as f:
            self.data = json.load(f)

    def _split_messages(self):
        """从对话中分离'我'和'朋友'的消息"""
        conversations = self.data.get("conversations", [self.data])

        for conv in conversations:
            if isinstance(conv, dict):
                msgs = conv.get("messages", [])
            else:
                msgs = conv

            for msg in msgs:
                role = msg.get("role", "")
                content = msg.get("content", "")

                if role == "me" or role == "assistant":
                    self.my_messages.append({
                        "content": content,
                        "time": msg.get("time", ""),
                    })
                elif role == "friend" or role == "user":
                    self.friend_messages.append({
                        "content": content,
                        "time": msg.get("time", ""),
                    })

    def _analyze_style(self, messages: list[dict]) -> dict:
        """分析语言风格"""
        contents = [m["content"] for m in messages if m["content"].strip()]

        if not contents:
            return {}

        # 消息长度统计
        lengths = [len(c) for c in contents]
        avg_len = round(sum(lengths) / len(lengths), 1)

        # 句号使用频率
        period_count = sum(1 for c in contents if c.rstrip().endswith("。"))
        period_ratio = round(period_count / len(contents), 2)

        # 空格使用频率（在中文语境中，用空格代替标点）
        space_count = sum(1 for c in contents if "  " in c or " " in c)
        space_ratio = round(space_count / len(contents), 2)

        # 语气词分析
        tone_words = ["哈哈", "嘿嘿", "嘻嘻", "呵呵", "啊", "吧", "嘛", "呀",
                      "啦", "呢", "哦", "嗯", "哎", "咳", "哇", "哟"]
        tone_counter = Counter()
        for c in contents:
            for word in tone_words:
                tone_counter[word] += c.count(word)
        top_tones = [w for w, _ in tone_counter.most_common(8) if tone_counter[w] > 0]

        return {
            "avg_msg_length": int(avg_len),
            "use_period": period_ratio > 0.3,  # 超过30%的消息以句号结尾
            "use_space_instead_punctuation": space_ratio > 0.2,
            "tone_words": top_tones[:6] if top_tones else ["哈哈", "啊", "吧", "嘛"],
        }

    def _analyze_emoji(self, messages: list[dict]) -> tuple[list[str], str]:
        """分析 emoji 使用"""
        contents = [m["content"] for m in messages if m["content"].strip()]

        # Emoji 正则（匹配常见 emoji 字符）
        emoji_pattern = re.compile(
            r'[\U0001F300-\U0001F9FF]|'       # 表情符号 & 补充符号
            r'[\U0001FA00-\U0001FA6F]|'        # 扩展-A
            r'[\U0001FA70-\U0001FAFF]|'        # 扩展
            r'[☀-➿]|'                # 杂项符号
            r'[✂-➰]|'                # 装饰符号
            r'[‍]|'                        # 零宽连接
            r'[️]'                         # 变体选择器
        )

        emoji_counter = Counter()
        total_emoji = 0
        msgs_with_emoji = 0

        for c in contents:
            found = emoji_pattern.findall(c)
            if found:
                msgs_with_emoji += 1
                total_emoji += len(found)
                for e in found:
                    emoji_counter[e] += 1

        top_emojis = [e for e, _ in emoji_counter.most_common(10) if emoji_counter[e] > 0]

        # 频率评估
        emoji_ratio = msgs_with_emoji / max(len(contents), 1)
        if emoji_ratio > 0.5:
            freq = "高"
        elif emoji_ratio > 0.2:
            freq = "中"
        else:
            freq = "低"

        return top_emojis[:8], freq

    def _analyze_catchphrases(self, messages: list[dict]) -> dict:
        """分析口头禅和固定表达"""
        contents = [m["content"] for m in messages if m["content"].strip()]

        # 预定义的常见口头禅类别
        categories = {
            "agree": ["对对对", "确实", "是的", "没错", "对的", "有道理", "正解"],
            "surprise": ["我靠", "不是吧", "真的假的", "天哪", "卧槽", "我去"],
            "comfort": ["没事没事", "抱抱", "太难了", "不哭", "摸摸"],
            "complaint": ["累死了", "不想动", "烦死了", "困死了", "好难", "救命"],
            "laugh": ["哈哈哈哈", "笑死", "草", "xs", "hhh", "哈哈哈"],
        }

        result = {}
        for category, phrases in categories.items():
            counter = Counter()
            for c in contents:
                for phrase in phrases:
                    counter[phrase] += c.count(phrase)
            # 取出现最多的 3 个
            top = [p for p, cnt in counter.most_common(3) if cnt > 0]
            if top:
                result[category] = top
            else:
                result[category] = phrases[:2]  # 默认值

        return result

    def _analyze_habits(self, messages: list[dict]) -> dict:
        """分析聊天习惯"""
        from collections import defaultdict

        if not messages:
            return {}

        hour_counter = defaultdict(int)
        has_time = False

        for msg in messages:
            time_str = msg.get("time", "")
            if not time_str:
                continue
            try:
                # 尝试提取小时
                hour = self._extract_hour(time_str)
                if hour is not None:
                    hour_counter[hour] += 1
                    has_time = True
            except (ValueError, TypeError):
                continue

        habits = {
            "morning": "一般不主动发早安，除非特殊情况",
            "evening": "活跃，喜欢聊日常、吐槽",
            "friend_tired": "先共情，再追问原因",
            "friend_good_news": "反应热烈，多用！！和emoji",
            "friend_sharing": "积极回应，表现得很感兴趣",
        }

        if has_time:
            # 判定活跃时段
            morning_msgs = sum(hour_counter[h] for h in range(6, 12))
            afternoon_msgs = sum(hour_counter[h] for h in range(12, 18))
            evening_msgs = sum(hour_counter[h] for h in range(18, 24))
            night_msgs = sum(hour_counter[h] for h in range(0, 6))

            total = sum([morning_msgs, afternoon_msgs, evening_msgs, night_msgs])
            if total > 0:
                evening_ratio = evening_msgs / total
                if evening_ratio > 0.4:
                    habits["evening"] = "非常活跃，大量聊天集中在晚上"
                if morning_msgs / total > 0.2:
                    habits["morning"] = "早上也会发消息，习惯问候早安"

        return habits

    def _compute_stats(self, messages: list[dict]) -> dict:
        """计算统计信息"""
        contents = [m["content"] for m in messages if m["content"].strip()]
        lengths = [len(c) for c in contents]

        return {
            "total_messages": len(messages),
            "total_text_messages": len(contents),
            "avg_message_length": round(sum(lengths) / max(len(lengths), 1), 1),
            "min_length": min(lengths) if lengths else 0,
            "max_length": max(lengths) if lengths else 0,
            "median_length": sorted(lengths)[len(lengths) // 2] if lengths else 0,
        }

    @staticmethod
    def _extract_hour(time_str: str) -> int | None:
        """从时间字符串中提取小时"""
        # 2025-06-01 18:30:00
        patterns = [
            r"(\d{1,2}):(\d{2}):(\d{2})$",    # HH:MM:SS
            r"(\d{1,2}):(\d{2})$",              # HH:MM
            r"T(\d{1,2}):",                     # T18:...
        ]
        for pattern in patterns:
            match = re.search(pattern, str(time_str))
            if match:
                return int(match.group(1))
        return None

    def _save(self, profile: dict, output_dir: Path):
        """保存分析结果"""
        # JSON 格式（供程序读取）
        json_path = output_dir / "style_profile.json"
        with open(json_path, "w", encoding="utf-8") as f:
            json.dump(profile, f, ensure_ascii=False, indent=2)
        logger.info(f"性格画像 JSON 已保存: {json_path}")

        # TXT 格式（供人阅读）
        txt_path = output_dir / "system_prompt.txt"
        with open(txt_path, "w", encoding="utf-8") as f:
            f.write(f"# 性格分析报告 — {profile['name']}\n\n")

            f.write("## 统计分析\n")
            stats = profile.get("stats", {})
            f.write(f"- 总消息数: {stats.get('total_messages', '?')}\n")
            f.write(f"- 文字消息: {stats.get('total_text_messages', '?')}\n")
            f.write(f"- 平均长度: {stats.get('avg_message_length', '?')} 字\n")

            f.write("\n## 语言风格\n")
            style = profile.get("style", {})
            f.write(f"- 平均消息长度: {style.get('avg_msg_length', '?')} 字\n")
            f.write(f"- 使用句号结尾: {'是' if style.get('use_period') else '否'}\n")
            f.write(f"- 使用空格代替标点: {'是' if style.get('use_space_instead_punctuation') else '否'}\n")
            f.write(f"- 常用语气词: {', '.join(style.get('tone_words', []))}\n")
            f.write(f"- 常用Emoji ({style.get('emote_frequency', '?')}频率): "
                    f"{' '.join(style.get('common_emojis', []))}\n")

            f.write("\n## 口头禅\n")
            catchphrases = profile.get("catchphrases", {})
            for cat, phrases in catchphrases.items():
                f.write(f"- {cat}: {' / '.join(phrases)}\n")

            f.write("\n## 聊天习惯\n")
            habits = profile.get("habits", {})
            for k, v in habits.items():
                f.write(f"- {v}\n")

        logger.info(f"性格分析报告已保存: {txt_path}")


# ---- 命令行入口 ----

if __name__ == "__main__":
    import sys

    if len(sys.argv) < 2:
        print("用法: python personality_extract.py <conversations.json> [我的名字]")
        print("示例: python personality_extract.py data/processed/conversations.json 小明")
        sys.exit(1)

    extractor = PersonalityExtractor(
        conversations_path=sys.argv[1],
        my_name=sys.argv[2] if len(sys.argv) > 2 else None,
    )
    profile = extractor.extract()

    print("\n" + "=" * 50)
    print("性格分析结果摘要")
    print("=" * 50)
    print(f"平均消息长度: {profile.get('style', {}).get('avg_msg_length', '?')} 字")
    print(f"常用语气词: {', '.join(profile.get('style', {}).get('tone_words', []))}")
    print(f"常用Emoji: {''.join(profile.get('style', {}).get('common_emojis', []))}")
    print(f"Emoji频率: {profile.get('style', {}).get('emote_frequency', '?')}")
