"""
安全存储工具
替代keyring，提供API Key的安全存储功能
使用Anki用户目录进行加密存储
"""

import os
import json
import base64
import hashlib
from pathlib import Path
from typing import Optional, Dict, Any
from datetime import datetime
from aqt import mw


class SecureStorage:
    """安全存储类，用于存储API Keys等敏感信息"""
    
    def __init__(self):
        self.storage_dir = self._get_storage_dir()
        self.storage_file = self.storage_dir / "secure_keys.dat"
        self._ensure_storage_dir()
        
    def _get_storage_dir(self) -> Path:
        """获取存储目录"""
        # 使用Anki的用户数据目录
        if hasattr(mw, 'pm') and mw.pm:
            # Anki 2.1.50+ 使用profile manager
            profile_dir = Path(mw.pm.profileFolder())
            return profile_dir / "addons_data" / "ai_english_reading_optimizer"
        else:
            # 备用方案：使用插件目录
            addon_dir = Path(__file__).parent.parent
            return addon_dir / "user_files" / "secure_data"
            
    def _ensure_storage_dir(self):
        """确保存储目录存在"""
        self.storage_dir.mkdir(parents=True, exist_ok=True)
        
    def _get_encryption_key(self) -> bytes:
        """获取加密密钥（基于用户环境生成）"""
        # 使用用户特定信息生成密钥
        user_info = f"{os.path.expanduser('~')}{self.storage_dir}"
        return hashlib.sha256(user_info.encode('utf-8')).digest()
        
    def _simple_encrypt(self, data: str) -> str:
        """简单加密（XOR + Base64）"""
        key = self._get_encryption_key()
        encrypted_bytes = bytearray()
        
        for i, byte in enumerate(data.encode('utf-8')):
            encrypted_bytes.append(byte ^ key[i % len(key)])
            
        return base64.b64encode(encrypted_bytes).decode('utf-8')
        
    def _simple_decrypt(self, encrypted_data: str) -> str:
        """简单解密"""
        try:
            key = self._get_encryption_key()
            encrypted_bytes = base64.b64decode(encrypted_data.encode('utf-8'))
            decrypted_bytes = bytearray()
            
            for i, byte in enumerate(encrypted_bytes):
                decrypted_bytes.append(byte ^ key[i % len(key)])
                
            return decrypted_bytes.decode('utf-8')
        except Exception:
            return ""
            
    def _load_storage(self) -> Dict[str, Any]:
        """加载存储数据"""
        if not self.storage_file.exists():
            return {}
            
        try:
            with open(self.storage_file, 'r', encoding='utf-8') as f:
                encrypted_data = f.read().strip()
                if not encrypted_data:
                    return {}
                    
            decrypted_data = self._simple_decrypt(encrypted_data)
            return json.loads(decrypted_data) if decrypted_data else {}
        except Exception:
            return {}
            
    def _save_storage(self, data: Dict[str, Any]):
        """保存存储数据"""
        try:
            json_data = json.dumps(data, ensure_ascii=False, indent=2)
            encrypted_data = self._simple_encrypt(json_data)
            
            with open(self.storage_file, 'w', encoding='utf-8') as f:
                f.write(encrypted_data)
        except Exception:
            pass
            
    def set_password(self, service: str, username: str, password: str):
        """设置密码"""
        data = self._load_storage()
        
        if service not in data:
            data[service] = {}
            
        data[service][username] = {
            'password': password,
            'updated_at': datetime.now().isoformat()
        }
        
        self._save_storage(data)
        
    def get_password(self, service: str, username: str) -> Optional[str]:
        """获取密码"""
        data = self._load_storage()

        if service in data and username in data[service]:
            stored_value = data[service][username]

            # 兼容旧格式：如果存储的是字符串，直接返回
            if isinstance(stored_value, str):
                return stored_value

            # 新格式：如果存储的是字典，返回password字段
            elif isinstance(stored_value, dict):
                return stored_value.get('password')

        return None
        
    def delete_password(self, service: str, username: str):
        """删除密码"""
        data = self._load_storage()
        
        if service in data and username in data[service]:
            del data[service][username]
            
            # 如果服务下没有其他用户，删除整个服务
            if not data[service]:
                del data[service]
                
            self._save_storage(data)
            
    def list_services(self) -> list:
        """列出所有服务"""
        data = self._load_storage()
        return list(data.keys())
        
    def list_usernames(self, service: str) -> list:
        """列出指定服务的所有用户名"""
        data = self._load_storage()
        
        if service in data:
            return list(data[service].keys())
            
        return []


# 全局实例
_secure_storage = None

def get_secure_storage() -> SecureStorage:
    """获取安全存储实例"""
    global _secure_storage
    if _secure_storage is None:
        _secure_storage = SecureStorage()
    return _secure_storage

# 便捷函数
def set_password(service: str, username: str, password: str):
    """设置密码"""
    get_secure_storage().set_password(service, username, password)

def get_password(service: str, username: str) -> Optional[str]:
    """获取密码"""
    return get_secure_storage().get_password(service, username)

def delete_password(service: str, username: str):
    """删除密码"""
    get_secure_storage().delete_password(service, username)
