import os
import sys
import json
import time
from typing import List, Dict, Any

# 确保可以作为包导入项目根目录（尽管本测试使用REST，保留以便扩展）
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

# 直接使用Gemini API REST接口，避免包导入依赖
import requests


def _get_api_key() -> str:
    """
    从环境变量读取Google Gemini API Key，避免硬编码。
    支持的环境变量：GOOGLE_API_KEY / GEMINI_API_KEY / AISTUDIO_API_KEY / GOOGLE_GENAI_API_KEY
    """
    env_vars = [
        "GOOGLE_API_KEY",
        "GEMINI_API_KEY",
        "AISTUDIO_API_KEY",
        "GOOGLE_GENAI_API_KEY",
    ]
    for k in env_vars:
        v = os.environ.get(k)
        if v:
            return v.strip()
    raise RuntimeError(
        "未找到Google API Key，请设置环境变量 GOOGLE_API_KEY / GEMINI_API_KEY / "
        "AISTUDIO_API_KEY / GOOGLE_GENAI_API_KEY 再运行本测试。"
    )


session = requests.Session()


def _strip_code_fences(s: str) -> str:
    s = s.strip()
    if "```json" in s:
        start = s.find("```json") + 7
        end = s.find("```", start)
        if end != -1:
            return s[start:end].strip()
    if "```" in s:
        start = s.find("```") + 3
        end = s.find("```", start)
        if end != -1:
            return s[start:end].strip()
    return s


def _require_fields(d: Dict[str, Any], fields: List[str]):
    missing = [f for f in fields if f not in d or str(d[f]).strip() == ""]
    if missing:
        raise AssertionError(f"JSON缺少必需字段: {missing}; JSON={d}")


def _gemini_generate(api_key: str, model: str, messages: List[Dict[str, str]], temperature: float = 0.2, max_output_tokens: int = 128) -> Dict[str, Any]:
    """
    使用Gemini API v1beta REST调用生成文本。
    messages: [{role: system|user|assistant, content: str}, ...]
    返回：{"ok": bool, "text": str, "status": int, "raw": dict|str}
    """
    contents = []
    for msg in messages:
        role = msg.get("role")
        text = msg.get("content", "")
        if role == "assistant":
            contents.append({"role": "model", "parts": [{"text": text}]})
        else:  # system & user 统一视为 user
            contents.append({"role": "user", "parts": [{"text": text}]})

    # 针对不同模型设定思考预算与输出上限：Flash禁思考；Pro需思考但尽量小
    is_pro = "pro" in model
    thinking_budget = 0 if not is_pro else 128
    effective_max_tokens = max_output_tokens if not is_pro else max(max_output_tokens, 768)

    payload = {
        "contents": contents,
        "generationConfig": {
            "temperature": temperature,
            "maxOutputTokens": effective_max_tokens,
            # 禁用/最小化思考以避免消耗输出预算（Pro模型需>0）
            "thinkingConfig": {"thinkingBudget": thinking_budget},
            # 强制JSON输出
            "response_mime_type": "application/json",
            "response_schema": {
                "type": "object",
                "properties": {
                    "word": {"type": "STRING"},
                    "meaning": {"type": "STRING"},
                    "example": {"type": "STRING"}
                },
                "required": ["word", "meaning", "example"]
            }
        }
    }

    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={api_key}"
    r = session.post(url, json=payload, timeout=60)
    if r.status_code != 200:
        return {"ok": False, "text": "", "status": r.status_code, "raw": r.text}

    result = r.json()
    try:
        text = result["candidates"][0]["content"]["parts"][0]["text"]
    except Exception:
        return {"ok": False, "text": "", "status": 200, "raw": result}

    return {"ok": True, "text": text, "status": 200, "raw": result}


def test_basic_and_json_output(api_key: str, model: str) -> float:
    # 要求严格JSON输出（不使用代码块）
    system_prompt = (
        "你是一个英语学习卡片生成助手。请严格输出JSON且不使用代码块，不添加解释。"
        "必须包含字段: word, meaning, example。"
        "example需为英文例句。"
    )
    messages = [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": "单词: apple。请生成学习卡片JSON。"},
    ]

    t0 = time.time()
    resp = _gemini_generate(api_key, model, messages, temperature=0.2, max_output_tokens=128)
    dt = time.time() - t0

    if not resp["ok"]:
        raise AssertionError(f"模型{model} 基本功能失败: HTTP {resp['status']}: {resp['raw']}")

    text = resp["text"]
    if not text or not isinstance(text, str):
        raise AssertionError(f"模型{model} 返回内容为空或类型异常: {type(text)}")

    # JSON解析（容错：尝试剥离代码块；失败则截取最外层花括号）
    raw = _strip_code_fences(text)
    try:
        data = json.loads(raw)
    except Exception:
        # 尝试提取第一个'{'到最后一个'}'之间的子串
        start = raw.find('{')
        end = raw.rfind('}')
        if start != -1 and end != -1 and end > start:
            candidate = raw[start:end+1]
            data = json.loads(candidate)
        else:
            raise
    _require_fields(data, ["word", "meaning", "example"])

    print(f"[OK] {model} 基础&JSON测试通过，耗时 {dt:.2f}s")
    return dt


def test_error_handling_invalid_model(api_key: str):
    # 使用无效模型名验证错误处理
    url = f"https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-nonexistent:generateContent?key={api_key}"
    payload = {"contents": [{"role": "user", "parts": [{"text": "ping"}]}]}
    r = session.post(url, json=payload, timeout=30)
    if r.status_code == 200:
        raise AssertionError("错误处理失败：无效模型名应当返回失败状态")
    print("[OK] 错误处理测试通过（无效模型名）")


def main():
    try:
        api_key = _get_api_key()
    except Exception as e:
        print(str(e))
        sys.exit(1)

    # 新增2.5系列 + 对比1.5闪电款
    models = [
        "gemini-2.5-flash-lite",
        "gemini-2.5-flash",
        "gemini-2.5-pro",
        "gemini-1.5-flash",
    ]

    times: Dict[str, float] = {}

    # 1) 基本功能 + JSON格式输出
    for m in models:
        try:
            times[m] = test_basic_and_json_output(api_key, m)
        except Exception as e:
            print(f"[FAIL] {m} 基础/JSON测试失败: {e}")
            sys.exit(2)
        time.sleep(0.8)  # 轻微节流

    # 2) 错误处理测试
    try:
        test_error_handling_invalid_model(api_key)
    except Exception as e:
        print(f"[FAIL] 错误处理测试失败: {e}")
        sys.exit(3)

    # 3) 性能简单对比（不做严格断言，只打印结果供人工参考）
    print("\n=== 简单性能对比（越小越快，仅供参考） ===")
    for k, v in times.items():
        print(f"{k:24s}: {v:.2f}s")

    print("\n全部测试通过。")


if __name__ == "__main__":
    main()

