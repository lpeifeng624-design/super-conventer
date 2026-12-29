# 应用运行期自动化任务调度（Automation Scheduler）

## 1. 运行边界声明（诚实披露）
- **本模块（`RuntimeAutomationScheduler`）仅在 Universal Converter 应用处于运行状态时生效**，关闭软件后所有定时与目录监听任务会立即安全停止并释放后台线程。
- 未注册 Windows Task Scheduler 或系统级后台服务，绝不宣称软件关闭后仍可在后台执行。

## 2. 触发模式与安全机制
- **4 种触发方式**：`manual`（手动）、`interval`（定时间隔）、`watch_new`（目录新增文件）、`watch_change`（目录新增或修改文件）。
- **防死循环校验**：注册与运行前严格检测 `watch_dir` 与 `output_dir` 是否相同或互为父子目录，若存在重叠直接拦截，防止输出文件再次触发监听形成无限循环。
- **文件指纹去重**：按 `(绝对路径, mtime_ns, size)` 去重，已处理文件不会被反复重复处理。
- **异常隔离与退出清理**：监听目录缺失或无权限时仅记录失败日志而不崩溃；主窗口 `closeEvent` 自动调用 `shutdown()` 优雅结束线程。
