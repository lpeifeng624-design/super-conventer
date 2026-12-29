# 专业结构化数据引擎技术文档（`pro_data_engine`）

## 1. 支持格式与引擎栈

| 格式类别 | 支持格式 | 核心依赖 | 状态 |
| --- | --- | --- | --- |
| 列式大数据 | Parquet / Feather / ORC | `pyarrow` + `pandas` | 已实现 / 已测试 |
| 序列化数据 | Avro | `fastavro` + `pandas` | 已实现 / 已测试 |
| 嵌入式关系数据库 | SQLite（`.sqlite` / `.db`） | Python 内置 `sqlite3` + `pandas` | 已实现 / 已测试 |
| 配置文件 | TOML / INI ↔ JSON / YAML | Python 内置 `tomllib` + `tomli-w` + `configparser` + `PyYAML` | 已实现 / 已测试 |
| 通用表格与文本互操作 | CSV / TSV / JSON / YAML | `pandas` + `PyYAML` | 已实现 / 已测试 |

## 2. 安全与数据保真特性
- **嵌套 JSON 策略**：提供 `flatten`（展开为点分列名）、`json_string`（嵌套对象序列化为 JSON 字符串）与 `keep` 三种模式。
- **中文字段与 Avro Schema 自动去重**：自动推断兼容空值的 Avro Schema，并对中文字段或重名字段生成合法且唯一的 Avro 标识符，确保中文数据表零报错落盘。
- **SQLite 安全访问**：所有表名均经过白名单正则校验与参数化防注入处理，支持多表列表查询、安全前 N 行预览及 `replace` / `append` / `fail` 事务性写入策略。
