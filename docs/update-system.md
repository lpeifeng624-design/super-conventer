# Universal Converter 安全自动更新系统设计

## 1. 核心安全策略
1. **传输安全**：`UpdateService.validate_download_url()` 强制要求下载链接使用 `HTTPS`（仅在本地单元测试显式传入 `allow_localhost_http=True` 时允许 `127.0.0.1/localhost`），并支持可信发布域白名单拦截钓鱼域名。
2. **完整性校验**：下载完成后先写入 `.part` 临时文件，严格比对 64 位十六进制 `SHA-256`，不一致立即删除临时文件并拒绝安装。
3. **发布者身份验签**：客户端使用发布者 `Ed25519` 公钥验证更新包数字签名（`verify_package_ed25519`），防止镜像被替换或篡改。
4. **用户显式授权**：绝不在后台静默强制安装或未经用户同意重启软件。
5. **配置备份与失败回滚**：下载更新前自动备份用户配置文件（`backup_config`），校验失败或异常时自动清理损坏包并调用 `restore_config` 恢复原配置。

## 2. 本地参考更新服务
- 实现于 `server/app.py`（`GET /api/v1/releases/latest`、`GET /api/v1/releases/download/{filename}`、`GET /api/v1/releases/public-key`）。
- 生产环境需部署至具备正式 TLS 证书的 HTTPS 域名，并将发布签名私钥存放于 HSM/CI 安全密钥库。
