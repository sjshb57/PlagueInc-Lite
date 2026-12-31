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
3. 运行 `strip`。脚本只反汇编游戏、所需的编译器辅助类和资源类，单线程重新组装。遇到未识别的 SafeDK 跳转、UID 传递变化、资源映射变化、JNI 声明变化或关键调用丢失时，复核报错方法和调用者。
4. 检查 `NativePatch.kt` 的目标版本与 ABI、`LiteRules.kt` 的清单和库列表、`NativeSentry.kt` 的 ELF 结构及调用区间。确认规则仍适用后更新 `gameTargets`和 [Kotlin 测试](../tests/RulesTest.kt)，重新生成同版补丁。
5. 对比直接组装结果与 Morphe 输出，再使用带完整资源的 APK 验证启动、存档、年龄检查及商店行为。不能跨版本复用旧 DEX 或整合补丁。

### 依赖版本来源

构建和验证会按 Maven 坐标核对根目录的 `.properties`、`META-INF/*.version` 和协程版本标记。在 `lite.json` 或验证报告的 `details.json` 中查看 `dependency_versions`。APK 签名不提供完整依赖清单，部分 Lifecycle 文件也只含 Gradle 任务描述。无效和缺失的标记会被忽略。原包实测读到 43 个有效版本，包含 GridLayout 1.1.0。

下载时仍使用 `modules.lock` 中的版本和 SHA-256。出现差异会列出原包和锁定版本，不自动下载未知版本或加回广告依赖。升级时先核对来源和摘要，再通过 D8、R8 和带资源的 APK 验证。

### 依赖与 DEX

- 主栏 XML 需要 CardView，国家菜单及世界概览 XML 需要 GridLayout。Picasso 通过 OkHttp 加载图片。即使游戏没有直接调用这些类，也要检查 XML 和传递依赖。
- 不再引入 ProfileInstaller 和旧版 WakefulBroadcastReceiver。Billing 直接使用 `CCTDestination`。已删除清单中的后端发现服务，因此 R8 构建前只排除 `CctBackendFactory`，其余类由 R8 判定是否保留。D8 用于对照，仍包含该工厂。
- `strip` 比对游戏和候选库的字段引用，仅从游戏的 `R$*` 类移除未被引用的整数常量，保留 `R$id`、数组及所有第三方资源字段。组装后核对剩余声明和数值。若新版本引入按名称反射读取 R 字段的逻辑，先检查是否需要增加保留范围。
- `StripLines.java` 通过现有 dexlib2 清理最终各 DEX 的行号记录，包括依赖 DEX。原 APK 和独立的候选库文件不变。使用 JDK 21 的单文件启动功能，无需额外构建系统。

## 游戏修改范围

- 恢复应用初始化、Activity 跳转和请求码，保留空 Intent 检查。游戏日志改用系统日志。
- 删除广告、视频广告、同意管理、统计与崩溃上报的控制器及相关引用。移除广告专用设置入口，保留隐私政策和年龄检查。
- 按方法签名处理升级横幅及主栏布局。本地 `PurchaseManager.isPremium()` 返回 `true`，不改写 `DebugPremium`。仅替换主栏布局判断中的广告状态读取，保留文字控件的状态判断与解药模式查询结果。
- 基因菜单使用原有锁定提示。解药试用在需要广告时显示不可用提示。疫情模式隐藏广告按钮并保留购买按钮，不触发奖励或广告失败后继续游戏的回调。
- 任务提交沿用原 UID。保留供原生层查找的统计入口签名，移除发送逻辑和已识别的 Java 到原生统计调用。

1.28.3 的帮助中心位于 `com.ndemiccreations.supportnexus`，随游戏一起保留并还原 SafeDK 包装的跳转。仅当游戏代码引用且候选依赖没有提供时，才从原包带入 `RecordTag` 和 `UByte$$ExternalSyntheticBackport0`。升级时检查这些编译器生成的名称及签名。

`HelpDeskActivity` 在 API 33 及以上注册返回手势。含此类的输入会额外从编译 SDK 读取两个返回手势类型和 `Activity.getOnBackInvokedDispatcher()`，第三方依赖仍按 API 32 检查。以后升级时需复核原方法的系统版本分支。

`strip` 生成的第一个 DEX 包含游戏、辅助类和资源类，后续 DEX 来自依赖库。整合补丁把已核对的版本名写入 `extensions/plagueinc/version`，只声明对应的 `AppTarget`。执行时先核对包名、版本名、版本号及游戏入口，再清空旧类，通过 `extendWithAll` 载入同版 DEX。独立 Sentry 补丁不携带游戏 DEX，可用于 `gameTargets` 中的所有已验证版本。

## APK 文件清理

本地打包和 Morphe 整合补丁共用 `LiteRules.kt` 的 `discardFile`。从 APK 根目录匹配 `com/`、`google/`、`assets/ad-viewer/` 和 `assets/audience_network/`，根目录文件按 `rootMetadata` 精确匹配。另外移除部分 SDK 版本标记和广告组件验证文件。

在两个已验证版本中，`com/` 下的 AppLovin 后缀表与声明均有相同的 `okhttp3/` 副本，`google/` 下的协议定义均有相同的 `src/google/` 副本。保留这些副本、`META-INF/services/` 和其他目录下的同名文件。规则按前缀删除，升级时应复核目录内是否新增运行时文件。独立 Sentry 补丁不执行目录清理。

## 清单与原生库

`LiteRules.kt` 只删除匹配的声明。从原版或已手动精简的清单开始均可。保留启动、生命周期、游戏、帮助中心、年龄检查及 Picasso 入口。清理广告、统计、WorkManager、Room、ProfileInstaller 等声明和未用的广告、日历、短信、拨号及浏览器服务查询。移除 Wi-Fi 状态、前台服务、唤醒锁、振动权限。默认移除 Billing 权限、商店查询、Billing 元数据和 4 个 Billing 或 Google Play Activity。购买、商店跳转或部分 Google Play 弹窗可能无法正常使用。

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

单元测试只依赖 Python 标准库。其余三项需要 JDK 21 和 curl。GitHub Actions 检查 Python 3.10 和 3.12，构建 D8 基线、编译整合入口、执行 Kotlin 规则检查并打包独立原生补丁。完整游戏构建和补丁执行留在本地。
