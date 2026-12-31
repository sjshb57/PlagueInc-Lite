# PlagueInc-Lite

为 Android 版 Plague Inc. 构建第三方依赖 DEX，并检查现有游戏代码能否继续调用这些依赖。目标是在更新游戏时复用同一套构建和检查流程，保留原包的 `res/`、`resources.arsc`、资源类和 `assets/`。

**目前支持 1.28.2（183115437）的 arm64 单 APK。** 可在本地生成未签名测试包和 Morphe 整合补丁。仓库不包含游戏字节码或原生库，工具不上传样本。

## 本地构建

需要 Python 3.10+、Java 21 和 curl。已在 Linux、Python 3.12、OpenJDK 21 上测试。首次运行从 Google Maven、Maven Central 和 Android SDK 仓库下载依赖，校验 SHA-256 后缓存在 `cache/`。可将可信的单 APK 放在忽略的 `local/` 目录中，无需提供 assets。

```sh
python3 -m unittest -v
python3 build.py
python3 verify.py local/game.apk --extended --out results/d8

python3 build.py --shrink local/game.apk
python3 verify.py local/game.apk --candidate cache/shrunk.zip --extended --out results/r8
python3 strip_game.py local/game.apk
python3 preview.py local/game.apk --lite-mpp
```

- `cache/candidate.zip` 为 D8 基线。构建不需要 APK，最低 API 为 32。
- `cache/shrunk.zip` 为 R8 实验结果。只从 APK 提取静态依赖关系，生成保留规则，编译输入仍来自锁文件。使用 API 36 和可选 Apache HTTP 库作为编译参考，最低 API 仍为 32。
- `modules.lock` 固定运行依赖和编译器版本，`classpath.lock` 中的注解库仅供 R8 编译。候选版本不一定与原包完全一致。每个 AAR 提取 `classes.jar` 和 `libs/*.jar`，R8 另读取 AAR 使用方规则。构建结果只保存根目录 DEX。
- `shrink.pro` 关闭重命名和优化，保留系统入口、布局构造方法和部分动态加载类。原包的 R 类仅按类名声明为外部依赖，不生成替代实现，不把未链接的 AAR 资源索引写入 DEX。

## 游戏主体剥离

`strip_game.py` 默认使用 `cache/shrunk.zip`，可用 `--candidate cache/candidate.zip` 对照 D8 基线。初次执行会另下载 `tools.lock` 固定的 smali、baksmali 和相关依赖。脚本按源 DEX 选择游戏类和依赖需要的 R 类，临时反汇编，执行 `game_rules.py`，再单线程组装和复查。所有临时操作均在缓存目录完成。

- 恢复应用初始化、Activity 跳转和请求码，保留空 Intent 检查。游戏日志改用系统日志。
- 删除广告、视频广告、同意管理、统计与崩溃上报的控制器及相关引用。移除广告专用设置入口，保留隐私政策、年龄检查和游戏购买相关代码。清单裁剪对商店功能的影响见下文。
- 基因菜单使用原有锁定提示。解药试用在需要广告时显示不可用提示。疫情模式隐藏广告按钮并保留购买按钮，不触发奖励或广告失败后继续游戏的回调。
- 任务提交沿用原 UID。保留供原生层查找的统计入口签名，移除发送逻辑和已识别的 Java 到原生统计调用。

成功后，`cache/lite.zip` 的首个 DEX 包含游戏代码和原有资源映射，其余 DEX 来自候选依赖。`cache/lite.json` 记录输入输出校验值、类数、未处理的清单差异和平台依赖。运行失败时不要使用缓存中上一次生成的文件。产物含本地游戏代码，请勿提交。GitHub Actions 只运行单元测试、D8 基线和独立原生补丁构建。

更新游戏时，先重新生成对应版本的候选库并运行扩展检查，再执行剥离。脚本遇到不识别的调用结构、残留 SDK 类型、资源映射变化、JNI 声明变化或关键调用丢失会停止。优先复核报错方法及其调用者。不要将缓存中的旧 DEX 用于新版本。

## 本地构建与 Morphe 的分工

| 步骤 | 处理内容 |
| --- | --- |
| Lite 构建 | 从同版 APK 提取游戏类和 R 类，改写 SafeDK 和广告调用，使用 R8 构建第三方依赖，检查 JNI、资源和跨库引用 |
| Morphe 整合补丁 | 检查包名、版本及入口，移除旧类，按顺序载入整组 Lite DEX，清理清单，修改原生库并删除已确认的 SDK 库 |
| 本地预览 | 直接组装未签名 APK，复用同一组清单规则和原生处理代码，用于对比 Morphe 的输出 |

`preview.py` 打包前将源 APK 和 DEX 的 SHA-256 与 `cache/lite.json` 进行核对。使用完整 APK 时保留 assets。样本缺少 assets 时，安装前要先补回同版本的完整 assets，再对齐和签名。请提前备份存档，不同签名无法直接覆盖安装。

- `python3 preview.py local/game.apk --lite-mpp` 同时生成 `cache/lite-unsigned.apk` 和 `cache/PlagueInc-Lite.mpp`。在 Morphe 中导入后，对同版本、包含原始 DEX 和主库的单 APK 只应用 **Plague Inc. Lite**。整合补丁包含本地游戏代码，请勿上传至公共仓库或发布页。
- 省略 `--lite-mpp` 时只生成未签名 APK。该 APK 已包含全部修改，不要重复打补丁。
- `python3 preview.py --mpp` 无需游戏文件。它仅生成 `cache/PlagueInc-Native-Sentry.mpp`，给已经替换 Lite DEX 且仍使用原始主库的 APK 单独移除原生 Sentry。不要和整合补丁一起使用。

Morphe 源码位于 `morphe/patches/`。Patcher 2.9.1 先运行依赖补丁清空旧类，再通过 `extendWithAll` 合并本地生成的 DEX。整合补丁内的清单与原生修改和 DEX 配套执行。更新时先检查 `NativePatch.kt` 里的目标版本，再重新构建对应的 DEX。不要跨版本使用旧补丁。

### 清单与原生库

`LiteRules.kt` 只删除匹配的声明。从原版或已手动精简的清单开始均可。保留原有启动、生命周期、游戏和年龄检查入口，移除广告、统计、WorkManager、Room 等入口。默认移除 Billing 权限、商店查询、Billing 元数据和 4 个 Billing 或 Google Play Activity。购买、商店跳转或部分 Google Play 弹窗可能无法正常使用。

补丁根据 ELF 符号和 PLT 重定位找到主库中的 Sentry 调用，保留系统日志、解锁和清理。移除对 `libsentry.so` 的硬依赖和对应导入，再删除 SDK 库。只删除 `libsentry.so` 会导致原版主库加载失败。

| 来源 | arm64 库 | 处理 |
| --- | --- | --- |
| 游戏与 C++ 运行库 | `libPlagueIncAndroidNative.so`、`libc++_shared.so` | 修改主库，原样保留运行库 |
| Sentry | `libsentry.so`、`libsentry-android.so` | 解除依赖后删除 |
| AppLovin、Unity | `libapplovin-native-crash-reporter.so`、`libunitycoherencenative.so` | 删除 |
| APM、PGL、广告布局和预加载 | `libapminsighta.so`、`libapminsightb.so`、`libnms.so`、`libbuffer_pgl.so`、`libfile_lock_pgl.so`、`libpglarmor.so`、`libtt_ugen_layout.so` | 删除 |

仅匹配 `lib/arm64-v8a/` 下列出的文件。新增的未知 SO 和 assets 中的同名文件会保留，缺少游戏主库或 C++ 运行库则停止。

## 如何看报告

`summary.json` 列出输入摘要和计数，`details.json` 列出逐项结果。建议每次升级使用不同的 `--out` 目录，对比新增的缺失符号和入口。检查不依赖固定类数或指令偏移。

| 检查项 | 需要关注的内容 |
| --- | --- |
| `types`、`methods`、`fields` | 游戏直接引用的类型、签名、调用方式和基本可见性 |
| `inherited`、`callbacks` | 继承的第三方方法和直接实现的接口回调 |
| `resource_fields`、`resource_mismatches` | 原包资源字段、资源表 ID、可解析的数组和各索引对应的属性 |
| `remaining_sdk_edges`、`pending_calls` | 待处理的 SDK 和控制器引用。调用记录依次为调用类、方法、签名、目标类、方法、签名、调用种类 |
| `pending_manifest`、`absent_aar_components` | 清单引用但候选缺少的类，以及 AAR 声明但样本清单未登记的候选组件。需逐项决定去留 |
| `unbundled_views` | 原 XML 中不在候选依赖内的第三方控件。应结合实际加载路径核对，无需删除布局 |
| `platform_groups`、`unresolved_members` | API 32 未解析的类型分组及候选类内部未解析的成员 |

基础模式检查 DEX 和 API 32 的声明。`--extended` 增加资源映射、清单、XML 构造方法、服务提供者、平台和 AAR 核对。扩展模式应配合相同锁文件构建的依赖使用。原包内的 `META-INF/services/` 文件仍需保留。

- 退出码 `0` 表示所选静态检查通过，仍需查看报告中的待处理项。
- 退出码 `1` 表示发现不兼容项或执行失败。
- 追加 `--strict` 后，未处理的 SDK 引用、未解析的类型或成员、未覆盖的指令和已检查的清单差异会使检查返回 `2`。建议与 `--extended` 同用。命令行参数错误也会返回 `2`。

## 验证范围

测试输入使用同版的 9 个 DEX，分别搭配手动精简过的清单及 6 个库、原版清单及 13 个库。`verify.py` 使用原包做候选库兼容性检查，`strip_game.py` 才生成移除相关代码后的本地 DEX。下表先比较纯第三方依赖，再列出整合结果。

| 本地实测 | D8 基线 | R8 裁剪 |
| --- | ---: | ---: |
| 候选类 | 8,181 | 4,065 |
| DEX 数量 | 2 | 1 |
| 未压缩 DEX 字节 | 10,375,532 | 3,625,576 |
| 通过的直接类型 / 方法 / 字段 | 116 / 232 / 7 | 116 / 232 / 7 |
| 通过的继承方法 / 接口回调 | 14 / 39 | 14 / 39 |
| 资源 ID / 属性索引 / 数组 | 373 / 955 / 82 | 298 / 914 / 74 |

| 整合游戏主体后的本地结果 | D8 基线 | R8 裁剪 |
| --- | ---: | ---: |
| 游戏类 / 额外资源类 | 633 / 51 | 633 / 42 |
| 总类数 | 8,865 | 4,740 |
| DEX 数量 | 3 | 2 |
| 未压缩 DEX 字节 | 11,627,496 | 4,874,736 |

两组均移除了 22 个类并修改了 25 个类，保留 558 个 JNI 声明。原样本 9 个 DEX 共 60,328,580 字节。比例只反映 DEX 部分，不适用于整包。

样本有部分属性索引与 AAR 的 `R.txt` 排列不同。按原包数组和链接后的属性名核对，上表所列索引均指向预期属性。读取器仅支持部分直线型数组初始化代码和 DEX 035、037–040，无法穷举反射、JNI 回调、运行时加载、资源内联和各平台分支。

对输入 APK 的严格检查仍可能返回 `2`，其中清单差异由打包步骤处理。1.28.2 原版清单的 107 个类入口中移除 94 个，手动精简版的 30 个中移除 17 个。两者最终的 13 个入口均能在 Lite DEX 中找到。主库移除 10 个 Sentry 导入，覆盖 5 个函数中的 33 处调用，560 个 JNI 导出保持不变。

本地预览原样保留 2,017 个 res 文件和资源表。Morphe Patcher 2.9.1 实测保留全部 res 文件，重写了资源表，AAPT2 导出的资源 ID 和内容一致。Patcher 将两个 DEX 的版本头改为 037，其他字节与本地预览一致。

Google Billing 的日志代码仍引用 DataTransport 及编码依赖，尚未完成独立裁剪和真实网络验证。前一版精简包已获真机可用反馈。本轮合并清单及原生库清理后，已用缺少 assets 的样本验证补丁执行和打包，仍需在完整游戏上验证启动、存档、商店及年龄检查。
