# 构建与维护

## 分步执行

常规使用只需运行 [README 中的构建命令](../README.md#构建)。排查问题时可以单独执行各阶段。

```sh
python3 -m lite deps --shrink local/game.apk
python3 -m lite verify local/game.apk --candidate out/shrunk.zip --extended
python3 -m lite strip local/game.apk
python3 -m lite preview local/game.apk --lite-mpp
```

- `deps --shrink` 构建 R8 依赖 `shrunk.zip`。不带参数的 `deps` 构建 D8 基线 `candidate.zip`，也是 `verify` 默认检查的文件。
- `strip` 生成 `lite.zip` 和 `lite.json`。首个 DEX 包含游戏、编译器辅助类和资源类，后续 DEX 为依赖。
- `preview` 校验 Lite 版本及输入 APK、DEX 的摘要。修改 DEX 规则后重新执行 `strip`。使用 `--out` 时，两个步骤应指定同一目录。
- `python3 -m lite native` 生成独立的 `PlagueInc-Native-Sentry.mpp`。仅用于已替换 Lite DEX、仍保留原版游戏主库的 APK，勿叠加整合补丁。

## 维护位置

| 位置 | 职责 |
| --- | --- |
| [config](../config/) | 锁定依赖与 SHA-256，维护 R8 保留规则 |
| [lite/analysis](../lite/analysis/) | 核对 DEX 引用、平台接口、清单、资源映射和依赖版本 |
| [lite/game](../lite/game/) | 定义保留范围，处理 SafeDK、广告和 HUD，复核 JNI 与关键调用 |
| [Morphe 源码](../morphe/patches/src/main/kotlin/app/sjshb57/patches/plagueinc/cleanup/) | `NativePatch.kt` 定义唯一目标，`LiteRules.kt` 统一清单和文件规则，`NativeSentry.kt` 处理 ELF |

构建会读取 APK 内的 `.properties` 和 `META-INF/*.version`，差异记录在 `lite.json` 的 `dependency_versions`。下载仍以锁文件为准。修改依赖时先核对版本与摘要，再比较 D8 和 R8 报告。

## 验证

```sh
python3 -m unittest -v
python3 -m tests.check_morphe
```

`verify --extended` 默认将摘要和明细写入 `out/reports/`。优先检查缺失的成员、回调、清单入口及资源 ID。退出码 `1` 表示不兼容或执行失败。`--strict` 还会对待剥离的原包引用、未解析项和未覆盖指令返回 `2`。

- **主栏**　`updateMainBar()` 只固定布局、感染数和死亡数三处判断，保留国家名称分支。`setMainBarUI()` 保留解药模式返回值。
- **帮助中心**　保留 SupportNexus 和实际引用的辅助类。复核 API 33 返回手势的系统版本判断，最低 API 为 32。
- **原生库**　通过 ELF 符号和 PLT 重定位查找 Sentry 调用。检查主库不再依赖 `libsentry.so`，JNI 导出、内存释放和互斥锁释放仍保留。
- **文件**　根目录规则按前缀匹配。核对 `okhttp3/`、`src/google/` 和 `META-INF/services/` 未受影响。用完整 APK 比对 `res/` 文件并实测启动、主栏、帮助中心和存档。
