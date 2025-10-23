"""
智能查重机制核心模块
基于简化的数组关系方案实现卡牌内容和配置变更检测
"""

import hashlib
import json
import logging
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional, Any
from enum import Enum

from aqt import mw


def _is_cancelled(flag) -> bool:
    if flag is None:
        return False
    if hasattr(flag, 'is_set'):
        try:
            return flag.is_set()
        except Exception:
            return False
    return getattr(flag, 'processing_cancelled', False)


class DetectionAction(Enum):
    """检测结果动作枚举"""
    SKIP = "SKIP"           # 跳过处理
    CREATE = "CREATE"       # 创建新笔记
    UPDATE = "UPDATE"       # 更新现有笔记


@dataclass
class DetectionResult:
    """检测结果"""
    action: DetectionAction
    reason: str
    metadata: Dict[str, Any]
    
    def __init__(self, action: str, reason: str, metadata: Dict[str, Any] = None):
        self.action = DetectionAction(action)
        self.reason = reason
        self.metadata = metadata or {}


@dataclass
class ProcessingConfig:
    """处理配置类"""
    system_prompt: str
    model: str
    target_deck: str
    target_note_type: str
    enable_lazy_cleanup: bool = True

    @staticmethod
    def normalize_text(text: str) -> str:
        """
        标准化文本内容，去除格式差异

        Args:
            text: 原始文本

        Returns:
            标准化后的文本
        """
        if not text:
            return ""

        import re

        # 1. 替换各种空白字符为普通空格（包括制表符、零宽空格等）
        # 扩展零宽字符的范围
        text = re.sub(r'[\t\u00A0\u1680\u2000-\u200D\u202F\u205F\u3000\uFEFF]', ' ', text)

        # 2. 标准化换行符（统一为\n）
        text = text.replace('\r\n', '\n').replace('\r', '\n')

        # 3. 将多个连续空格合并为单个空格（在分行之前处理）
        text = re.sub(r' +', ' ', text)

        # 4. 按行处理
        lines = text.split('\n')

        # 5. 去除每行首尾的空格
        lines = [line.strip() for line in lines]

        # 6. 去除多余的空行（连续的空行合并为单个空行）
        normalized_lines = []
        prev_empty = False
        for line in lines:
            if line == "":
                if not prev_empty:
                    normalized_lines.append(line)
                prev_empty = True
            else:
                normalized_lines.append(line)
                prev_empty = False

        # 7. 去除文本开头和结尾的空行
        while normalized_lines and normalized_lines[0] == "":
            normalized_lines.pop(0)
        while normalized_lines and normalized_lines[-1] == "":
            normalized_lines.pop()

        return '\n'.join(normalized_lines)

    @property
    def normalized_system_prompt(self) -> str:
        """获取标准化后的System Prompt"""
        return self.normalize_text(self.system_prompt)

    @property
    def hash(self) -> str:
        """计算配置哈希值（使用标准化后的system_prompt）"""
        # 使用标准化后的system_prompt计算哈希
        # 去重键不再包含目标卡组（target_deck）
        normalized_prompt = self.normalized_system_prompt
        content = f"{normalized_prompt}|{self.model}|{self.target_note_type}"
        return hashlib.sha256(content.encode('utf-8')).hexdigest()
    
    @property
    def short_hash(self) -> str:
        """获取短哈希值（用于显示）"""
        return self.hash[:8]
    
    def to_dict(self) -> Dict[str, str]:
        """转换为字典"""
        return {
            "system_prompt": self.system_prompt,  # 保存原始版本供显示使用
            "normalized_system_prompt": self.normalized_system_prompt,  # 保存标准化版本供比较使用
            "model": self.model,
            "target_deck": self.target_deck,
            "target_note_type": self.target_note_type,
            "enable_lazy_cleanup": getattr(self, 'enable_lazy_cleanup', True),
            "hash": self.hash
        }

    @classmethod
    def from_dict(cls, data: Dict[str, str]) -> 'ProcessingConfig':
        """从字典创建配置对象"""
        return cls(
            system_prompt=data.get("system_prompt", ""),
            model=data.get("model", ""),
            target_deck=data.get("target_deck", ""),
            target_note_type=data.get("target_note_type", "")
        )


def calculate_content_hash(note) -> str:
    """
    计算笔记内容哈希值
    
    Args:
        note: Anki笔记对象
        
    Returns:
        str: 内容的SHA256哈希值
    """
    try:
        # 获取所有字段内容
        fields_content = []
        for field_name in note.keys():
            field_value = note[field_name] or ""
            # 清理HTML标签和空白字符
            clean_value = field_value.strip()
            fields_content.append(f"{field_name}:{clean_value}")
        
        # 合并所有字段内容
        combined_content = "|".join(fields_content)
        
        # 计算哈希值
        return hashlib.sha256(combined_content.encode('utf-8')).hexdigest()
        
    except Exception as e:
        logging.error(f"计算内容哈希失败: {e}")
        return ""


def note_exists(note_id: int) -> bool:
    """
    检查笔记是否存在
    
    Args:
        note_id: 笔记ID
        
    Returns:
        bool: 笔记是否存在
    """
    try:
        note = mw.col.get_note(note_id)
        return note is not None
    except:
        return False


class SimpleRelationshipManager:
    """简化的关系管理器"""
    
    def __init__(self, storage_dir: Path):
        """
        初始化关系管理器

        Args:
            storage_dir: 存储目录路径
        """
        self.storage_dir = storage_dir
        self.cache_file = storage_dir / "processing_history.json"
        self.logger = logging.getLogger(__name__)
        self.processing_history = self._load_history()

        # 确保存储目录存在
        self.storage_dir.mkdir(parents=True, exist_ok=True)
    
    def _load_history(self) -> Dict[str, Any]:
        """加载处理历史"""
        try:
            if self.cache_file.exists():
                with open(self.cache_file, 'r', encoding='utf-8') as f:
                    data = json.load(f)
                    # 使用模块级别的logger，因为self.logger可能还未初始化
                    logger = logging.getLogger(__name__)
                    logger.info(f"✅ 加载处理历史：{len(data)} 个源笔记")
                    return data
        except Exception as e:
            # 使用模块级别的logger
            logger = logging.getLogger(__name__)
            logger.error(f"❌ 加载处理历史失败: {e}")

        return {}
    
    def _save_history(self):
        """保存处理历史"""
        try:
            with open(self.cache_file, 'w', encoding='utf-8') as f:
                json.dump(self.processing_history, f, ensure_ascii=False, indent=2)
            self.logger.debug("✅ 处理历史已保存")
            # 同步更新用户主目录中的单一备份文件（不包含任何敏感信息）
            try:
                from pathlib import Path as _Path
                backup_path = _Path.home() / "anki_ai_optimizer_cache_backup.json"
                with open(backup_path, 'w', encoding='utf-8') as bf:
                    json.dump(self.processing_history, bf, ensure_ascii=False, indent=2)
                self.logger.debug(f"💾 已更新缓存备份: {backup_path}")
            except Exception as be:
                # 备份失败不影响主流程
                self.logger.warning(f"⚠️ 更新缓存备份失败: {be}")
        except Exception as e:
            self.logger.error(f"❌ 保存处理历史失败: {e}")
    
    def find_relationship_for_config(self, source_note_id: int, config: ProcessingConfig) -> Optional[Dict[str, Any]]:
        """
        查找源笔记在特定配置下的关系
        
        Args:
            source_note_id: 源笔记ID
            config: 处理配置
            
        Returns:
            Optional[Dict]: 匹配的关系数据，如果没有找到则返回None
        """
        source_key = f"note_{source_note_id}"
        source_data = self.processing_history.get(source_key)
        
        if not source_data or not source_data.get("relationships"):
            return None
        
        # 遍历关系数组查找匹配的配置
        for relationship in source_data["relationships"]:
            if relationship.get("config_hash") == config.hash:
                return relationship

        return None

    def _get_note_deck_name(self, note_id: int) -> Optional[str]:
        """获取笔记当前所在卡组名称（取其第一张卡片的卡组）"""
        try:
            # 通过nid查找卡片
            card_ids = mw.col.find_cards(f"nid:{note_id}")
            if not card_ids:
                return None
            card = mw.col.get_card(card_ids[0])
            did = getattr(card, 'did', None)
            if did is None:
                return None
            deck = mw.col.decks.get(did)
            return deck.get('name') if isinstance(deck, dict) else None
        except Exception:
            return None

    def find_relationship_for_config_in_deck(self, source_note_id: int, config: ProcessingConfig) -> Optional[Dict[str, Any]]:
        """
        在指定配置且目标卡组为 config.target_deck 的前提下，查找关系

        - 仅当目标笔记在整个 Anki 中被删除（note 不存在）时，才清理该关系（受 enable_lazy_cleanup 控制）
        - 目标笔记仅搬到其他卡组时，不清理关系
        - 尽量在遍历期间完成局部自愈（懒清理），并返回仍位于目标卡组的第一条匹配关系
        """
        source_key = f"note_{source_note_id}"
        source_data = self.processing_history.get(source_key)

        if not source_data or not source_data.get("relationships"):
            return None

        relationships = source_data["relationships"]
        dirty = False
        selected_relationship: Optional[Dict[str, Any]] = None

        # 遍历时进行局部懒清理（仅限当前配置），并选择仍在目标卡组的关系
        for relationship in list(relationships):
            if relationship.get("config_hash") != config.hash:
                continue

            target_note_id = relationship.get("target_note_id")

            # 懒清理：仅当目标笔记在整个 Anki 中不存在时才移除该关系
            if getattr(config, "enable_lazy_cleanup", True) and not note_exists(target_note_id):
                try:
                    relationships.remove(relationship)
                    dirty = True
                    self.logger.info(
                        f"🧹 懒清理：移除已删除目标的关系 源笔记 {source_note_id} → 目标笔记 {target_note_id}"
                    )
                except Exception as e:
                    self.logger.warning(f"懒清理移除关系失败: {e}")
                continue

            # 目标笔记仍存在：仅当其当前卡组等于目标卡组时被选中
            deck_name = self._get_note_deck_name(target_note_id)
            if deck_name and deck_name == config.target_deck and selected_relationship is None:
                selected_relationship = relationship
                # 不立即返回，继续遍历以便顺带清理更多无效关系

        if dirty:
            self._save_history()

        return selected_relationship

    def add_relationship(self, source_note_id: int, target_note_id: int, config: ProcessingConfig):
        """
        添加新的关系
        
        Args:
            source_note_id: 源笔记ID
            target_note_id: 目标笔记ID
            config: 处理配置
        """
        try:
            source_key = f"note_{source_note_id}"
            source_note = mw.col.get_note(source_note_id)
            
            new_relationship = {
                "target_note_id": target_note_id,
                "config_hash": config.hash,
                "content_hash": calculate_content_hash(source_note),
                "last_processed": datetime.now().isoformat(),
                "processing_count": 1,
                "created_at": datetime.now().isoformat(),
                "config_info": {
                    "model": config.model,
                    "target_note_type": config.target_note_type,
                    "short_hash": config.short_hash
                }
            }
            
            # 确保源笔记数据存在
            if source_key not in self.processing_history:
                self.processing_history[source_key] = {"relationships": []}
            
            # 添加到关系数组
            self.processing_history[source_key]["relationships"].append(new_relationship)
            
            self._save_history()
            self.logger.info(f"✅ 添加关系：源笔记 {source_note_id} → 目标笔记 {target_note_id} (配置: {config.short_hash})")
            
        except Exception as e:
            self.logger.error(f"❌ 添加关系失败: {e}")
    
    def update_relationship(self, source_note_id: int, config: ProcessingConfig, target_note_id: Optional[int] = None):
        """
        更新现有关系
        
        Args:
            source_note_id: 源笔记ID
            config: 处理配置
        """
        try:
            relationship = None
            if target_note_id is not None:
                # 优先按目标笔记ID精确定位关系
                source_key = f"note_{source_note_id}"
                source_data = self.processing_history.get(source_key)
                if source_data and source_data.get("relationships"):
                    for rel in source_data["relationships"]:
                        if rel.get("config_hash") == config.hash and rel.get("target_note_id") == target_note_id:
                            relationship = rel
                            break
            if relationship is None:
                # 回退：按配置哈希匹配第一条
                relationship = self.find_relationship_for_config(source_note_id, config)
            
            if relationship:
                source_note = mw.col.get_note(source_note_id)
                relationship.update({
                    "content_hash": calculate_content_hash(source_note),
                    "last_processed": datetime.now().isoformat(),
                    "processing_count": relationship.get("processing_count", 0) + 1
                })
                
                self._save_history()
                self.logger.info(f"✅ 更新关系：源笔记 {source_note_id} (配置: {config.short_hash})")
            else:
                self.logger.warning(f"⚠️ 未找到要更新的关系：源笔记 {source_note_id}")
                
        except Exception as e:
            self.logger.error(f"❌ 更新关系失败: {e}")
    
    def cleanup_invalid_relationships(self) -> int:
        """
        清理无效关系（源笔记或目标笔记已删除）
        
        Returns:
            int: 清理的关系数量
        """
        cleaned_count = 0
        
        try:
            for source_key, source_data in list(self.processing_history.items()):
                if not source_data.get("relationships"):
                    continue
                
                # 获取源笔记ID
                try:
                    source_note_id = int(source_key.replace("note_", ""))
                except ValueError:
                    continue
                
                # 过滤有效关系
                valid_relationships = []
                
                for relationship in source_data["relationships"]:
                    target_note_id = relationship.get("target_note_id")
                    
                    if note_exists(target_note_id) and note_exists(source_note_id):
                        valid_relationships.append(relationship)
                    else:
                        cleaned_count += 1
                        self.logger.info(f"🗑️ 清理无效关系：源笔记 {source_note_id} → 目标笔记 {target_note_id}")
                
                if valid_relationships:
                    source_data["relationships"] = valid_relationships
                else:
                    # 如果没有有效关系，删除整个源笔记记录
                    del self.processing_history[source_key]
                    self.logger.info(f"🗑️ 删除源笔记记录：{source_key}")
            
            if cleaned_count > 0:
                self._save_history()
                self.logger.info(f"✅ 清理完成，共清理 {cleaned_count} 个无效关系")
            
        except Exception as e:
            self.logger.error(f"❌ 清理无效关系失败: {e}")
        
        return cleaned_count
    
    def get_statistics(self) -> Dict[str, Any]:
        """
        获取统计信息
        
        Returns:
            Dict: 统计信息
        """
        try:
            total_sources = len(self.processing_history)
            total_relationships = sum(
                len(data.get("relationships", [])) 
                for data in self.processing_history.values()
            )
            
            config_counts = {}
            model_counts = {}
            
            for source_data in self.processing_history.values():
                for relationship in source_data.get("relationships", []):
                    # 统计配置分布
                    config_hash = relationship.get("config_hash", "unknown")[:8]
                    config_counts[config_hash] = config_counts.get(config_hash, 0) + 1
                    
                    # 统计模型分布
                    config_info = relationship.get("config_info", {})
                    model = config_info.get("model", "unknown")
                    model_counts[model] = model_counts.get(model, 0) + 1
            
            return {
                "total_sources": total_sources,
                "total_relationships": total_relationships,
                "average_relationships_per_source": round(total_relationships / max(total_sources, 1), 2),
                "config_distribution": config_counts,
                "model_distribution": model_counts,
                "cache_file_size": self.cache_file.stat().st_size if self.cache_file.exists() else 0
            }
            
        except Exception as e:
            self.logger.error(f"❌ 获取统计信息失败: {e}")
            return {}


def check_processing_needed_simple(source_note_id: int, config: ProcessingConfig,
                                 relationship_manager: SimpleRelationshipManager) -> DetectionResult:
    """
    简化版查重检测逻辑

    Args:
        source_note_id: 源笔记ID
        config: 处理配置
        relationship_manager: 关系管理器

    Returns:
        DetectionResult: 检测结果
    """
    logger = logging.getLogger(__name__)

    try:
        # 查找当前目标卡组下的关系（按配置 + 目标卡组实时匹配）
        existing_relationship = relationship_manager.find_relationship_for_config_in_deck(source_note_id, config)

        if not existing_relationship:
            # 情况2：首次处理或新配置
            logger.debug(f"🆕 源笔记 {source_note_id} 首次处理或新配置 (配置: {config.short_hash})")
            return DetectionResult("CREATE", "首次处理或新配置", {})

        # 情况1：存在关系，检查目标笔记是否存在
        target_note_id = existing_relationship.get("target_note_id")

        if not note_exists(target_note_id):
            # 目标笔记已删除，需要重新创建
            logger.warning(f"⚠️ 目标笔记 {target_note_id} 已删除，将重新创建")

            # 懒清理开关：根据配置决定是否就地移除无效关系
            do_cleanup = True
            try:
                do_cleanup = bool(getattr(config, "enable_lazy_cleanup", True))
            except Exception:
                do_cleanup = True

            if do_cleanup:
                # 清理无效关系
                source_key = f"note_{source_note_id}"
                source_data = relationship_manager.processing_history.get(source_key)
                if source_data and "relationships" in source_data:
                    source_data["relationships"] = [
                        r for r in source_data["relationships"]
                        if r.get("target_note_id") != target_note_id
                    ]
                    relationship_manager._save_history()
            else:
                logger.info("⚠️ 配置禁用懒清理：保留缓存记录，不执行就地清理")

            return DetectionResult("CREATE", "目标笔记已删除，重新创建", {})

        # 检查内容变化
        source_note = mw.col.get_note(source_note_id)
        current_content_hash = calculate_content_hash(source_note)
        stored_content_hash = existing_relationship.get("content_hash", "")

        content_changed = current_content_hash != stored_content_hash

        if not content_changed:
            # 情况1.1：内容和配置均无变化
            logger.debug(f"⏭️ 源笔记 {source_note_id} 内容无变化，跳过处理")
            return DetectionResult("SKIP", "内容和配置均无变化", existing_relationship)
        else:
            # 情况1.3：内容有变化，更新现有目标笔记
            logger.debug(f"🔄 源笔记 {source_note_id} 内容已变化，需要更新目标笔记 {target_note_id}")
            return DetectionResult("UPDATE", "内容已变化，更新现有目标笔记", existing_relationship)

    except Exception as e:
        logger.error(f"❌ 检测处理需求失败: {e}")
        return DetectionResult("CREATE", f"检测失败，默认创建: {str(e)}", {})


def update_existing_note(target_note_id: int, ai_response_data: Dict[str, Any],
                        target_fields: List[str]) -> bool:
    """
    直接更新现有目标笔记

    Args:
        target_note_id: 目标笔记ID
        ai_response_data: AI响应数据
        target_fields: 目标字段列表

    Returns:
        bool: 更新是否成功
    """
    logger = logging.getLogger(__name__)

    try:
        # 获取目标笔记
        target_note = mw.col.get_note(target_note_id)

        # 更新字段内容
        updated_fields = []
        for field_name in target_fields:
            if field_name in ai_response_data:
                old_value = target_note[field_name] or ""
                new_value = str(ai_response_data[field_name]) or ""

                # 比较内容是否真的有变化
                if old_value.strip() != new_value.strip():
                    target_note[field_name] = new_value
                    updated_fields.append(field_name)

        if updated_fields:
            # 保存更新
            mw.col.update_note(target_note)
            logger.info(f"✅ 已更新笔记 {target_note_id}，更新字段: {updated_fields}")
            return True
        else:
            logger.info(f"📝 笔记 {target_note_id} 内容无实际变化，跳过更新")
            return True

    except Exception as e:
        logger.error(f"❌ 更新笔记 {target_note_id} 失败: {e}")
        return False


def extract_note_data(note) -> Dict[str, Any]:
    """
    提取笔记数据用于AI处理

    Args:
        note: Anki笔记对象

    Returns:
        Dict: 笔记数据字典
    """
    try:
        note_data = {
            "note_id": note.id,
            "note_type": note.note_type()["name"],
            "fields": {}
        }

        # 提取所有字段
        for field_name in note.keys():
            note_data["fields"][field_name] = note[field_name] or ""

        return note_data

    except Exception as e:
        logging.error(f"提取笔记数据失败: {e}")
        return {"note_id": getattr(note, 'id', 0), "fields": {}}


def process_with_intelligent_deduplication(source_note_ids: List[int], config: ProcessingConfig,
                                         api_service, progress_callback=None,
                                         cancellation_flag=None) -> Dict[str, Any]:
    """
    使用智能查重机制处理笔记

    Args:
        source_note_ids: 源笔记ID列表
        config: 处理配置
        api_service: API服务实例
        progress_callback: 进度回调函数
        cancellation_flag: 取消标志对象

    Returns:
        Dict: 处理结果统计
    """
    logger = logging.getLogger(__name__)

    # 初始化关系管理器
    from pathlib import Path
    import os

    # 获取插件数据目录
    addon_dir = Path(os.path.dirname(os.path.dirname(__file__)))
    storage_dir = addon_dir / "user_files" / "duplicate_detection"
    relationship_manager = SimpleRelationshipManager(storage_dir)

    # 结果统计
    results = {
        "skipped": [],
        "created": [],
        "updated": [],
        "failed": [],
        "total": len(source_note_ids)
    }

    logger.info(f"🚀 开始智能查重处理：{len(source_note_ids)} 个笔记")

    try:
        # 第一阶段：批量检测
        detection_plan = []
        total_source_notes = len(source_note_ids)

        for i, source_note_id in enumerate(source_note_ids):
            # 检查取消标志
            if _is_cancelled(cancellation_flag):
                logger.info("🛑 处理在检测阶段被取消")
                return results

            detection_result = check_processing_needed_simple(source_note_id, config, relationship_manager)
            detection_plan.append((source_note_id, detection_result))

            # 更新进度
            if progress_callback:
                progress_callback(i + 1, total_source_notes, f"检测中: {i + 1}/{total_source_notes}")

        # 统计检测结果
        skip_count = sum(1 for _, result in detection_plan if result.action == DetectionAction.SKIP)
        create_count = sum(1 for _, result in detection_plan if result.action == DetectionAction.CREATE)
        update_count = sum(1 for _, result in detection_plan if result.action == DetectionAction.UPDATE)

        logger.info(f"📊 检测完成：跳过 {skip_count}，创建 {create_count}，更新 {update_count}")

        # 第二阶段：执行处理
        processed_count = 0
        total_to_process = create_count + update_count

        if progress_callback:
            if total_to_process > 0:
                progress_callback(0, total_to_process, f"创建与更新进度: 0/{total_to_process}")
            else:
                progress_callback(0, 1, "处理中: 无需处理")

        cancelled = False
        for source_note_id, detection_result in detection_plan:
            # 检查取消标志
            if _is_cancelled(cancellation_flag):
                logger.info("🛑 处理在执行阶段被取消")
                cancelled = True
                break

            try:
                if detection_result.action == DetectionAction.SKIP:
                    results["skipped"].append(source_note_id)

                elif detection_result.action == DetectionAction.CREATE:
                    # 创建新笔记
                    success = _create_new_note(source_note_id, config, api_service,
                                                relationship_manager, cancellation_flag)
                    if success is None:
                        logger.info("🛑 创建阶段检测到取消，终止后续处理")
                        cancelled = True
                        break
                    if success:
                        results["created"].append(source_note_id)
                    else:
                        results["failed"].append(source_note_id)

                    processed_count += 1

                elif detection_result.action == DetectionAction.UPDATE:
                    # 更新现有笔记
                    success = _update_existing_note_with_ai(source_note_id, config, api_service,
                                                          relationship_manager, detection_result.metadata,
                                                          cancellation_flag)
                    if success is None:
                        logger.info("🛑 更新阶段检测到取消，终止后续处理")
                        cancelled = True
                        break
                    if success:
                        results["updated"].append(source_note_id)
                    else:
                        results["failed"].append(source_note_id)

                    processed_count += 1

                # 如果取消则退出主循环
                if _is_cancelled(cancellation_flag):
                    logger.info("🛑 处理中断，退出循环")
                    cancelled = True
                    break

                # 更新进度
                if progress_callback and total_to_process > 0:
                    progress_callback(processed_count, total_to_process,
                                      f"创建与更新进度: {processed_count}/{total_to_process}")

            except Exception as e:
                logger.error(f"❌ 处理笔记 {source_note_id} 失败: {e}")
                results["failed"].append(source_note_id)

        if cancelled and cancellation_flag and _is_cancelled(cancellation_flag):
            logger.info("🛑 处理被取消，终止执行阶段")
            return results

        # 保存所有更改
        mw.col.save()

        logger.info(f"✅ 处理完成：跳过 {len(results['skipped'])}，创建 {len(results['created'])}，"
                   f"更新 {len(results['updated'])}，失败 {len(results['failed'])}")

    except Exception as e:
        logger.error(f"❌ 智能查重处理失败: {e}")

    return results
def _create_new_note(source_note_id: int, config: ProcessingConfig, api_service,
                    relationship_manager: SimpleRelationshipManager,
                    cancellation_flag=None) -> Optional[bool]:
    """
    创建新笔记

    Args:
        source_note_id: 源笔记ID
        config: 处理配置
        api_service: API服务实例
        relationship_manager: 关系管理器

    Returns:
        bool: 是否成功
    """
    logger = logging.getLogger(__name__)

    try:
        # 获取源笔记数据
        source_note = mw.col.get_note(source_note_id)
        note_data = extract_note_data(source_note)

        # 预先获取目标模板与字段，用于Responses API严格JSON Schema
        target_model = None
        for m in mw.col.models.all():
            if m['name'] == config.target_note_type:
                target_model = m
                break

        if not target_model:
            logger.error(f"❌ 未找到目标模板: {config.target_note_type}")
            return False

        target_fields = [field['name'] for field in target_model['flds']]

        # 调用AI处理（传入目标字段，便于启用Responses JSON Schema约束）
        ai_response = api_service.process_note(note_data, config.model, config.system_prompt, target_fields, cancellation_flag)

        if _is_cancelled(cancellation_flag):
            logger.info(f"🛑 取消创建笔记 {source_note_id}")
            return None

        if not ai_response.success:
            logger.error(f"❌ AI处理失败: {ai_response.error_message}")
            return False

        # 解析AI响应
        import json
        try:
            if isinstance(ai_response.content, dict):
                parsed_data = ai_response.content
            else:
                # 处理可能包含代码块的响应
                content = ai_response.content
                if "```json" in content:
                    json_start = content.find("```json") + 7
                    json_end = content.find("```", json_start)
                    if json_end != -1:
                        content = content[json_start:json_end].strip()
                elif "```" in content:
                    json_start = content.find("```") + 3
                    json_end = content.find("```", json_start)
                    if json_end != -1:
                        content = content[json_start:json_end].strip()

                parsed_data = json.loads(content)
        except json.JSONDecodeError as e:
            logger.error(f"❌ JSON解析失败: {e}")
            return False

        # 获取目标字段（已在调用前计算）
        # target_fields 已存在

        # 验证字段完整性
        missing_fields = [field for field in target_fields if field not in parsed_data]
        if missing_fields:
            logger.error(f"❌ AI响应缺少字段: {missing_fields}")
            return False

        # 在任何数据库写入前再次检查取消，严格跳过写入
        if _is_cancelled(cancellation_flag):
            logger.info(f"🛑 检测到取消，跳过创建数据库写入: 源笔记 {source_note_id}")
            return None

        # 创建新笔记
        new_note = mw.col.new_note(target_model)

        # 填充字段
        for field_name in target_fields:
            if field_name in parsed_data:
                new_note[field_name] = str(parsed_data[field_name])

        # 获取目标卡组ID
        target_deck_id = mw.col.decks.id(config.target_deck)

        # 添加到目标卡组
        mw.col.add_note(new_note, target_deck_id)

        # 创建关系
        relationship_manager.add_relationship(source_note_id, new_note.id, config)

        logger.info(f"✅ 成功创建笔记: 源笔记 {source_note_id} → 目标笔记 {new_note.id}")
        return True

    except Exception as e:
        logger.error(f"❌ 创建新笔记失败: {e}")
        return False


def _update_existing_note_with_ai(source_note_id: int, config: ProcessingConfig, api_service,
                                 relationship_manager: SimpleRelationshipManager,
                                 relationship_metadata: Dict[str, Any],
                                 cancellation_flag=None) -> Optional[bool]:
    """
    使用AI更新现有笔记

    Args:
        source_note_id: 源笔记ID
        config: 处理配置
        api_service: API服务实例
        relationship_manager: 关系管理器
        relationship_metadata: 关系元数据

    Returns:
        bool: 是否成功
    """
    logger = logging.getLogger(__name__)

    try:
        # 获取目标笔记ID
        target_note_id = relationship_metadata.get("target_note_id")
        if not target_note_id:
            logger.error("❌ 关系元数据中缺少目标笔记ID")
            return False

        # 获取源笔记数据
        source_note = mw.col.get_note(source_note_id)
        note_data = extract_note_data(source_note)

        # 获取目标笔记与字段（用于严格Schema）
        target_note = mw.col.get_note(target_note_id)
        target_fields = [field['name'] for field in target_note.note_type()['flds']]

        # 调用AI处理（传入目标字段）
        ai_response = api_service.process_note(note_data, config.model, config.system_prompt, target_fields, cancellation_flag)

        if _is_cancelled(cancellation_flag):
            logger.info(f"🛑 取消更新笔记 {source_note_id}")
            return None

        if not ai_response.success:
            logger.error(f"❌ AI处理失败: {ai_response.error_message}")
            return False

        # 解析AI响应
        import json
        try:
            if isinstance(ai_response.content, dict):
                parsed_data = ai_response.content
            else:
                # 处理可能包含代码块的响应
                content = ai_response.content
                if "```json" in content:
                    json_start = content.find("```json") + 7
                    json_end = content.find("```", json_start)
                    if json_end != -1:
                        content = content[json_start:json_end].strip()
                elif "```" in content:
                    json_start = content.find("```") + 3
                    json_end = content.find("```", json_start)
                    if json_end != -1:
                        content = content[json_start:json_end].strip()

                parsed_data = json.loads(content)
        except json.JSONDecodeError as e:
            logger.error(f"❌ JSON解析失败: {e}")
            return False

        # 目标笔记与字段已在调用前获取

        # 在任何数据库写入前再次检查取消，严格跳过写入
        if _is_cancelled(cancellation_flag):
            logger.info(f"🛑 检测到取消，跳过更新数据库写入: 源笔记 {source_note_id}")
            return None

        # 更新笔记
        if update_existing_note(target_note_id, parsed_data, target_fields):
            # 更新关系（精确到当前目标笔记）
            relationship_manager.update_relationship(source_note_id, config, target_note_id=target_note_id)
            logger.info(f"✅ 成功更新笔记: 源笔记 {source_note_id} → 目标笔记 {target_note_id}")
            return True
        else:
            return False

    except Exception as e:
        logger.error(f"❌ 更新现有笔记失败: {e}")
        return False
