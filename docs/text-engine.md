# 文本与结构化数据转换引擎（`text_data_engine`）

## 1. 技术实现
- **核心库**：Python 标准库 `json` / `csv`、`defusedxml.ElementTree`（XXE 安全 XML 解析）、`PyYAML`（`yaml.safe_load` / `safe_dump`）、`markdown`、`html2text`、`BeautifulSoup4`、`chardet`。

## 2. 支持的转换路径
| 源格式 | 目标格式 | 核心特性 | 实测状态 |
|---|---|---|---|
| MD ↔ HTML | HTML / MD | 支持表格、围栏代码块；HTML 输入先经脚本与事件净化 | 已实测 |
| TXT ↔ HTML / MD | HTML / MD / TXT | 支持纯文本编码互转（UTF-8 / UTF-8-BOM / GBK / GB18030 / UTF-16） | 已实测 |
| JSON → JSON | JSON | 格式化美化（自定义缩进、键排序）与单行压缩；语法错误精确报告行号与列号 | 已实测 |
| JSON ↔ XML | XML / JSON | 保留属性与层级；XML 解析默认阻断 XXE 与实体扩展攻击 | 已实测 |
| JSON ↔ YAML / YML | YAML / JSON | 保留中文 Unicode 与键顺序（`safe_load` / `safe_dump`） | 已实测 |
| XML → CSV / YAML | CSV / YAML | 自动展平重复记录子节点为表格列 | 已实测 |
| CSV / TSV → XML | XML | 逐行生成 `<records><record>...</record></records>` | 已实测 |
| JSON / CSV / TSV → SQL | SQL | 强制显式声明目标方言（`sqlite` / `mysql` / `postgresql`），自动推断列类型并生成 `CREATE TABLE` + `INSERT INTO` 语句与方言兼容性提示 | 已实测 |

## 3. 安全防护
- **HTML 净化**：移除 `<script>`、`<style>`、`<iframe>`、`<object>`、`<embed>`、`on*` 内联事件与 `javascript:` 协议链接。
- **XML 防 XXE**：全程禁止 `xml.etree.ElementTree` 直接解析外部输入，强制经 `defusedxml` 拦截 DTD 与实体扩展。
- **YAML 安全加载**：仅使用 `yaml.safe_load`，杜绝任意 Python 对象反序列化。
