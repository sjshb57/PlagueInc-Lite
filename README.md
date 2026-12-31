# PlagueInc-Lite

在本地重建 Plague Inc. 的 Android 依赖，移除广告、统计和崩溃上报相关代码，保留游戏主体、资源映射和游戏素材。支持 **1.28.3（185279581）** 和 **1.28.2（183115437）** 的 arm64 单 APK。

## 快速构建

需要 Python 3.10+、JDK 21 和 curl。在仓库根目录执行，输入文件由使用者自行提供。

```sh
python3 -m lite build local/game.apk --lite-mpp
```

这条命令会构建 R8 依赖，检查资源与调用关系，剥离游戏 DEX，清理清单、原生库、广告目录和根目录元数据，最后生成未签名 APK 和 Morphe 整合补丁。只需要 APK 时省略 `--lite-mpp`。首次构建从 Google Maven、Maven Central 和 Android SDK 仓库下载工具及依赖，校验 SHA-256 后放入 `cache/`。

| 输出 | 用途 |
| --- | --- |
| `out/lite-unsigned.apk` | 已包含全部改动。确认资源完整、对齐并签名后安装 |
| `out/PlagueInc-Lite.mpp` | 导入 Morphe，对同版本且仍有原始 DEX 和主库的 APK 应用 **Plague Inc. Lite** |
| `out/lite.zip`、`out/lite.json` | 游戏与依赖 DEX，以及输入输出摘要、引用检查结果 |
| `out/shrunk.zip` | 由 R8 构建的第三方依赖，用于单独检查或重新剥离 |

APK 和整合补丁任选其一，避免重复应用。整合补丁内含当前输入的游戏 DEX，只能用于相同版本名和版本号的 APK。不同版本分别构建，建议用 `--out out/1.28.3` 等目录分开保存。仓库不包含游戏文件。生成的 APK、Lite DEX 和整合补丁含本地游戏代码，请勿上传。

## 默认精简范围

- 构建时读取原包的依赖版本标记，并将差异写入 `lite.json`。依赖下载使用经过验证的锁文件。具体规则见[版本来源](docs/maintenance.md#依赖版本来源)。
- 删除最终游戏和依赖 DEX 的 `.line` 行号，保留方法和类名。崩溃堆栈将缺少源码行号。
- 仅从游戏的 DEX 资源类中删除无静态引用的整数常量，保留全部 `R$id` 字段、数组、第三方资源类及原有资源文件。

## 资源处理

- 保留 `res/` 下的全部文件，不重新编译其中的 XML。根目录的 `AndroidManifest.xml` 会单独修改。
- 直接打包时原样复制 `resources.arsc`。Morphe Patcher 2.9.1 会重写资源表，实测 AAPT2 导出的资源 ID 和内容一致。
- 只删除 `assets/` 下的 `ad-viewer/`、`audience_network/` 两个目录。
- 默认删除 APK 根目录的 `com/` 和 `google/`，保留 `src/google/`、`META-INF/services/` 和应用使用的 `okhttp3/`。另清理[列出的 28 个根目录文件和部分 SDK 元数据](morphe/patches/src/main/kotlin/app/sjshb57/patches/plagueinc/cleanup/LiteRules.kt)。保留其他素材及未列出的 `.properties`。

## 使用限制

- 缺少 `assets/` 或 `res/` 的样本可用于构建和静态检查。运行游戏需补齐同版本的资源。更换签名前请备份存档，不同签名无法直接覆盖安装。
- 清单默认删除 Billing 权限、商店查询和部分 Google Play 入口。购买、商店跳转与相关弹窗可能不可用。保留年龄检查和隐私政策。
- 隐藏升级横幅，游戏主栏使用无广告布局。本地 `PurchaseManager.isPremium()` 固定返回 `true`，会影响所有调用此方法的本地判断。此修改不会生成交易记录或发放广告奖励。
- 已替换 Lite DEX 且仍保留原版游戏主库时，可用 `python3 -m lite native` 单独生成 `out/PlagueInc-Native-Sentry.mpp`。它同时支持上述两个版本，只处理原生 Sentry，不能与整合补丁同时应用。

## 开发与维护

```sh
python3 -m lite --help
python3 -m unittest -v
```

旧版根目录脚本已合并为 `python3 -m lite`。默认产物目录改为 `out/`，下载缓存仍在 `cache/`。可通过 `--out` 分开保存不同版本的结果。

- [构建步骤和版本维护](docs/maintenance.md) 包含旧命令对照、目录分工、游戏及原生库规则。
- [检查报告和实测结果](docs/validation.md) 说明退出码、已验证范围和真机测试限制。
