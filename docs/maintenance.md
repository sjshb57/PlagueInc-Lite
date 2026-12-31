# 构建与维护

## 分步构建

从仓库根目录运行。日常生成使用 [README](../README.md) 中的 `build`。单独更新依赖、检查版本差异或排查失败时可使用以下步骤。

```sh
python3 -m lite deps
python3 -m lite verify local/game.apk --extended --out out/reports/d8

python3 -m lite deps --shrink local/game.apk
python3 -m lite verify local/game.apk --candidate out/shrunk.zip --extended --out out/reports/r8
python3 -m lite strip local/game.apk
python3 -m lite preview local/game.apk --lite-mpp
```

| 旧入口 | 新子命令 | 行为 |
| --- | --- | --- |
| `build.py` | `deps` | 无需 APK，生成 D8 基线 `out/candidate.zip` |
| `build.py --shrink APK` | `deps --shrink APK` | 从游戏提取保留规则，生成 `out/shrunk.zip` |
| `verify.py APK` | `verify APK` | 默认检查 `out/candidate.zip`，用 `--candidate` 选择其他依赖，`--out` 指定报告目录 |
| `strip_game.py APK` | `strip APK` | 默认读取输出目录中的 `shrunk.zip`，可用 `--candidate out/candidate.zip` 对照 D8 |
| `preview.py APK` | `preview APK` | 读取输出目录中的 `lite.zip`、`lite.json`，核对源 APK 和 DEX 摘要后组装 APK |
| `preview.py --mpp` | `native` | 无需 APK，生成独立原生 Sentry 补丁 |

为同一组 `deps --shrink`、`strip` 和 `preview` 指定同一个 `--out` 目录。构建过程在其中使用临时目录，处理成功后再替换对应文件。失败后可能仍有上次产物，以本次命令成功时列出的文件为准。`verify` 在判定不兼容或严格检查未通过时仍输出 [诊断报告](validation.md)。

## 目录分工

| 位置 | 维护内容 |
| --- | --- |
| [lite](../lite/) | `__main__.py` 定义子命令与执行顺序，`inputs.py` 校验下载，`archives.py` 统一 DEX 顺序 |
| [lite/analysis](../lite/analysis/) | DEX 声明及指令、Android API、ABI、资源表、清单与 AAR 交叉检查 |
| [lite/game](../lite/game/) | `targets.py` 定义游戏类与剥离范围，`smali.py` 处理包装方法，`rules.py` 处理具体游戏调用，`main_bar.py` 处理升级横幅、本地 Premium 判断及主栏布局，`checks.py` 检查改写结果 |
| [config](../config/) | `modules.lock` 固定依赖与 R8，`classpath.lock` 固定编译辅助库，`tools.lock` 固定 smali 工具，`preview.lock` 固定 Kotlin、ARSCLib 与 Patcher，`shrink.pro` 保存 R8 规则 |
| [morphe/patches](../morphe/patches/src/main/kotlin/app/sjshb57/patches/plagueinc/cleanup/) | 保留 Morphe 的 Kotlin 包路径，维护目标版本、补丁入口、清单与原生规则 |
| [morphe/preview](../morphe/preview/) | 使用 ARSCLib 在本地应用同一组规则，供 Python 组装 APK |
| [tests](../tests/) | 无游戏文件的 Python 测试和 Kotlin 规则测试 |

## 适配新版本

1. 使用新目录构建 D8 和 R8，分别执行 `verify --extended`。先检查新缺失的类、签名、资源字段、服务提供者和清单入口。锁文件中的依赖版本可能与原包不同。
2. 按需更新 `config/`。D8 和 R8 均只编译锁定的依赖，最低 API 为 32。R8 使用 API 36 和 Apache HTTP 参考库，读取 AAR 的使用方规则，关闭重命名和优化。原包 R 类作为外部依赖保留，避免写入未链接的资源索引。
3. 运行 `strip`。脚本只反汇编游戏和所需资源类，单线程重新组装。遇到未识别的 SafeDK 跳转、UID 传递变化、资源映射变化、JNI 声明变化或关键调用丢失时，复核报错方法和调用者。
4. 检查 `NativePatch.kt` 的目标版本与 ABI、`LiteRules.kt` 的清单和库列表、`NativeSentry.kt` 的 ELF 结构及调用区间。确认规则仍适用后更新目标版本和 [Kotlin 测试](../tests/RulesTest.kt)，重新生成同版补丁。
5. 对比直接组装结果与 Morphe 输出，再使用带完整资源的 APK 验证启动、存档、年龄检查及商店行为。不能跨版本复用旧 DEX 或整合补丁。

### 依赖版本来源

1.28.2 的 APK 根目录包含部分组件的版本标记。比对 Maven 坐标、原包 `.properties` 和官方 AAR 中的同名文件后，将 `age-signals` 对齐至 0.0.4，`play-services-base` 和 `play-services-basement` 对齐至 18.10.0，`transport-api` 对齐至 3.0.0，`transport-runtime` 和 `transport-backend-cct` 对齐至 3.1.8，`firebase-encoders-json` 对齐至 18.0.0。下载与构建仍以锁文件及 SHA-256 为准。缺少标记不影响构建，广告 SDK 的版本标记也不会引入依赖。

## 游戏修改范围

- 恢复应用初始化、Activity 跳转和请求码，保留空 Intent 检查。游戏日志改用系统日志。
- 删除广告、视频广告、同意管理、统计与崩溃上报的控制器及相关引用。移除广告专用设置入口，保留隐私政策和年龄检查。
- 按方法签名处理升级横幅及主栏布局。本地 `PurchaseManager.isPremium()` 返回 `true`，不改写 `DebugPremium`。仅替换主栏布局判断中的广告状态读取，保留文字控件的状态判断与解药模式查询结果。
- 基因菜单使用原有锁定提示。解药试用在需要广告时显示不可用提示。疫情模式隐藏广告按钮并保留购买按钮，不触发奖励或广告失败后继续游戏的回调。
- 任务提交沿用原 UID。保留供原生层查找的统计入口签名，移除发送逻辑和已识别的 Java 到原生统计调用。

本地 `strip` 生成的第一个 DEX 包含游戏和资源类，后续 DEX 来自依赖库。Morphe 整合补丁先检查目标及游戏入口，再清空旧类，通过 `extendWithAll` 顺序载入本地生成的 DEX，最后清理清单、原生库和匹配的文件。独立补丁和整合补丁各自只编译需要的入口。

## APK 文件清理

本地打包和 Morphe 整合补丁共用 `LiteRules.kt` 的 `discardFile`。仅按完整目录前缀匹配 `assets/ad-viewer/` 和 `assets/audience_network/`，根目录文件按 `rootMetadata` 精确匹配。其他目录内的同名文件、未列出的版本标记及 `META-INF/services/` 均保留。单独的原生 Sentry 补丁不执行文件清理。

## 清单与原生库

`LiteRules.kt` 只删除匹配的声明。从原版或已手动精简的清单开始均可。保留原有启动、生命周期、游戏和年龄检查入口，移除广告、统计、WorkManager、Room 等入口。默认移除 Billing 权限、商店查询、Billing 元数据和 4 个 Billing 或 Google Play Activity。购买、商店跳转或部分 Google Play 弹窗可能无法正常使用。

补丁根据 ELF 符号和 PLT 重定位找到主库中的 Sentry 调用，保留系统日志、互斥锁释放和内存清理。移除对 `libsentry.so` 的硬依赖和对应导入，再删除 SDK 库。只删除 `libsentry.so` 会导致原版主库加载失败。

| 来源 | arm64 库 | 处理 |
| --- | --- | --- |
| 游戏与 C++ 运行库 | `libPlagueIncAndroidNative.so`、`libc++_shared.so` | 修改主库，原样保留运行库 |
| Sentry | `libsentry.so`、`libsentry-android.so` | 解除依赖后删除 |
| AppLovin、Unity | `libapplovin-native-crash-reporter.so`、`libunitycoherencenative.so` | 删除 |
| APM、PGL、广告布局和预加载 | `libapminsighta.so`、`libapminsightb.so`、`libnms.so`、`libbuffer_pgl.so`、`libfile_lock_pgl.so`、`libpglarmor.so`、`libtt_ugen_layout.so` | 删除 |

仅匹配 `lib/arm64-v8a/` 下列出的文件。新增的未知 SO 和 assets 中的同名文件会保留，缺少游戏主库或 C++ 运行库则停止。

## 仓库检查

```sh
python3 -m unittest -v
python3 -m lite deps
python3 -m tests.check_morphe
python3 -m lite native
```

单元测试只依赖 Python 标准库。其余三项需要 Java 21 和 curl。GitHub Actions 检查 Python 3.10 和 3.12，构建 D8 基线、编译整合入口、执行 Kotlin 规则检查并打包独立原生补丁。完整游戏构建和补丁执行留在本地。
