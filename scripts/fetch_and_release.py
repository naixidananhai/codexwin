#!/usr/bin/env python3
"""
从 store.rg-adguard.net 获取 Microsoft Store 应用的 MSIX 包下载链接，
下载并发布到 GitHub Releases。

工作流程：
1. POST 请求到 store.rg-adguard.net 的 /api/GetFiles 端点
2. 解析返回的 HTML 表格，找到 .msix / .msixbundle / .eappx 等文件
3. 过滤出最合适的包（优先 .msixbundle > x64 > neutral）
4. 下载文件
5. 输出 GitHub Actions 所需的 outputs

API 细节（通过抓包分析）：
  - 端点: POST https://store.rg-adguard.net/api/GetFiles
  - 参数: type=url, url=..., ring=Retail, lang=zh-CN
  - 返回: HTML 表格（不是 JSON）
"""

import os
import re
import sys
import ssl
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

# ---------------------------------------------------------------------------
# 配置
# ---------------------------------------------------------------------------
STORE_URL = (
    "https://apps.microsoft.com/detail/9plm9xgg6vks?hl=zh-CN&gl=GB"
)
API_URL = "https://store.rg-adguard.net/api/GetFiles"
# 下载环: Fast / Slow / RP / Retail（大小写敏感）
RING = "Retail"

DOWNLOAD_DIR = Path("msix_downloads")
# GitHub Actions 输出文件
GITHUB_OUTPUT = os.environ.get("GITHUB_OUTPUT", "")

# 在 GitHub Actions（Ubuntu）上默认 SSL 验证通过
# Windows 上如果遇到证书问题才需要：
if os.name == "nt":
    # 某些 Windows 环境对 Microsoft CDN 域名有 SSL 问题
    # 仅在下载时放宽验证
    _ssl_ctx = ssl.create_default_context()
else:
    _ssl_ctx = None


# ---------------------------------------------------------------------------
# 辅助函数
# ---------------------------------------------------------------------------

def log(msg: str) -> None:
    print(f"[{datetime.now(timezone.utc).isoformat()}] {msg}", flush=True)


def fetch_links(url: str, ring: str) -> str:
    """向 API 发送 POST，返回原始响应体"""
    data = urllib.parse.urlencode({
        "type": "url",
        "url": url,
        "ring": ring,
        "lang": "zh-CN",
    }).encode()

    req = urllib.request.Request(
        API_URL,
        data=data,
        headers={
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/125.0.0.0 Safari/537.36"
            ),
            "Content-Type": "application/x-www-form-urlencoded",
            "Referer": "https://store.rg-adguard.net/",
        },
    )
    log(f"POST {API_URL}  (ring={ring})")
    with urllib.request.urlopen(req, timeout=60) as resp:
        body = resp.read().decode("utf-8", errors="replace")
    log(f"Response length: {len(body)} bytes")
    return body


def parse_links(html: str) -> list[dict]:
    """从 API 返回的 HTML 表格中解析下载链接

    API 返回的 HTML 结构：
      <table class="tftable">
        <tr>
          <td><a href="URL">文件名.msix</a></td>
          <td>过期时间</td>
          <td>SHA-1</td>
          <td>文件大小</td>
        </tr>
      </table>
    """
    links = []

    # 方法1: 用正则匹配 <a href="...">文件名.扩展名</a>
    # 匹配所有链接
    for m in re.finditer(
        r'<a\s+href="([^"]+)"[^>]*>([^<]+(?:\.msix|\.msixbundle|\.eappx|\.appx|\.appxbundle|\.BlockMap))</a>',
        html,
        re.I,
    ):
        url = m.group(1).strip()
        fname = m.group(2).strip()
        links.append({"filename": fname, "url": url})

    # 方法2: 如果上面的没匹配到，放宽条件
    if not links:
        for m in re.finditer(
            r'<a\s+href="([^"]+)"[^>]*>([^<]+\.\w+)</a>',
            html,
            re.I,
        ):
            url = m.group(1).strip()
            fname = m.group(2).strip()
            if url.startswith("http") and fname:
                links.append({"filename": fname, "url": url})

    return links


def pick_best_msix(links: list[dict]) -> dict | None:
    """
    从链接列表中选出最合适的 MSIX 包。
    优先顺序：
    1. .msixbundle（包含所有架构的大包，首选）
    2. .msix x64
    3. .msix neutral
    4. .msix arm64
    5. 第一个可用的
    """
    if not links:
        return None

    # 过滤出 msix 相关文件
    msix_links = []
    for link in links:
        name = link.get("filename", "").lower()
        url = link.get("url", "")
        if not url.startswith("http"):
            continue
        if not any(ext in name for ext in [".msix", ".eappx", ".appx"]):
            continue
        msix_links.append(link)

    if not msix_links:
        log("No MSIX/APPX files found in results")
        return None

    log(f"Found {len(msix_links)} MSIX/APPX-related links")

    # 1. .msixbundle (跨架构包)
    for link in msix_links:
        if ".msixbundle" in link["filename"].lower():
            log(f"Picking .msixbundle: {link['filename']}")
            return link

    # 2. x64
    for link in msix_links:
        nl = link["filename"].lower()
        if "x64" in nl or "amd64" in nl:
            log(f"Picking x64: {link['filename']}")
            return link

    # 3. neutral
    for link in msix_links:
        if "neutral" in link["filename"].lower():
            log(f"Picking neutral: {link['filename']}")
            return link

    # 4. arm64
    for link in msix_links:
        if "arm64" in link["filename"].lower():
            log(f"Picking arm64: {link['filename']}")
            return link

    # 5. 第一个
    best = msix_links[0]
    log(f"Picking first available: {best['filename']}")
    return best


def download_file(url: str, dest: Path) -> None:
    """下载文件到指定路径"""
    log(f"Downloading: {url}")
    log(f"Target: {dest}")

    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/125.0.0.0 Safari/537.36"
            ),
        },
    )

    # 在 Windows 上使用宽松 SSL 上下文
    kwargs = {"timeout": 300}
    if _ssl_ctx:
        kwargs["context"] = _ssl_ctx

    with urllib.request.urlopen(req, **kwargs) as resp:
        total = int(resp.headers.get("Content-Length", 0))
        log(f"Content-Length: {total} bytes ({total / 1024 / 1024:.1f} MB)")
        downloaded = 0
        last_pct = -1
        with open(dest, "wb") as f:
            while True:
                chunk = resp.read(8192)
                if not chunk:
                    break
                f.write(chunk)
                downloaded += len(chunk)
                if total:
                    pct = int(downloaded / total * 100)
                    if pct >= last_pct + 10:
                        last_pct = pct
                        log(f"  Progress: {pct}% ({downloaded / 1024 / 1024:.1f} MB)")

    log(f"Saved: {dest} ({dest.stat().st_size / 1024 / 1024:.1f} MB)")


def write_github_output(key: str, value: str) -> None:
    """将 key=value 写入 GITHUB_OUTPUT 供后续 step 使用"""
    if not GITHUB_OUTPUT:
        log(f"[LOCAL TEST] GITHUB_OUTPUT: {key}={value}")
        return
    with open(GITHUB_OUTPUT, "a") as f:
        f.write(f"{key}={value}\n")
    log(f"Wrote GITHUB_OUTPUT: {key}={value}")


# ---------------------------------------------------------------------------
# 主流程
# ---------------------------------------------------------------------------

def main() -> int:
    # 创建下载目录
    DOWNLOAD_DIR.mkdir(parents=True, exist_ok=True)

    # 1. 从 API 获取链接
    try:
        body = fetch_links(STORE_URL, RING)
    except Exception as e:
        log(f"ERROR: Failed to fetch links: {e}")
        return 1

    if not body:
        log("ERROR: Empty response from API")
        return 1

    # 2. 解析 HTML 获取下载链接
    links = parse_links(body)
    if not links:
        log("ERROR: No links parsed from response")
        # 保存响应用于调试
        with open("debug_response.html", "w", encoding="utf-8") as f:
            f.write(body)
        log("Saved response to debug_response.html for inspection")
        return 1

    log(f"Total links found: {len(links)}")

    # 3. 选择最佳 MSIX 文件
    best = pick_best_msix(links)
    if not best:
        for link in links:
            log(f"  - {link.get('filename', 'N/A')}: {link.get('url', 'N/A')[:80]}...")
        log("ERROR: No suitable MSIX file found")
        return 1

    file_name = best["filename"]
    file_url = best["url"]
    log(f"Selected file: {file_name}")

    # 清理文件名中的非法字符
    safe_name = re.sub(r'[<>:"/\\|?*]', "_", file_name)
    dest_path = DOWNLOAD_DIR / safe_name

    # 4. 下载文件
    try:
        download_file(file_url, dest_path)
    except Exception as e:
        log(f"ERROR: Failed to download file: {e}")
        return 1

    if not dest_path.exists() or dest_path.stat().st_size == 0:
        log("ERROR: Downloaded file is empty or missing")
        return 1

    # 5. 准备版本标签（使用日期）
    now = datetime.now(timezone.utc)
    version_date = now.strftime("%Y%m%d-%H%M%S")
    release_tag = f"msix-{version_date}"

    # 6. 写入 GitHub Actions outputs
    write_github_output("release_tag", release_tag)
    write_github_output("fetch_time", now.isoformat())
    write_github_output("file_name", safe_name)
    write_github_output("file_path", str(dest_path))

    log(f"Release tag: {release_tag}")
    log("=== Done ===")
    return 0


if __name__ == "__main__":
    sys.exit(main())
