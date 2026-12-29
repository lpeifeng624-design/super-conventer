# Universal Converter 官方网站技术与内容规范

## 1. 目录结构
- `website/index.html`：官网首页（产品定位、核心卖点、真实截图、FAQ、JSON-LD `SoftwareApplication`、Open Graph 与 Canonical）。
- `website/features.html`：8 大真实功能域矩阵与自动化界面截图。
- `website/download.html`：动态读取 `website/releases.json`，展示真实构建产物、体积、SHA-256 与 Windows CI 构建状态。
- `website/help.html`：安装、外部引擎配置、错误码速查与脱敏反馈说明。
- `website/legal.html`：隐私保护承诺、服务条款、第三方开源许可证声明与关于信息。
- `website/404.html`、`website/sitemap.xml`、`website/robots.txt`。
- `website/assets/`：自包含 `style.css`、`app.js`、`logo.svg` 与 `screenshots/*.png`。

## 2. 诚实展示原则
- 下载页禁止出现无真实构建包支撑的虚假下载按钮与虚构下载计数。
- 所有本地相对链接与图片资源均经过自动化测试校验，确保无断链与缺失图片。
