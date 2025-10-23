# API日志分离更新说明

## 更新概述

本次更新将原有的三级分层日志系统升级为四级分层，主要是将API通信日志进一步细分为两个独立的文件，以提供更精确的API调试和分析能力。

## 主要变更

### 1. 日志文件结构变更

**更新前（三级分层）：**
```
logs/
├── ui.log                    # UI级别日志
├── debug.log                 # 调试级别日志
└── api_communication.log     # API通信日志（请求+响应）
```

**更新后（四级分层）：**
```
logs/
├── ui.log                    # UI级别日志
├── debug.log                 # 调试级别日志
├── api_requests.log          # API请求日志（仅请求）
└── api_responses.log         # API响应日志（仅响应）
```

### 2. 新增的日志级别

#### 第三级：API请求日志 (api_requests.log)
- **专门用途**：仅记录发送给API的请求报文
- **格式**：`[时间戳] REQUEST [处理ID] -> [API提供商] | [完整请求JSON]`
- **包含内容**：
  - 请求URL
  - 完整的请求载荷（payload）
  - 请求头信息（自动过滤敏感信息）
- **安全特性**：自动将API密钥等敏感信息脱敏显示

#### 第四级：API响应日志 (api_responses.log)
- **专门用途**：仅记录从API接收的响应报文
- **格式**：`[时间戳] RESPONSE [处理ID] <- [API提供商] | [完整响应JSON]`
- **包含内容**：
  - HTTP状态码
  - 响应内容
  - 响应时间
  - Token使用情况
  - 响应头信息（过滤敏感信息）

### 3. 技术实现改进

#### 日志记录器架构更新
```python
# 更新前
self.api_logger = None     # 统一的API通信日志

# 更新后
self.api_request_logger = None  # API请求日志
self.api_response_logger = None # API响应日志
```

#### 方法签名增强
```python
# API请求日志方法增强
def api_request_log(self, request_id: str, provider: str, url: str, payload: Dict[str, Any], 
                   headers: Optional[Dict[str, str]] = None):
    # 新增headers参数，支持记录请求头信息

# API响应日志方法增强
def api_response_log(self, request_id: str, provider: str, status_code: int, 
                    response_content: str, response_time: float, usage: Optional[Dict] = None,
                    response_headers: Optional[Dict[str, str]] = None):
    # 新增response_headers参数，支持记录响应头信息
```

#### 安全性增强
- **敏感信息过滤**：自动识别并脱敏API密钥、认证令牌等敏感信息
- **请求头安全**：Authorization、X-API-Key等敏感头部信息自动截断显示
- **响应头过滤**：自动过滤Set-Cookie、Authorization等敏感响应头

### 4. 实际效果展示

#### API请求日志示例
```
2025-09-07 11:40:54.f - REQUEST REQ_20250907_114054_0001 -> OPENAI | {
  "url": "https://api.openai.com/v1/chat/completions",
  "payload": {
    "model": "gpt-4",
    "messages": [
      {
        "role": "user",
        "content": "Hello, world!"
      }
    ],
    "temperature": 0.7
  },
  "headers": {
    "Authorization": "Bearer sk-...",  // 自动脱敏
    "Content-Type": "application/json",
    "User-Agent": "AnkiAI/1.0"
  }
}
```

#### API响应日志示例
```
2025-09-07 11:40:54.f - RESPONSE REQ_20250907_114054_0001 <- OPENAI | {
  "status_code": 200,
  "response_time": "1.234s",
  "content": "{\"choices\": [{\"message\": {\"content\": \"Hello! How can I help you?\"}}]}",
  "usage": {
    "prompt_tokens": 10,
    "completion_tokens": 8,
    "total_tokens": 18
  },
  "headers": {
    "Content-Type": "application/json",
    "X-RateLimit-Remaining": "4999",
    "X-RateLimit-Reset": "1757263132"
  }
}
```

## 使用优势

### 1. 精细化分析
- **请求模式分析**：可以单独分析API请求的模式、频率、参数使用情况
- **响应内容分析**：可以专门分析API响应的内容、性能、错误模式
- **关联分析**：通过请求ID轻松关联请求和响应

### 2. 调试效率提升
- **问题定位**：快速定位是请求问题还是响应问题
- **性能分析**：专门分析响应时间和Token使用情况
- **错误排查**：分离的日志文件让错误排查更加高效

### 3. 文件管理优化
- **减少I/O压力**：分离的文件减少单个文件的读写压力
- **独立清理**：每个文件都有独立的清理机制
- **存储优化**：可以根据需要对不同类型的日志设置不同的保留策略

### 4. 安全性增强
- **敏感信息保护**：自动过滤和脱敏敏感信息
- **审计友好**：清晰的日志分离便于安全审计
- **合规支持**：支持不同级别的数据保护要求

## 向后兼容性

- **API接口兼容**：现有的日志调用代码无需修改
- **配置兼容**：现有的日志配置继续有效
- **工具兼容**：现有的日志分析工具可以继续使用

## 测试验证

### 测试脚本
- `test/test_four_tier_logging.py`：完整的四级日志系统测试
- `demo_three_tier_logging.py`：更新的演示脚本（实际为四级）

### 验证方法
```bash
# 运行完整测试
python3 test/test_four_tier_logging.py

# 运行演示脚本
python3 demo_three_tier_logging.py

# 检查日志文件
ls -la logs/
```

## 迁移说明

### 自动迁移
- 系统会自动创建新的日志文件
- 原有的`api_communication.log`文件会被自动删除
- 无需手动迁移操作

### 注意事项
- 重启Anki后新的日志系统生效
- 建议清理旧的日志文件以释放空间
- 如有自定义的日志分析脚本，需要更新文件路径

## 总结

本次更新将API通信日志系统从单一文件升级为双文件架构，提供了更精确的API调试和分析能力。通过分离请求和响应日志，开发者可以更高效地进行问题排查、性能分析和系统优化。同时，增强的安全性特性确保了敏感信息的保护，使系统更加安全可靠。
