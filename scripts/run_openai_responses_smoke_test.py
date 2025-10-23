#!/usr/bin/env python3
"""
Smoke test for OpenAI GPT‑5 family via our OpenAIClient (Responses API path).

Usage:
  export OPENAI_API_KEY=sk-...
  python3 scripts/run_openai_responses_smoke_test.py --models gpt-5 gpt-5-mini

Notes:
- This test stubs a minimal `aqt` module so it can run outside Anki.
- It builds messages similar to the plugin's enhanced System Prompt to demand JSON.
- It prints whether the returned content is valid JSON and shows a short preview.
"""
import os
import sys
import json
import argparse
import types


def _install_aqt_stub():
    # Provide a minimal stub so utils.logger can import `from aqt import mw` safely
    if 'aqt' not in sys.modules:
        aqt = types.ModuleType('aqt')
        aqt.mw = types.SimpleNamespace()  # not used in this test, just a placeholder
        # Also provide aqt.qt placeholder to satisfy optional imports if ever executed
        aqt.qt = types.ModuleType('aqt.qt')
        sys.modules['aqt'] = aqt
        sys.modules['aqt.qt'] = aqt.qt


def build_enhanced_system_prompt(original_prompt: str, note_type: str, fields: list[str]) -> str:
    example = {f: f"<{f}的内容>" for f in fields}
    return (
        f"{original_prompt}\n\n"
        "**重要输出格式要求：**\n\n"
        "你必须将处理结果输出为JSON格式，包含目标笔记模板的所有字段。\n\n"
        f"目标笔记模板：{note_type}\n"
        f"必需字段：{fields}\n\n"
        "输出JSON格式示例：\n"
        f"{json.dumps(example, ensure_ascii=False, indent=2)}\n\n"
        "**输出要求：**\n"
        f"1. 必须输出有效的JSON格式\n"
        f"2. 必须包含所有字段：{', '.join(fields)}\n"
        "3. 每个字段都应该有相应的内容，如果某个字段不适用，请填入空字符串""\n"
        "4. JSON格式必须正确，可以被Python的json.loads()解析\n"
        "5. 不要在JSON前后添加任何其他文字说明\n\n"
        "请严格按照以上格式输出。"
    )


def build_sample_messages(system_prompt: str, user_fields_text: str) -> list[dict]:
    return [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": user_fields_text},
    ]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--models', nargs='+', default=['gpt-5', 'gpt-5-mini'])
    parser.add_argument('--max_tokens', type=int, default=600)
    parser.add_argument('--note_type', default='填空题')
    parser.add_argument('--fields', default='文字,背面额外')
    parser.add_argument('--system_prompt', default='你是一个专业的英语学习助手。根据笔记内容生成结构化信息。')
    args = parser.parse_args()

    api_key = os.getenv('OPENAI_API_KEY', '').strip()
    if not api_key:
        print('ERROR: 请先设置环境变量 OPENAI_API_KEY')
        sys.exit(2)

    _install_aqt_stub()

    # Import after stubbing aqt
    from core.api_service import OpenAIClient

    fields = [f.strip() for f in args.fields.split(',') if f.strip()]
    enhanced_sp = build_enhanced_system_prompt(args.system_prompt, args.note_type, fields)

    # Simulate one simple card’s user content (similar to _format_note_content)
    user_content = (
        "请分析以下Anki笔记内容：\n\n"
        "笔记ID: test_0001\n"
        f"笔记类型: {args.note_type}\n"
        "所属卡组: 测试卡组\n"
        "标签: 无标签\n\n"
        "字段内容:\n"
        "文字: A monkey's favorite fruit is the {{c1::banana}}.\n"
        "背面额外: 这是一个用于测试的说明文本。\n\n"
        "请根据System Prompt的要求进行分析和优化。"
    )

    messages = build_sample_messages(enhanced_sp, user_content)

    for model in args.models:
        print(f"\n=== 测试模型: {model} ===")
        client = OpenAIClient(api_key, timeout=45)
        resp = client.chat_completion(messages, model, max_tokens=args.max_tokens)
        print(f"success={resp.success}, time={resp.response_time:.2f}s, finish={resp.finish_reason}")
        if not resp.success:
            print(f"ERROR: {resp.error_message}")
            continue
        content = resp.content or ''
        preview = content[:200].replace('\n', ' ')
        print(f"content preview: {preview}...")
        # Try to parse JSON strictly
        try:
            # Handle possible fenced code blocks
            text = content.strip()
            if '```json' in text:
                s = text.find('```json') + 7
                e = text.find('```', s)
                if e != -1:
                    text = text[s:e].strip()
            elif '```' in text:
                s = text.find('```') + 3
                e = text.find('```', s)
                if e != -1:
                    text = text[s:e].strip()
            data = json.loads(text)
            missing = [f for f in fields if f not in data or not str(data[f]).strip()]
            if missing:
                print(f"JSON parsed, but missing fields: {missing}")
            else:
                print("JSON parsed OK and all required fields present ✅")
        except Exception as e:
            print(f"JSON parse failed: {e}")


if __name__ == '__main__':
    main()

