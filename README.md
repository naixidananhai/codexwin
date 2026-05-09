# MSIX Auto-Fetcher

GitHub Actions 自动抓取 Microsoft Store 应用的 MSIX 包并发布到 GitHub Releases。

## 工作原理

1. **定时调度**：每 5 天（UTC 00:00）自动运行
2. **获取链接**：通过 [store.rg-adguard.net](https://store.rg-adguard.net/) 的 API 获取指定应用的下载链接
3. **筛选 MSIX**：自动筛选出最合适的 MSIX 包（优先 `.msixbundle` > x64 > neutral）
4. **下载上传**：下载文件并自动发布到 GitHub Releases

## 配置项

配置在 `scripts/fetch_and_release.py` 中：

| 变量 | 说明 | 默认值 |
|------|------|--------|
| `STORE_URL` | Microsoft Store 的应用链接 | `https://apps.microsoft.com/detail/9plm9xgg6vks?hl=zh-CN&gl=GB` |
| `MODE` | 下载环（`fast/slow/rp/retail`） | `retail` |

## 手动触发

在 GitHub 仓库页面中：
1. 点击 **Actions** 标签
2. 在左侧选择 **Fetch MSIX Package**
3. 点击 **Run workflow** → **Run workflow**
