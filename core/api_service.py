"""
统一API服务模块
提供OpenAI、Google Gemini、Anthropic Claude的统一接口
支持API密钥验证、聊天完成、批量处理等功能
"""

import asyncio
import json
import time
from abc import ABC, abstractmethod
from typing import Dict, List, Optional, Any, Callable, Tuple
from dataclasses import dataclass
from datetime import datetime
import requests
from ..utils import secure_storage
from ..utils.logger import get_logger
from aqt import mw


def get_plugin_config() -> Dict[str, Any]:
    """安全地获取插件配置"""
    try:
        # 尝试从不同的模块路径获取配置
        possible_names = [
            'ai_english_reading_optimizer',  # 完整插件名
            __name__.split('.')[0],          # 当前模块的根名称
            'anki_ai_plugin'                 # 备用名称
        ]

        for name in possible_names:
            try:
                config = mw.addonManager.getConfig(name)
                if isinstance(config, dict):
                    return config
            except Exception:
                continue

        # 如果都失败了，返回空字典
        return {}
    except Exception:
        return {}


@dataclass
class AIResponse:
    """统一的AI响应格式"""
    content: str
    model: str
    provider: str
    usage: Dict[str, Any]
    finish_reason: str
    response_time: float
    success: bool = True
    error_message: Optional[str] = None


class BaseAPIClient(ABC):
    """API客户端基类"""
    
    def __init__(self, api_key: str, timeout: int = 30):
        self.api_key = api_key
        self.timeout = timeout
        self.logger = get_logger()
    
    @abstractmethod
    def validate_api_key(self) -> Tuple[bool, Optional[str]]:
        """验证API密钥并返回是否有效及失败原因"""
        pass
    
    @abstractmethod
    def chat_completion(self, messages: List[Dict], model: str, **kwargs) -> AIResponse:
        """聊天完成请求"""
        pass
    
    @abstractmethod
    def get_available_models(self) -> List[str]:
        """获取可用模型列表"""
        pass


class OpenAIClient(BaseAPIClient):
    """OpenAI API客户端"""

    def __init__(self, api_key: str, timeout: int = 30):
        super().__init__(api_key, timeout)
        self.base_url = "https://api.openai.com/v1"
    
    def _should_use_max_completion_tokens(self, model: str) -> bool:
        """判断模型是否应该使用max_completion_tokens参数"""
        model_lower = model.lower()

        # 基于官方API发现的需要max_completion_tokens的模型
        new_model_patterns = [
            "gpt-5",           # GPT-5系列 (2025年8月发布)
            "gpt-4.1",         # GPT-4.1系列 (2025年4月发布)
            "gpt-4o-2024",     # 2024年后的GPT-4o模型
            "gpt-4-turbo-2024" # 2024年后的GPT-4 Turbo模型
        ]

        for pattern in new_model_patterns:
            if pattern in model_lower:
                return True

        # 特殊处理：如果模型名包含日期且是2024年或之后，可能需要新参数
        import re
        date_match = re.search(r'(\d{4})', model)
        if date_match:
            year = int(date_match.group(1))
            if year >= 2024:
                return True

        return False

    def _get_model_specific_params(self, model: str, kwargs: Dict) -> Dict:
        """获取模型特定的参数配置"""
        processed_kwargs = kwargs.copy()
        model_lower = model.lower()

        # GPT-5系列需要特殊处理
        if any(pattern in model_lower for pattern in ["gpt-5", "gpt-5-mini", "gpt-5-nano"]):
            # GPT-5系列不支持temperature=0.7，只支持默认值1
            if "temperature" in processed_kwargs:
                if processed_kwargs["temperature"] != 1.0:
                    self.logger.warning(f"⚠️ 模型 {model} 不支持temperature={processed_kwargs['temperature']}，使用默认值1.0")
                    processed_kwargs["temperature"] = 1.0

            # 限制推理强度，避免耗尽输出token
            reasoning_config = processed_kwargs.get("reasoning")
            if not isinstance(reasoning_config, dict):
                reasoning_config = {}
            if reasoning_config.get("effort") != "low":
                reasoning_config["effort"] = "low"
                self.logger.info(f"🧠 为模型 {model} 设置 reasoning.effort=low")
            processed_kwargs["reasoning"] = reasoning_config

        return processed_kwargs

    def _should_use_responses_api(self, model: str) -> bool:
        model_lower = model.lower()
        return any(pattern in model_lower for pattern in ["gpt-5", "gpt-5-mini", "gpt-5-nano"])

    def _responses_completion(self, messages: List[Dict], model: str, headers: Dict[str, str],
                               processed_kwargs: Dict, start_time: float) -> AIResponse:
        """使用 Responses API 处理推理模型"""
        request_messages = []
        for msg in messages:
            content = msg.get("content", "")
            request_messages.append({
                "role": msg.get("role", "user"),
                "content": [{"type": "input_text", "text": content}]
            })

        # 基础payload（Responses API）
        payload = {
            "model": model,
            "input": request_messages
        }

        # 清理可能从上层误传的 response_format（我们会在此处构造官方 json_schema）与非标准键
        processed_kwargs.pop("response_format", None)
        processed_kwargs.pop("verbosity", None)

        # 结构化输出：在 Responses API 中使用 text.format
        schema_fields = processed_kwargs.pop("response_schema_fields", None)
        try:
            if isinstance(schema_fields, (list, tuple)) and schema_fields:
                properties = {str(f): {"type": "string"} for f in schema_fields}
                text_format = {
                    "type": "json_schema",
                    "name": "AnkiFields",
                    "schema": {
                        "type": "object",
                        "additionalProperties": False,
                        "properties": properties,
                        "required": [str(f) for f in schema_fields]
                    },
                    "strict": True
                }
                payload["text"] = {"format": text_format}
                self.logger.debug_log(
                    "启用Responses JSON Schema严格输出",
                    level="info",
                    category="API",
                    extra_info={"required": ",".join([str(f) for f in schema_fields])}
                )
            else:
                payload.setdefault("text", {})["format"] = {"type": "json_object"}
        except Exception:
            payload.pop("text", None)

        # 处理 token 参数映射
        if "max_completion_tokens" in processed_kwargs:
            payload["max_output_tokens"] = processed_kwargs.pop("max_completion_tokens")
        elif "max_tokens" in processed_kwargs:
            payload["max_output_tokens"] = processed_kwargs.pop("max_tokens")

        # 其他常见参数直通
        if "temperature" in processed_kwargs:
            payload["temperature"] = processed_kwargs.pop("temperature")

        # GPT-5 推理控制（reasoning.effort）
        reasoning_config = processed_kwargs.pop("reasoning", None)
        if reasoning_config:
            payload["reasoning"] = reasoning_config

        # 剩余参数直通（确保不包含 response_format）
        processed_kwargs.pop("response_format", None)
        payload.update(processed_kwargs)

        # 记录请求
        request_id = self.logger.generate_api_request_id()
        self.logger.api_request_log(
            request_id=request_id,
            provider="openai",
            url=f"{self.base_url}/responses",
            payload=payload,
            headers=headers
        )
        self.logger.debug_log(f"发送OpenAI Responses请求 {request_id}", "info", "API")
        self.logger.ui_log("✅ 正在发送OpenAI Responses请求...")

        response = requests.post(
            f"{self.base_url}/responses",
            headers=headers,
            json=payload,
            timeout=self.timeout
        )

        response_time = time.time() - start_time

        if response.status_code == 200:
            data = response.json()
            content = self._extract_responses_text(data)
            usage = data.get("usage", {})
            finish_reason = self._extract_responses_finish_reason(data)

            self.logger.api_response_log(
                request_id=request_id,
                provider="openai",
                status_code=response.status_code,
                response_content=content,
                response_time=response_time,
                usage=usage,
                response_headers=dict(response.headers),
                raw=data
            )

            self.logger.debug_log(f"OpenAI Responses请求 {request_id} 成功，响应时间: {response_time:.2f}秒", "info", "API")
            self.logger.ui_log("✅ 收到OpenAI Responses响应")

            return AIResponse(
                content=content,
                model=model,
                provider="openai",
                usage=usage,
                finish_reason=finish_reason,
                response_time=response_time,
                success=True
            )

        error_msg = f"OpenAI Responses请求失败: {response.status_code} - {response.text}"

        try:
            raw_err = response.json()
        except Exception:
            raw_err = response.text
        self.logger.api_response_log(
            request_id=request_id,
            provider="openai",
            status_code=response.status_code,
            response_content=response.text,
            response_time=response_time,
            response_headers=dict(response.headers),
            raw=raw_err
        )

        self.logger.debug_log(f"OpenAI Responses请求 {request_id} 失败: {response.status_code}", "error", "API")
        self.logger.ui_log("❌ OpenAI Responses请求失败")

        return AIResponse(
            content="",
            model=model,
            provider="openai",
            usage={},
            finish_reason="error",
            response_time=response_time,
            success=False,
            error_message=error_msg
        )

    @staticmethod
    def _extract_responses_text(data: Dict[str, Any]) -> str:
        # 优先读取聚合字段 output_text（官方便捷字段）
        agg = data.get("output_text") or data.get("response", {}).get("output_text")
        if isinstance(agg, str) and agg.strip():
            return agg

        # 尝试从output数组中提取text
        output = data.get("output") or data.get("response", {}).get("output")
        if isinstance(output, list):
            for item in output:
                contents = item.get("content")
                if isinstance(contents, list):
                    for content in contents:
                        if content.get("type") in {"text", "output_text", "summary_text"} and content.get("text"):
                            return content.get("text")
        # 兼容content字段
        content_list = data.get("content")
        if isinstance(content_list, list):
            for content in content_list:
                if content.get("type") in {"text", "output_text", "summary_text"} and content.get("text"):
                    return content.get("text")
        # 兜底：返回顶层text
        return data.get("text", "")

    @staticmethod
    def _extract_responses_finish_reason(data: Dict[str, Any]) -> str:
        output = data.get("output")
        if isinstance(output, list):
            for item in output:
                reason = item.get("finish_reason")
                if reason:
                    return reason
        return data.get("finish_reason", "stop")

    def validate_api_key(self) -> Tuple[bool, Optional[str]]:
        """验证OpenAI API密钥并返回失败原因"""
        try:
            headers = {
                "Authorization": f"Bearer {self.api_key}",
                "Content-Type": "application/json"
            }

            data = {
                "model": "gpt-3.5-turbo",
                "messages": [{"role": "user", "content": "Hi"}],
                "max_tokens": 1
            }

            response = requests.post(
                f"{self.base_url}/chat/completions",
                headers=headers,
                json=data,
                timeout=self.timeout
            )

            if response.status_code == 200:
                return True, None

            error_detail = self._extract_openai_error(response)
            self.logger.warning(f"OpenAI API密钥验证失败: {error_detail}")
            return False, error_detail
        except Exception as e:
            self.logger.error(f"OpenAI API密钥验证异常: {e}")
            return False, str(e)

    @staticmethod
    def _extract_openai_error(response: requests.Response) -> str:
        """提取OpenAI返回的错误信息"""
        try:
            data = response.json()
            message = data.get("error", {}).get("message")
            if message:
                return f"HTTP {response.status_code}: {message}"
        except Exception:
            pass

        text = (response.text or "").strip()
        if text:
            return f"HTTP {response.status_code}: {text}"
        return f"HTTP {response.status_code}: 未返回详细错误"
    
    def chat_completion(self, messages: List[Dict], model: str, **kwargs) -> AIResponse:
        """OpenAI聊天完成请求"""
        start_time = time.time()

        self.logger.info(f"🎯 开始OpenAI API请求 - 模型: {model}")

        try:
            headers = {
                "Authorization": f"Bearer {self.api_key}",
                "Content-Type": "application/json"
            }

            # 智能处理参数：新模型使用max_completion_tokens，旧模型使用max_tokens
            processed_kwargs = self._get_model_specific_params(model, kwargs)

            if self._should_use_responses_api(model):
                return self._responses_completion(messages, model, headers, processed_kwargs, start_time)

            if "max_tokens" in processed_kwargs:
                max_tokens_value = processed_kwargs.pop("max_tokens")
                # 检查是否是新版本模型（gpt-5, gpt-4.1等）
                if self._should_use_max_completion_tokens(model):
                    processed_kwargs["max_completion_tokens"] = max_tokens_value
                    self.logger.info(f"🔄 模型 {model} 使用 max_completion_tokens 参数: {max_tokens_value}")
                else:
                    processed_kwargs["max_tokens"] = max_tokens_value
                    self.logger.info(f"🔄 模型 {model} 使用 max_tokens 参数: {max_tokens_value}")

            # chat/completions 不支持 response_schema_fields，确保不传入
            processed_kwargs.pop("response_schema_fields", None)

            data = {
                "model": model,
                "messages": messages,
                "response_format": {"type": "json_object"},  # 强制JSON输出
                **processed_kwargs
            }

            # 生成API请求ID用于追踪
            request_id = self.logger.generate_api_request_id()

            # 记录API请求到专用日志
            self.logger.api_request_log(
                request_id=request_id,
                provider="openai",
                url=f"{self.base_url}/chat/completions",
                payload=data,
                headers=headers
            )

            # 记录调试信息
            self.logger.debug_log(f"发送OpenAI API请求 {request_id}", "info", "API")

            # 记录UI信息
            self.logger.ui_log("✅ 正在发送OpenAI API请求...")

            response = requests.post(
                f"{self.base_url}/chat/completions",
                headers=headers,
                json=data,
                timeout=self.timeout
            )

            response_time = time.time() - start_time

            if response.status_code == 200:
                result = response.json()
                content = result.get('choices', [{}])[0].get('message', {}).get('content', '')
                usage = result.get('usage', {})

                # 记录API响应到专用日志
                self.logger.api_response_log(
                    request_id=request_id,
                    provider="openai",
                    status_code=response.status_code,
                    response_content=content,
                    response_time=response_time,
                    usage=usage,
                    response_headers=dict(response.headers),
                    raw=result
                )

                # 记录调试信息
                self.logger.debug_log(f"OpenAI API请求 {request_id} 成功，响应时间: {response_time:.2f}秒", "info", "API")

                # 记录UI信息
                self.logger.ui_log("✅ 收到OpenAI API响应")

                return AIResponse(
                    content=result["choices"][0]["message"]["content"],
                    model=result["model"],
                    provider="openai",
                    usage=result.get("usage", {}),
                    finish_reason=result["choices"][0]["finish_reason"],
                    response_time=response_time
                )
            else:
                error_msg = f"OpenAI API请求失败: {response.status_code} - {response.text}"

                # 记录API响应到专用日志
                try:
                    raw_err = response.json()
                except Exception:
                    raw_err = response.text
                self.logger.api_response_log(
                    request_id=request_id,
                    provider="openai",
                    status_code=response.status_code,
                    response_content=response.text,
                    response_time=response_time,
                    response_headers=dict(response.headers),
                    raw=raw_err
                )

                # 记录调试信息
                self.logger.debug_log(f"OpenAI API请求 {request_id} 失败: {response.status_code}", "error", "API")

                # 记录UI信息
                self.logger.ui_log("❌ OpenAI API请求失败")

                return AIResponse(
                    content="",
                    model=model,
                    provider="openai",
                    usage={},
                    finish_reason="error",
                    response_time=response_time,
                    success=False,
                    error_message=error_msg
                )

        except Exception as e:
            response_time = time.time() - start_time
            error_msg = f"OpenAI API调用异常: {str(e)}"

            # 记录调试信息
            self.logger.debug_log(f"OpenAI API调用异常: {str(e)}", "error", "API")

            # 记录UI信息
            self.logger.ui_log("❌ OpenAI API调用异常")

            return AIResponse(
                content="",
                model=model,
                provider="openai",
                usage={},
                finish_reason="error",
                response_time=response_time,
                success=False,
                error_message=error_msg
            )
    
    def get_available_models(self) -> List[str]:
        """获取可用模型列表 - 返回硬编码的模型列表（2025年9月验证适配）"""
        # 硬编码的OpenAI模型列表 - 仅包含2025年9月充分验证和适配的模型
        known_models = [
            # 2025年最新GPT-5系列模型（✅ 已验证 + 参数适配）
            "gpt-5",                    # ✅ GPT-5 - 最新旗舰模型 (max_completion_tokens)
            "gpt-5-mini",               # ✅ GPT-5 Mini - 高效版本 (max_completion_tokens)

            # 2025年GPT-4.1系列模型（✅ 已验证 + 参数适配）
            "gpt-4.1",                  # ✅ GPT-4.1 - 升级版本 (max_completion_tokens)

            # 经典稳定的GPT-4系列模型（✅ 已验证）
            "gpt-4o"                    # ✅ GPT-4o - 多模态模型 (max_tokens)
        ]

        self.logger.info(f"✅ 返回{len(known_models)}个OpenAI模型（仅包含2025年9月验证适配的模型）")
        self.logger.debug(f"📋 OpenAI模型列表: {known_models}")
        return known_models.copy()


class GeminiClient(BaseAPIClient):
    """Google Gemini API客户端"""

    def __init__(self, api_key: str, timeout: int = 30):
        super().__init__(api_key, timeout)
        self.base_url = "https://generativelanguage.googleapis.com/v1beta"
    
    def validate_api_key(self) -> Tuple[bool, Optional[str]]:
        """验证Google Gemini API密钥并返回失败原因"""
        try:
            # 调用模型列表接口获取任意模型，避免固定模型导致的404
            response = requests.get(
                f"{self.base_url}/models",
                params={"key": self.api_key, "pageSize": 1},
                timeout=self.timeout
            )

            if response.status_code == 200:
                return True, None

            error_detail = self._extract_gemini_error(response)
            self.logger.warning(f"Gemini API密钥验证失败: {error_detail}")
            return False, error_detail
        except Exception as e:
            self.logger.error(f"Gemini API密钥验证异常: {e}")
            return False, str(e)

    @staticmethod
    def _extract_gemini_error(response: requests.Response) -> str:
        """提取Gemini返回的错误信息"""
        try:
            data = response.json()
            message = data.get("error", {}).get("message")
            if message:
                return f"HTTP {response.status_code}: {message}"
        except Exception:
            pass

        text = (response.text or "").strip()
        if text:
            return f"HTTP {response.status_code}: {text}"
        return f"HTTP {response.status_code}: 未返回详细错误"
    
    def chat_completion(self, messages: List[Dict], model: str, **kwargs) -> AIResponse:
        """Gemini聊天完成请求"""
        start_time = time.time()
        
        try:
            # 转换消息格式为Gemini格式
            contents = []
            system_instruction_parts = []
            for msg in messages:
                if msg.get("role") == "system":
                    # 使用 Gemini 顶层 systemInstruction，而不是将system伪装为user
                    text = msg.get("content", "")
                    if text:
                        system_instruction_parts.append({"text": text})
                elif msg.get("role") == "user":
                    contents.append({
                        "role": "user",
                        "parts": [{"text": msg.get("content", "")}]
                    })
                elif msg.get("role") == "assistant":
                    contents.append({
                        "role": "model",
                        "parts": [{"text": msg.get("content", "")}]
                    })
            
            # 构建生成配置：兼容蛇形/驼峰参数，按模型提供安全默认值
            generation_config = kwargs.copy() if isinstance(kwargs, dict) else {}

            # 统一/转换常见参数
            if "max_tokens" in generation_config and "maxOutputTokens" not in generation_config:
                generation_config["maxOutputTokens"] = generation_config.pop("max_tokens")

            # 兼容思考参数：thinking_config 或 thinkingConfig -> thinkingConfig
            if "thinking_config" in generation_config and "thinkingConfig" not in generation_config:
                generation_config["thinkingConfig"] = generation_config.pop("thinking_config")

            # 为2.5系列提供合理默认的thinking预算，避免MAX_TOKENS
            model_lc = (model or "").lower()
            is_flash = "flash" in model_lc
            is_pro = "pro" in model_lc
            if "thinkingConfig" not in generation_config:
                if is_pro:
                    generation_config["thinkingConfig"] = {"thinkingBudget": 128}
                elif is_flash:
                    generation_config["thinkingConfig"] = {"thinkingBudget": 0}

            # Pro模型默认需要更高的输出上限以容纳思考+结果
            if is_pro:
                mo = generation_config.get("maxOutputTokens")
                if not isinstance(mo, int) or mo < 768:
                    generation_config["maxOutputTokens"] = 768

            # 结构化输出（将上游的 response_schema_fields 转换为 Gemini 的 JSON Schema）
            # OpenAI 路径会传入 response_schema_fields（字段名列表），这里转换为 Gemini 的 responseSchema
            if "response_schema_fields" in generation_config:
                fields = generation_config.pop("response_schema_fields", None)
                try:
                    if isinstance(fields, (list, tuple)) and fields:
                        # Gemini 的 responseSchema 仅支持 JSON Schema 的子集，
                        # 去除 additionalProperties 以避免 INVALID_ARGUMENT 错误
                        schema = {
                            "type": "object",
                            "properties": {str(name): {"type": "string"} for name in fields},
                            "required": list(fields)
                        }
                        # 使用驼峰形式以与 generationConfig 现有键风格一致
                        generation_config["responseMimeType"] = "application/json"
                        generation_config["responseSchema"] = schema
                except Exception:
                    # 结构化约束构建失败时，忽略以不阻断请求
                    pass

            # response_mime_type/response_schema 在v1beta已支持，如果上游直接传入这两个键也原样透传
            data = {
                "contents": contents,
                "generationConfig": generation_config
            }
            if system_instruction_parts:
                # Gemini v1beta 顶层 systemInstruction（无role，仅parts）
                data["systemInstruction"] = {"parts": system_instruction_parts}

            # 生成API请求ID用于追踪
            request_id = self.logger.generate_api_request_id()

            # 记录API请求到专用日志
            self.logger.api_request_log(
                request_id=request_id,
                provider="gemini",
                url=f"{self.base_url}/models/{model}:generateContent",
                payload=data
            )

            # 记录调试信息
            self.logger.debug_log(f"发送Gemini API请求 {request_id}", "info", "API")

            # 记录UI信息
            self.logger.ui_log("✅ 正在发送Gemini API请求...")

            response = requests.post(
                f"{self.base_url}/models/{model}:generateContent?key={self.api_key}",
                json=data,
                timeout=self.timeout
            )

            response_time = time.time() - start_time
            
            if response.status_code == 200:
                result = response.json()
                content = result["candidates"][0]["content"]["parts"][0]["text"]
                usage = result.get("usageMetadata", {})

                # 记录API响应到专用日志
                self.logger.api_response_log(
                    request_id=request_id,
                    provider="gemini",
                    status_code=response.status_code,
                    response_content=content,
                    response_time=response_time,
                    usage=usage,
                    response_headers=dict(response.headers),
                    raw=result
                )

                # 记录调试信息
                self.logger.debug_log(f"Gemini API请求 {request_id} 成功，响应时间: {response_time:.2f}秒", "info", "API")

                # 记录UI信息
                self.logger.ui_log("✅ 收到Gemini API响应")

                return AIResponse(
                    content=content,
                    model=model,
                    provider="google",
                    usage=usage,
                    finish_reason=result["candidates"][0].get("finishReason", "stop"),
                    response_time=response_time
                )
            else:
                error_msg = f"Gemini API请求失败: {response.status_code} - {response.text}"

                # 记录API响应到专用日志
                try:
                    raw_err = response.json()
                except Exception:
                    raw_err = response.text
                self.logger.api_response_log(
                    request_id=request_id,
                    provider="gemini",
                    status_code=response.status_code,
                    response_content=response.text,
                    response_time=response_time,
                    response_headers=dict(response.headers),
                    raw=raw_err
                )

                # 记录调试信息
                self.logger.debug_log(f"Gemini API请求 {request_id} 失败: {response.status_code}", "error", "API")

                # 记录UI信息
                self.logger.ui_log("❌ Gemini API请求失败")

                return AIResponse(
                    content="",
                    model=model,
                    provider="google",
                    usage={},
                    finish_reason="error",
                    response_time=response_time,
                    success=False,
                    error_message=error_msg
                )

        except Exception as e:
            response_time = time.time() - start_time
            error_msg = f"Gemini API调用异常: {str(e)}"

            # 记录调试信息
            self.logger.debug_log(f"Gemini API调用异常: {str(e)}", "error", "API")

            # 记录UI信息
            self.logger.ui_log("❌ Gemini API调用异常")

            return AIResponse(
                content="",
                model=model,
                provider="google",
                usage={},
                finish_reason="error",
                response_time=response_time,
                success=False,
                error_message=error_msg
            )
    
    def get_available_models(self) -> List[str]:
        """获取可用模型列表 - 返回硬编码的模型列表（2025年9月验证适配）"""
        # 硬编码的Gemini模型列表（聚焦最新2.5系列）
        known_models = [
            "gemini-2.5-flash-lite",  # ✅ 2.5 Flash-Lite（成本最优、低延迟）
            "gemini-2.5-flash",       # ✅ 2.5 Flash（性价比最佳，支持Thinking预算）
            "gemini-2.5-pro"           # ✅ 2.5 Pro（复杂推理与多模态理解）
        ]

        self.logger.info(f"✅ 返回{len(known_models)}个Gemini模型（仅包含最新2.5系列）")
        self.logger.debug(f"📋 Gemini模型列表: {known_models}")
        return known_models.copy()


class ClaudeClient(BaseAPIClient):
    """Anthropic Claude API客户端"""

    def __init__(self, api_key: str, timeout: int = 30):
        super().__init__(api_key, timeout)
        self.base_url = "https://api.anthropic.com/v1"
    
    def validate_api_key(self) -> Tuple[bool, Optional[str]]:
        """验证Anthropic Claude API密钥并返回失败原因"""
        try:
            headers = {
                "x-api-key": self.api_key,
                "Content-Type": "application/json",
                "anthropic-version": "2023-06-01"
            }

            data = {
                "model": "claude-3-haiku-20240307",
                "max_tokens": 1,
                "messages": [{"role": "user", "content": "Hi"}]
            }

            response = requests.post(
                f"{self.base_url}/messages",
                headers=headers,
                json=data,
                timeout=self.timeout
            )

            if response.status_code in [200, 400]:
                return True, None

            error_detail = self._extract_claude_error(response)
            self.logger.warning(f"Claude API密钥验证失败: {error_detail}")
            return False, error_detail
        except Exception as e:
            self.logger.error(f"Claude API密钥验证异常: {e}")
            return False, str(e)

    @staticmethod
    def _extract_claude_error(response: requests.Response) -> str:
        """提取Claude返回的错误信息"""
        try:
            data = response.json()
            message = data.get("error", {}).get("message")
            if message:
                return f"HTTP {response.status_code}: {message}"
        except Exception:
            pass

        text = (response.text or "").strip()
        if text:
            return f"HTTP {response.status_code}: {text}"
        return f"HTTP {response.status_code}: 未返回详细错误"

    def chat_completion(self, messages: List[Dict], model: str, **kwargs) -> AIResponse:
        """Claude聊天完成请求"""
        start_time = time.time()

        try:
            headers = {
                "x-api-key": self.api_key,
                "Content-Type": "application/json",
                "anthropic-version": "2023-06-01"
            }

            # 分离system消息和其他消息
            system_message = ""
            user_messages = []

            for msg in messages:
                if msg["role"] == "system":
                    system_message = msg["content"] + "\n\n请确保你的回复是有效的JSON格式。"
                else:
                    user_messages.append(msg)

            # 过滤不被Claude接受的上游通用参数（例如 response_schema_fields）
            safe_kwargs = kwargs.copy() if isinstance(kwargs, dict) else {}
            # Claude Messages API 不接受该键，避免 400: "Extra inputs are not permitted"
            safe_kwargs.pop("response_schema_fields", None)
            # 其他与结构化输出相关的开放式键也不要直传
            safe_kwargs.pop("response_schema", None)
            safe_kwargs.pop("response_mime_type", None)

            data = {
                "model": model,
                "messages": user_messages,
                "system": system_message,
                **safe_kwargs
            }

            # 生成API请求ID用于追踪
            request_id = self.logger.generate_api_request_id()

            # 记录API请求到专用日志
            self.logger.api_request_log(
                request_id=request_id,
                provider="claude",
                url=f"{self.base_url}/messages",
                payload=data,
                headers=headers
            )

            # 记录调试信息
            self.logger.debug_log(f"发送Claude API请求 {request_id}", "info", "API")

            # 记录UI信息
            self.logger.ui_log("✅ 正在发送Claude API请求...")

            response = requests.post(
                f"{self.base_url}/messages",
                headers=headers,
                json=data,
                timeout=self.timeout
            )

            response_time = time.time() - start_time

            if response.status_code == 200:
                result = response.json()
                content = result["content"][0]["text"]
                usage = result.get("usage", {})

                # 记录API响应到专用日志
                self.logger.api_response_log(
                    request_id=request_id,
                    provider="claude",
                    status_code=response.status_code,
                    response_content=content,
                    response_time=response_time,
                    usage=usage,
                    response_headers=dict(response.headers),
                    raw=result
                )

                # 记录调试信息
                self.logger.debug_log(f"Claude API请求 {request_id} 成功，响应时间: {response_time:.2f}秒", "info", "API")

                # 记录UI信息
                self.logger.ui_log("✅ 收到Claude API响应")

                return AIResponse(
                    content=content,
                    model=result["model"],
                    provider="anthropic",
                    usage=usage,
                    finish_reason=result.get("stop_reason", "stop"),
                    response_time=response_time
                )
            else:
                error_msg = f"Claude API请求失败: {response.status_code} - {response.text}"

                # 记录API响应到专用日志
                try:
                    raw_err = response.json()
                except Exception:
                    raw_err = response.text
                self.logger.api_response_log(
                    request_id=request_id,
                    provider="claude",
                    status_code=response.status_code,
                    response_content=response.text,
                    response_time=response_time,
                    response_headers=dict(response.headers),
                    raw=raw_err
                )

                # 记录调试信息
                self.logger.debug_log(f"Claude API请求 {request_id} 失败: {response.status_code}", "error", "API")

                # 记录UI信息
                self.logger.ui_log("❌ Claude API请求失败")

                return AIResponse(
                    content="",
                    model=model,
                    provider="anthropic",
                    usage={},
                    finish_reason="error",
                    response_time=response_time,
                    success=False,
                    error_message=error_msg
                )

        except Exception as e:
            response_time = time.time() - start_time
            error_msg = f"Claude API调用异常: {str(e)}"

            # 记录调试信息
            self.logger.debug_log(f"Claude API调用异常: {str(e)}", "error", "API")

            # 记录UI信息
            self.logger.ui_log("❌ Claude API调用异常")

            return AIResponse(
                content="",
                model=model,
                provider="anthropic",
                usage={},
                finish_reason="error",
                response_time=response_time,
                success=False,
                error_message=error_msg
            )

    def get_available_models(self) -> List[str]:
        """获取可用模型列表 - 仅返回指定的两款Claude 4系列模型"""
        known_models = [
            "claude-opus-4-1",
            "claude-sonnet-4-0",
        ]

        self.logger.info(f"✅ 返回{len(known_models)}个Claude模型（固定两款：opus-4-1 与 sonnet-4-0）")
        self.logger.debug(f"📋 Claude模型列表: {known_models}")
        return known_models.copy()


class APIService:
    """统一API服务管理器"""

    def __init__(self):
        self.logger = get_logger()
        # 使用安全的配置获取函数
        self.config = get_plugin_config()

        if not self.config:
            self.logger.warning("无法加载插件配置，使用默认配置")

        self.clients = {}
        # API验证状态缓存 {provider: {"valid": bool, "timestamp": datetime, "error": str}}
        self.validation_cache = {}
        # 验证完成回调函数列表
        self.validation_callbacks = []
        self._load_clients()
        # 插件启动时自动验证所有API
        self._auto_validate_all_apis()

    def _load_clients(self):
        """加载已配置的API客户端"""
        timeout = self.config.get('timeout', 30)

        # 加载OpenAI客户端
        openai_key = secure_storage.get_password("anki_ai_plugin", "openai")
        if openai_key:
            self.clients["openai"] = OpenAIClient(openai_key, timeout)

        # 加载Gemini客户端
        google_key = secure_storage.get_password("anki_ai_plugin", "google")
        if google_key:
            self.clients["google"] = GeminiClient(google_key, timeout)

        # 加载Claude客户端
        anthropic_key = secure_storage.get_password("anki_ai_plugin", "anthropic")
        if anthropic_key:
            self.clients["anthropic"] = ClaudeClient(anthropic_key, timeout)

    def _auto_validate_all_apis(self):
        """插件启动时自动验证所有已配置的API密钥"""
        self.logger.info("🔍 插件启动：开始自动验证所有API密钥")

        for provider in ["openai", "google", "anthropic"]:
            try:
                api_key = secure_storage.get_password("anki_ai_plugin", provider)
                if api_key:
                    self.logger.info(f"🔑 发现{provider} API密钥，开始验证...")
                    # 异步验证，不阻塞插件启动
                    import threading
                    thread = threading.Thread(
                        target=self._validate_and_cache,
                        args=(provider, api_key),
                        name=f"AutoValidate-{provider}"
                    )
                    thread.daemon = True
                    thread.start()
                else:
                    self.logger.info(f"⚠️ {provider} API密钥未配置")
                    self.validation_cache[provider] = {
                        "valid": False,
                        "timestamp": datetime.now(),
                        "error": "API密钥未配置"
                    }
            except Exception as e:
                self.logger.error(f"❌ 检查{provider} API密钥时出错: {e}")
                self.validation_cache[provider] = {
                    "valid": False,
                    "timestamp": datetime.now(),
                    "error": f"检查失败: {str(e)}"
                }

    def _validate_and_cache(self, provider: str, api_key: str):
        """验证API密钥并缓存结果"""
        start_time = datetime.now()
        try:
            is_valid, error_detail = self.validate_api_key(provider, api_key)
            response_time = (datetime.now() - start_time).total_seconds()

            self.validation_cache[provider] = {
                "valid": is_valid,
                "timestamp": datetime.now(),
                "error": error_detail,
                "response_time": response_time
            }

            if is_valid:
                self.logger.info(f"✅ {provider} API密钥验证成功 (耗时: {response_time:.2f}s)")
            else:
                reason = error_detail or "未知原因"
                self.logger.warning(f"❌ {provider} API密钥验证失败 (耗时: {response_time:.2f}s) - {reason}")

        except Exception as e:
            response_time = (datetime.now() - start_time).total_seconds()
            error_msg = f"验证异常: {str(e)}"
            self.validation_cache[provider] = {
                "valid": False,
                "timestamp": datetime.now(),
                "error": error_msg,
                "response_time": response_time
            }
            self.logger.error(f"❌ {provider} API密钥验证异常: {e} (耗时: {response_time:.2f}s)")

        # 验证完成后调用所有回调函数
        self._notify_validation_complete(provider)

    def get_cached_validation_status(self, provider: str) -> Dict[str, Any]:
        """获取缓存的API验证状态"""
        return self.validation_cache.get(provider, {
            "valid": False,
            "timestamp": None,
            "error": "未验证"
        })

    def is_api_valid(self, provider: str) -> bool:
        """检查API是否有效（使用缓存）"""
        cache = self.get_cached_validation_status(provider)
        return cache.get("valid", False)

    def add_validation_callback(self, callback):
        """添加验证完成回调函数"""
        if callback not in self.validation_callbacks:
            self.validation_callbacks.append(callback)

    def remove_validation_callback(self, callback):
        """移除验证完成回调函数"""
        if callback in self.validation_callbacks:
            self.validation_callbacks.remove(callback)

    def _notify_validation_complete(self, provider: str):
        """通知所有回调函数验证完成"""
        # 验证完成后，清除该提供商的模型缓存以获取最新模型列表
        if provider in self.clients:
            client = self.clients[provider]
            if hasattr(client, '_cached_models'):
                client._cached_models = None
                client._models_cache_time = None
                self.logger.debug(f"🔄 已清除{provider}模型缓存，下次获取时将重新请求")

        for callback in self.validation_callbacks:
            try:
                callback(provider)
            except Exception as e:
                self.logger.error(f"验证回调函数执行失败: {e}")

    def validate_api_key(self, provider: str, api_key: str) -> Tuple[bool, Optional[str]]:
        """验证API密钥并返回失败原因"""
        try:
            timeout = self.config.get('timeout', 30)

            if provider == "openai":
                client = OpenAIClient(api_key, timeout)
            elif provider == "google":
                client = GeminiClient(api_key, timeout)
            elif provider == "anthropic":
                client = ClaudeClient(api_key, timeout)
            else:
                return False, "未知的提供商"

            result = client.validate_api_key()
            if isinstance(result, tuple):
                return result
            # 兼容历史实现，若返回布尔值则按旧逻辑处理
            return result, None if result else "验证失败"

        except Exception as e:
            self.logger.error(f"API密钥验证异常 ({provider}): {e}")
            return False, str(e)

    def get_provider_from_model(self, model: str) -> Optional[str]:
        """根据模型名称智能识别提供商"""
        if not model:
            return None

        model_lower = model.lower()

        # 智能识别：根据模型名称前缀判断提供商
        if model_lower.startswith(('gpt-', 'text-', 'davinci', 'curie', 'babbage', 'ada', 'whisper-', 'dall-e-', 'tts-')):
            return "openai"
        elif model_lower.startswith(('gemini-', 'text-bison-', 'chat-bison-', 'codechat-bison-', 'textembedding-', 'embedding-')):
            return "google"
        elif model_lower.startswith(('claude-',)):
            return "anthropic"

        # 兜底策略：如果无法识别，尝试在已有客户端中查找
        for provider, client in self.clients.items():
            try:
                available_models = client.get_available_models()
                if model in available_models:
                    self.logger.info(f"🔍 在{provider}提供商中找到模型: {model}")
                    return provider
            except Exception as e:
                self.logger.debug(f"检查{provider}提供商时出错: {e}")
                continue

        # 如果仍然无法识别，默认返回openai（因为大多数模型都是GPT系列）
        self.logger.warning(f"⚠️ 无法识别模型 {model} 的提供商，默认使用OpenAI")
        return "openai"

    def get_available_models(self) -> List[str]:
        """获取所有可用模型列表"""
        available_models = []

        for provider, client in self.clients.items():
            # 获取该提供商的模型列表
            provider_models = client.get_available_models()
            available_models.extend(provider_models)

        self.logger.info(f"📊 总计可用模型数量: {len(available_models)}")
        return available_models if available_models else ["gpt-4"]  # 默认模型

    def validate_model_api_status(self, model: str) -> Dict[str, Any]:
        """验证指定模型的API状态，用于处理前检查"""
        provider = self.get_provider_from_model(model)
        if not provider:
            return {
                "valid": False,
                "error": f"未知模型: {model}",
                "provider": None
            }

        # 检查缓存的验证状态
        cache = self.get_cached_validation_status(provider)

        if not cache.get("valid", False):
            provider_names = {
                "openai": "OpenAI",
                "google": "Google Gemini",
                "anthropic": "Anthropic Claude"
            }
            provider_name = provider_names.get(provider, provider)
            error_msg = cache.get("error", "API密钥验证失败")

            return {
                "valid": False,
                "error": f"{provider_name} API密钥无效: {error_msg}",
                "provider": provider,
                "suggestion": f"请在API配置中设置有效的{provider_name} API密钥"
            }

        return {
            "valid": True,
            "provider": provider,
            "cache_time": cache.get("timestamp")
        }

    def refresh_clients(self):
        """刷新客户端（在API密钥更新后调用）"""
        self.clients.clear()
        self._load_clients()
        # 重新验证所有API密钥以更新缓存状态
        self._auto_validate_all_apis()

    def process_note(self, note_data: Dict[str, Any], model: str, system_prompt: str, target_fields: List[str] = None, cancellation_flag=None) -> AIResponse:
        """处理单个笔记"""
        import json
        import traceback
        from datetime import datetime

        # 取消检查辅助函数
        def _is_cancelled(flag) -> bool:
            if flag is None:
                return False
            if hasattr(flag, 'is_set'):
                try:
                    return flag.is_set()
                except Exception:
                    return False
            return False

        # 获取笔记ID用于日志追踪
        note_id = note_data.get('note_id', 'unknown')
        start_time = datetime.now()

        # 在开始处理前检查取消状态
        if _is_cancelled(cancellation_flag):
            self.logger.info(f"🛑 API处理开始前检测到取消: 笔记 {note_id}")
            return AIResponse(
                content="",
                model=model,
                provider="cancelled",
                usage={},
                finish_reason="cancelled",
                response_time=0,
                success=False,
                error_message="处理已取消"
            )

        # 记录处理开始
        self.logger.info(f"🎯 开始处理笔记 ID: {note_id} - 模型: {model}")

        try:
            provider = self.get_provider_from_model(model)
            if not provider or provider not in self.clients:
                error_msg = f"未找到模型 {model} 对应的API客户端"
                processing_time = (datetime.now() - start_time).total_seconds()

                # 记录单笔记处理总结
                self.logger.error(f"笔记ID: {note_id} | 状态: 失败 | 尝试次数: 0 | 处理时间: {processing_time:.2f}秒 | 错误: {error_msg}")

                return AIResponse(
                    content="",
                    model=model,
                    provider=provider or "unknown",
                    usage={},
                    finish_reason="error",
                    response_time=processing_time,
                    success=False,
                    error_message=error_msg
                )

            client = self.clients[provider]

            # 记录详细的处理信息
            self.logger.info(f"📋 笔记处理详情 - ID: {note_id}, 模型: {model} ({provider})")
            self.logger.info(f"📝 System Prompt: {system_prompt}")

            # 构建消息
            user_content = self._format_note_content(note_data)
            messages = [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_content}
            ]

            # 记录HTTP请求详情
            request_data = {
                "model": model,
                "messages": messages,
                "max_tokens": 4000,
                "temperature": 0.7
            }
            self.logger.info(f"📡 HTTP请求详情 - 笔记ID: {note_id}")
            self.logger.info(f"📋 完整JSON请求体: {json.dumps(request_data, ensure_ascii=False, indent=2)}")

            # 设置参数
            kwargs = {
                "max_tokens": 4000,
                "temperature": 0.7
            }
            # 如果有目标模板字段，透传给OpenAI Responses以启用结构化输出
            if target_fields:
                try:
                    kwargs["response_schema_fields"] = list(target_fields)
                except Exception:
                    pass

            # 发送请求前再次检查取消状态
            if _is_cancelled(cancellation_flag):
                self.logger.info(f"🛑 API请求发送前检测到取消: 笔记 {note_id}")
                return AIResponse(
                    content="",
                    model=model,
                    provider=provider,
                    usage={},
                    finish_reason="cancelled",
                    response_time=(datetime.now() - start_time).total_seconds(),
                    success=False,
                    error_message="处理已取消"
                )

            # 发送请求
            self.logger.info(f"🚀 发送API请求 - 笔记ID: {note_id}, 模型: {model}")
            response = client.chat_completion(messages, model, **kwargs)
            processing_time = (datetime.now() - start_time).total_seconds()

            # API返回后立即检查取消状态
            if _is_cancelled(cancellation_flag):
                self.logger.info(f"🛑 API响应返回后检测到取消，丢弃响应: 笔记 {note_id}")
                return AIResponse(
                    content="",
                    model=model,
                    provider=provider,
                    usage={},
                    finish_reason="cancelled",
                    response_time=processing_time,
                    success=False,
                    error_message="处理已取消，响应已丢弃"
                )

            # 记录HTTP响应详情
            if response.success:
                self.logger.info(f"📥 HTTP响应详情 - 笔记ID: {note_id}")
                self.logger.info(f"✅ 响应状态: 成功")
                self.logger.info(f"📤 完整响应内容: {response.content}")
                self.logger.info(f"⏱️ 响应时间: {response.response_time:.2f}秒")
                if response.usage:
                    self.logger.info(f"📊 Token使用情况: {json.dumps(response.usage, ensure_ascii=False)}")

                # 如果提供了目标字段，验证响应字段内容（新策略：允许部分字段为空）
                if target_fields:
                    validation_result = self._validate_response_fields(response.content, target_fields, note_id)

                    # 在debug日志中记录各字段情况
                    try:
                        self.logger.debug_log(
                            "字段验证结果",
                            level="info",
                            category="VALIDATION",
                            extra_info={
                                "empty_fields": ",".join(validation_result.get("empty_fields", [])),
                                "non_empty_fields": ",".join(validation_result.get("non_empty_fields", [])),
                                "all_empty": validation_result.get("all_empty", False)
                            }
                        )
                    except Exception:
                        pass

                    if validation_result.get('all_empty', False) or not validation_result.get('valid', False):
                        # 所有字段都为空：视为失败以触发重试
                        self.logger.error(f"❌ 笔记ID: {note_id} 所有字段都为空，处理失败")
                        return AIResponse(
                            content=response.content,
                            model=response.model,
                            provider=response.provider,
                            usage=response.usage,
                            finish_reason="field_validation_failed_all_empty",
                            response_time=processing_time,
                            success=False,
                            error_message="所有字段都为空，处理失败"
                        )
                    elif validation_result.get('empty_fields'):
                        # 部分字段为空但仍有内容：记录warning但继续成功流程
                        self.logger.warning(
                            f"⚠️ 笔记ID: {note_id} 部分字段为空但处理成功 | 空字段: {validation_result.get('empty_fields')} | 非空字段: {validation_result.get('non_empty_fields')}"
                        )

                # 记录单笔记处理总结
                self.logger.info(f"笔记ID: {note_id} | 状态: 成功 | 尝试次数: 1 | 处理时间: {processing_time:.2f}秒")
            else:
                self.logger.error(f"📥 HTTP响应详情 - 笔记ID: {note_id}")
                self.logger.error(f"❌ 响应状态: 失败")
                self.logger.error(f"🚫 错误信息: {response.error_message}")
                self.logger.error(f"⏱️ 响应时间: {response.response_time:.2f}秒")

                # 记录单笔记处理总结
                self.logger.error(f"笔记ID: {note_id} | 状态: 失败 | 尝试次数: 1 | 处理时间: {processing_time:.2f}秒 | 错误: {response.error_message}")

            return response

        except Exception as e:
            processing_time = (datetime.now() - start_time).total_seconds()
            error_msg = f"处理笔记时发生异常: {str(e)}"

            # 记录详细的异常信息
            self.logger.error(f"💥 异常详情 - 笔记ID: {note_id}")
            self.logger.error(f"🚫 异常信息: {error_msg}")
            self.logger.error(f"📋 异常堆栈: {traceback.format_exc()}")

            # 记录单笔记处理总结
            self.logger.error(f"笔记ID: {note_id} | 状态: 异常 | 尝试次数: 1 | 处理时间: {processing_time:.2f}秒 | 错误: {str(e)}")

            return AIResponse(
                content="",
                model=model,
                provider="unknown",
                usage={},
                finish_reason="error",
                response_time=processing_time,
                success=False,
                error_message=error_msg
            )

    def process_notes_batch(self, notes_data: List[Dict[str, Any]], model: str,
                           system_prompt: str, progress_callback: Optional[Callable] = None, target_fields: List[str] = None, dialog_instance=None, cancellation_flag=None) -> List[AIResponse]:
        """批量处理笔记"""
        import time
        from datetime import datetime

        # 取消检查辅助函数
        def _is_cancelled(flag) -> bool:
            if flag is None:
                return False
            if hasattr(flag, 'is_set'):
                try:
                    return flag.is_set()
                except Exception:
                    return False
            return False

        results = []
        total_notes = len(notes_data)
        max_retries = self.config.get('max_retries', 3)

        self.logger.info(f"🚀 开始批量处理 {total_notes} 个笔记，使用模型: {model}, 最大重试次数: {max_retries}")

        for i, note_data in enumerate(notes_data):
            # 检查是否被中断（支持两种取消机制）
            if _is_cancelled(cancellation_flag) or (dialog_instance and hasattr(dialog_instance, 'processing_cancelled') and dialog_instance.processing_cancelled):
                self.logger.info(f"🛑 处理在第 {i+1}/{total_notes} 个笔记时被中断")
                break

            note_id = note_data.get('note_id', f'note_{i+1}')
            retry_count = 0
            response = None
            first_failure_reason = None
            batch_start_time = datetime.now()

            self.logger.info(f"📋 开始处理第 {i+1}/{total_notes} 个笔记 (ID: {note_id})")

            # 重试机制
            while retry_count <= max_retries:
                # 在重试循环中也检查中断（支持两种取消机制）
                if _is_cancelled(cancellation_flag) or (dialog_instance and hasattr(dialog_instance, 'processing_cancelled') and dialog_instance.processing_cancelled):
                    self.logger.info(f"🛑 处理在重试过程中被中断 - 笔记ID: {note_id}")
                    break

                try:
                    if retry_count > 0:
                        self.logger.info(f"🔄 第 {retry_count} 次重试 - 笔记ID: {note_id}")

                    response = self.process_note(note_data, model, system_prompt, target_fields, cancellation_flag)

                    if response.success:
                        if retry_count > 0:
                            self.logger.info(f"✅ 重试成功 - 笔记ID: {note_id}, 总尝试次数: {retry_count + 1}")
                        break  # 成功，跳出重试循环
                    else:
                        # 记录第一次失败的原因
                        if first_failure_reason is None:
                            first_failure_reason = response.error_message

                        retry_count += 1
                        if retry_count <= max_retries:
                            self.logger.warning(f"🔄 笔记ID: {note_id} 第 {retry_count} 次失败，准备重试 (原因: {response.error_message})")
                            # 在等待期间也检查中断
                            for _ in range(10):  # 分成10个0.1秒的检查
                                if dialog_instance and hasattr(dialog_instance, 'processing_cancelled') and dialog_instance.processing_cancelled:
                                    self.logger.info(f"🛑 处理在重试等待期间被中断 - 笔记ID: {note_id}")
                                    break
                                time.sleep(0.1)
                            else:
                                continue  # 如果没有被中断，继续重试
                            break  # 如果被中断，跳出重试循环
                        else:
                            self.logger.error(f"❌ 笔记ID: {note_id} 重试 {max_retries} 次后仍然失败")

                except Exception as e:
                    # 记录第一次失败的原因
                    if first_failure_reason is None:
                        first_failure_reason = str(e)

                    retry_count += 1
                    if retry_count <= max_retries:
                        self.logger.warning(f"💥 笔记ID: {note_id} 第 {retry_count} 次异常，准备重试: {e}")
                        # 在等待期间也检查中断
                        for _ in range(10):  # 分成10个0.1秒的检查
                            if dialog_instance and hasattr(dialog_instance, 'processing_cancelled') and dialog_instance.processing_cancelled:
                                self.logger.info(f"🛑 处理在异常重试等待期间被中断 - 笔记ID: {note_id}")
                                break
                            time.sleep(0.1)
                        else:
                            continue  # 如果没有被中断，继续重试
                        break  # 如果被中断，跳出重试循环
                    else:
                        self.logger.error(f"💥 笔记ID: {note_id} 重试 {max_retries} 次后仍然异常")
                        response = AIResponse(
                            content="",
                            model=model,
                            provider="unknown",
                            usage={},
                            finish_reason="error",
                            response_time=0,
                            success=False,
                            error_message=f"重试 {max_retries} 次后仍然失败: {str(e)}"
                        )

            # 检查是否在处理完成后被中断
            if dialog_instance and hasattr(dialog_instance, 'processing_cancelled') and dialog_instance.processing_cancelled:
                self.logger.info(f"🛑 处理在笔记 {note_id} 完成后被中断")
                # 如果被中断，创建一个失败的响应
                if not response:
                    response = AIResponse(
                        content="",
                        model=model,
                        provider="unknown",
                        usage={},
                        finish_reason="cancelled",
                        response_time=0,
                        success=False,
                        error_message="处理被用户取消"
                    )
                results.append(response)
                break

            # 计算总处理时间
            total_processing_time = (datetime.now() - batch_start_time).total_seconds()

            # 记录最终结果总结
            if response and response.success:
                self.logger.info(f"笔记ID: {note_id} | 状态: 成功 | 尝试次数: {retry_count + 1} | 处理时间: {total_processing_time:.2f}秒")
            else:
                final_error = response.error_message if response else "未知错误"
                self.logger.error(f"笔记ID: {note_id} | 状态: 失败 | 尝试次数: {retry_count + 1} | 处理时间: {total_processing_time:.2f}秒 | 最后错误: {final_error}")
                if first_failure_reason and first_failure_reason != final_error:
                    self.logger.error(f"笔记ID: {note_id} | 第一次失败原因: {first_failure_reason}")

            results.append(response)

            # 调用进度回调
            if progress_callback:
                progress_callback(i + 1, total_notes, response)

        # 检查是否被中断
        if dialog_instance and hasattr(dialog_instance, 'processing_cancelled') and dialog_instance.processing_cancelled:
            self.logger.info(f"🛑 批量处理被用户中断，已处理 {len(results)}/{total_notes} 个笔记")
            return results

        success_count = sum(1 for r in results if r and r.success)
        failure_count = total_notes - success_count

        self.logger.info(f"🎉 批量处理完成: {success_count}/{total_notes} 个笔记成功, {failure_count} 个失败")

        return results

    def _validate_response_fields(self, response_content: str, target_fields: List[str], note_id: str) -> Dict[str, Any]:
        """验证AI响应字段内容
        新策略：允许部分字段为空，只有当所有字段都为空（或缺失）时判定失败。
        返回：
        - valid: 是否通过（至少一个字段非空为True）
        - empty_fields: 为空或缺失的字段列表
        - non_empty_fields: 有内容的字段列表
        - all_empty: 是否所有字段都为空/缺失
        - parsed_data/json_error/validation_error: 调试信息
        """
        import json

        try:
            # 尝试提取JSON（可能包含在代码块中）
            ai_response = response_content.strip()

            if "```json" in ai_response:
                json_start = ai_response.find("```json") + 7
                json_end = ai_response.find("```", json_start)
                if json_end != -1:
                    ai_response = ai_response[json_start:json_end].strip()
            elif "```" in ai_response:
                json_start = ai_response.find("```") + 3
                json_end = ai_response.find("```", json_start)
                if json_end != -1:
                    ai_response = ai_response[json_start:json_end].strip()

            # 解析JSON
            if isinstance(response_content, dict):
                parsed_data = response_content
            else:
                parsed_data = json.loads(ai_response)

            # 统计字段内容情况
            empty_fields: List[str] = []
            non_empty_fields: List[str] = []
            for field in target_fields:
                val = parsed_data.get(field, "")
                if isinstance(val, str):
                    has_content = bool(val.strip())
                else:
                    # 兼容非字符串类型，按非空判断
                    has_content = val is not None and str(val).strip() != ""
                if has_content:
                    non_empty_fields.append(field)
                else:
                    empty_fields.append(field)

            all_empty = len(non_empty_fields) == 0
            valid = not all_empty  # 至少一个字段有内容即通过

            return {
                'valid': valid,
                'empty_fields': empty_fields,
                'non_empty_fields': non_empty_fields,
                'all_empty': all_empty,
                'parsed_data': parsed_data
            }

        except json.JSONDecodeError as e:
            self.logger.warning(f"🔄 笔记ID: {note_id} JSON解析失败: {str(e)}")
            return {
                'valid': False,
                'empty_fields': target_fields,  # 解析失败，等同全部为空
                'non_empty_fields': [],
                'all_empty': True,
                'parsed_data': None,
                'json_error': str(e)
            }
        except Exception as e:
            self.logger.error(f"🔄 笔记ID: {note_id} 字段验证异常: {str(e)}")
            return {
                'valid': False,
                'empty_fields': target_fields,
                'non_empty_fields': [],
                'all_empty': True,
                'parsed_data': None,
                'validation_error': str(e)
            }

    def _format_note_content(self, note_data: Dict[str, Any]) -> str:
        """格式化笔记内容为API请求"""
        # 提取笔记的完整信息
        note_id = note_data.get('note_id', '')
        note_type = note_data.get('note_type', '')
        fields = note_data.get('fields', {})
        tags = note_data.get('tags', [])
        deck = note_data.get('deck', '')

        # 构建字段内容
        fields_content = []
        for field_name, field_value in fields.items():
            if field_value.strip():  # 只包含非空字段
                fields_content.append(f"{field_name}: {field_value}")

        fields_text = '\n'.join(fields_content) if fields_content else "无内容"
        tags_text = ', '.join(tags) if tags else "无标签"

        content = f"""请分析以下Anki笔记内容：

笔记ID: {note_id}
笔记类型: {note_type}
所属卡组: {deck}
标签: {tags_text}

字段内容:
{fields_text}

请根据System Prompt的要求进行分析和优化。"""

        return content


# 全局API服务实例
_api_service = None

def get_api_service() -> APIService:
    """获取API服务实例"""
    global _api_service
    if _api_service is None:
        _api_service = APIService()
    return _api_service
