"""
企业微信消息加解密（WXBizMsgCrypt）

企业微信回调消息使用 AES-256-CBC 加密，
需要实现：验证签名、解密消息、加密回复
"""

import base64
import hashlib
import struct
import time
import secrets
from loguru import logger

# 尝试导入加密库
try:
    from Crypto.Cipher import AES
except ImportError:
    try:
        from Cryptodome.Cipher import AES
    except ImportError:
        AES = None


class WXBizMsgCrypt:
    """企业微信消息加解密"""

    BLOCK_SIZE = 32  # AES-256 的 block size

    def __init__(self, token: str, encoding_aes_key: str, corp_id: str):
        """
        Args:
            token: 回调 Token（自己设置的字符串）
            encoding_aes_key: 回调 EncodingAESKey（43位随机字符串）
            corp_id: 企业 ID（CorpID）
        """
        if AES is None:
            raise ImportError(
                "需要安装 pycryptodome 或 pycrypto 库\n"
                "请运行: pip install pycryptodome"
            )

        self.token = token
        self.corp_id = corp_id

        # EncodingAESKey 是 Base64 编码的 AES 密钥（43字符→32字节）
        self.aes_key = base64.b64decode(encoding_aes_key + "=")

        if len(self.aes_key) != 32:
            raise ValueError(f"AES 密钥长度错误: {len(self.aes_key)}, 期望 32")

    def verify_signature(
        self, msg_signature: str, timestamp: str, nonce: str, echostr: str
    ) -> bool:
        """
        验证消息签名

        Args:
            msg_signature: 企业微信发来的签名
            timestamp: 时间戳
            nonce: 随机数
            echostr: 加密的随机字符串

        Returns:
            签名是否有效
        """
        sign = self._generate_signature(timestamp, nonce, echostr)
        return sign == msg_signature

    def decrypt_echostr(self, echostr: str) -> str:
        """
        解密 URL 验证时的 echostr（用于首次配置回调 URL）

        Args:
            echostr: 加密的随机字符串

        Returns:
            解密后的明文字符串
        """
        decrypted = self._aes_decrypt(echostr)
        # 去掉随机16字节前缀 + 4字节长度 + corp_id 后缀
        content = self._parse_plain_text(decrypted)
        return content

    def decrypt_message(
        self, encrypted_xml: str, msg_signature: str, timestamp: str, nonce: str
    ) -> str:
        """
        解密企业微信推送的消息

        Args:
            encrypted_xml: XML 中的 <Encrypt> 部分
            msg_signature: 消息签名
            timestamp: 时间戳
            nonce: 随机数

        Returns:
            解密后的 XML 字符串
        """
        # 1. 验证签名
        sign = self._generate_signature(timestamp, nonce, encrypted_xml)
        if sign != msg_signature:
            logger.error(f"消息签名验证失败: expect={sign}, got={msg_signature}")
            raise ValueError("消息签名无效")

        # 2. 解密
        decrypted = self._aes_decrypt(encrypted_xml)

        # 3. 解析明文
        plain_text = self._parse_plain_text(decrypted)
        return plain_text

    def encrypt_message(self, reply_xml: str) -> str:
        """
        加密回复消息

        Args:
            reply_xml: 明文 XML 回复

        Returns:
            加密后的 XML 字符串
        """
        # 拼接: 随机16字节 + 网络字节序的长度(4) + 明文 + corp_id
        random_bytes = secrets.token_bytes(16)
        text_bytes = reply_xml.encode("utf-8")
        corp_bytes = self.corp_id.encode("utf-8")

        plain = (
            random_bytes
            + struct.pack("!I", len(text_bytes))
            + text_bytes
            + corp_bytes
        )

        # PKCS7 填充
        plain = self._pkcs7_pad(plain)

        # AES 加密
        iv = self.aes_key[:16]  # IV 使用 AES Key 的前 16 字节
        cipher = AES.new(self.aes_key, AES.MODE_CBC, iv)
        encrypted = cipher.encrypt(plain)

        # Base64 编码
        return base64.b64encode(encrypted).decode()

    # ---- 内部方法 ----

    def _generate_signature(self, timestamp: str, nonce: str, encrypt: str) -> str:
        """生成 SHA1 签名"""
        s = "".join(sorted([self.token, timestamp, nonce, encrypt]))
        return hashlib.sha1(s.encode()).hexdigest()

    def _aes_decrypt(self, encrypted_text: str) -> bytes:
        """AES 解密"""
        cipher_text = base64.b64decode(encrypted_text)
        iv = self.aes_key[:16]
        cipher = AES.new(self.aes_key, AES.MODE_CBC, iv)
        decrypted = cipher.decrypt(cipher_text)
        return self._pkcs7_unpad(decrypted)

    def _parse_plain_text(self, decrypted: bytes) -> str:
        """
        解析明文结构: random(16) + msg_len(4, big-endian) + msg + corpid

        返回去掉前缀和 corp_id 后的纯消息文本
        """
        # 跳过随机16字节前缀
        content = decrypted[16:]

        # 读取4字节消息长度（网络字节序/大端）
        msg_len = struct.unpack("!I", content[:4])[0]

        # 提取消息
        msg = content[4 : 4 + msg_len].decode("utf-8")

        return msg

    @staticmethod
    def _pkcs7_pad(data: bytes, block_size: int = BLOCK_SIZE) -> bytes:
        """PKCS7 填充"""
        pad_len = block_size - (len(data) % block_size)
        return data + bytes([pad_len] * pad_len)

    @staticmethod
    def _pkcs7_unpad(data: bytes, block_size: int = BLOCK_SIZE) -> bytes:
        """去除 PKCS7 填充"""
        pad_len = data[-1]
        if pad_len < 1 or pad_len > block_size:
            raise ValueError(f"PKCS7 填充长度异常: {pad_len}")
        return data[:-pad_len]
