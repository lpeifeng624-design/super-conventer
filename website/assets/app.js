async function loadReleaseManifest() {
  const container = document.getElementById("release-manifest-container");
  if (!container) return;
  try {
    const resp = await fetch("releases.json", { cache: "no-store" });
    if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
    const data = await resp.json();

    const verEl = document.getElementById("latest-version-label");
    if (verEl) verEl.textContent = `v${data.version} (${data.channel} · ${data.release_date})`;

    let html = `<div class="notice-box"><strong>构建与签名透明说明：</strong>${data.windows_installer_status} 签名状态：${data.code_signing_status}。</div>`;

    if (Array.isArray(data.artifacts) && data.artifacts.length > 0) {
      html += `<h3>当前环境已生成的真实构建产物</h3><table class="data-table"><thead><tr><th>文件名</th><th>平台</th><th>体积</th><th>SHA-256 校验值</th></tr></thead><tbody>`;
      for (const item of data.artifacts) {
        html += `<tr><td><code>${item.filename}</code></td><td>${item.platform}</td><td>${item.size_mb} MB</td><td><code>${item.sha256}</code></td></tr>`;
      }
      html += `</tbody></table>`;
    }

    if (Array.isArray(data.planned_windows_artifacts) && data.planned_windows_artifacts.length > 0) {
      html += `<h3 style="margin-top:24px;">Windows 官方发行包（通过 GitHub Actions windows-latest 自动构建）</h3><table class="data-table"><thead><tr><th>目标文件名</th><th>目标平台</th><th>当前状态</th></tr></thead><tbody>`;
      for (const win of data.planned_windows_artifacts) {
        html += `<tr><td><code>${win.filename}</code></td><td>${win.platform}</td><td>${win.status}</td></tr>`;
      }
      html += `</tbody></table>`;
    }

    container.innerHTML = html;
  } catch (err) {
    container.innerHTML = `<div class="notice-box">未能加载 <code>releases.json</code>（请通过本地 HTTP 服务打开本网站，例如 <code>python3 -m http.server -d website</code>）。</div>`;
  }
}

document.addEventListener("DOMContentLoaded", loadReleaseManifest);
