# PlagueInc-Lite

在本地精简 **Plague Inc. 1.28.3（185279581）arm64 单 APK**，移除广告、统计和崩溃上报，保留游戏主体、帮助中心与原有资源。

## 构建

准备 Python 3.10+、JDK 21、curl 和完整原版 APK。在仓库根目录运行以下命令。

```sh
python3 -m lite build local/game.apk --lite-mpp
```

首次构建会下载校验过的工具和依赖到 `cache/`。只需要 APK 时可省略 `--lite-mpp`。下列两种方式任选其一。

| 输出 | 用法 |
| --- | --- |
| `out/lite-unsigned.apk` | 自行签名后安装。更换签名前请备份存档 |
| `out/PlagueInc-Lite.mpp` | 导入 Morphe，对完整的同版原包应用 **Plague Inc. Lite** |

补丁内含游戏 DEX。请勿公开上传补丁、APK 或中间产物。缺少游戏素材或 `res/` 的样本仅适合分析和构建验证。

## 默认处理

- 使用 R8 裁剪依赖，清除 DEX 行号和未使用的游戏资源常量。保留 `R$id`、资源数组和第三方资源类。
- 清理 `AndroidManifest.xml`，解除游戏主库对 Sentry 的依赖，删除不再使用的 SDK 原生库。
- 删除根目录 `com/`、`google/`、部分 SDK 元数据和 `assets/` 下的 `ad-viewer/`、`audience_network/`。保留其他素材和全部 `res/` 文件，不重编资源 XML。
- 直接打包原样复制 `resources.arsc`。Morphe Patcher 2.9.1 会重写资源表，实测 AAPT2 导出的资源 ID 和内容一致。

主栏使用无广告布局。本地 `PurchaseManager.isPremium()` 固定返回 `true`，不生成交易记录或广告奖励。Billing 权限和部分商店入口已移除，购买或相关弹窗可能不可用。

分步构建、独立 Sentry 补丁和验证方法见[维护说明](docs/maintenance.md)。
