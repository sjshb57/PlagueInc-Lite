# PlagueInc-Lite

为 Android 版 Plague Inc. 构建第三方依赖 DEX，并检查现有游戏代码能否继续调用这些依赖。目标是在更新游戏时复用同一套构建和检查流程，保留原包的 `res/`、`resources.arsc`、资源类和 `assets/`。

**当前可生成 arm64 未签名测试包。** 工具只读本地 APK，不运行游戏，不上传样本。仓库不包含游戏字节码或原生库。当前测试包使用整组 DEX 替换，最终发布方式留待实机验证后决定。

## 本地构建

需要 Python 3.10+、Java 21 和 curl。已在 Linux、Python 3.12、OpenJDK 21 上测试。首次运行从 Google Maven、Maven Central 和 Android SDK 仓库下载依赖，校验 SHA-256 后缓存在 `cache/`。可将可信的单 APK 放在忽略的 `local/` 目录中，无需提供 assets。

```sh
python3 -m unittest -v
python3 build.py
python3 verify.py local/game.apk --extended --out results/d8

python3 build.py --shrink local/game.apk
python3 verify.py local/game.apk --candidate cache/shrunk.zip --extended --out results/r8
python3 strip_game.py local/game.apk
python3 preview.py local/game.apk
```

- `cache/candidate.zip` 为 D8 基线。构建不需要 APK，最低 API 为 32。
- `cache/shrunk.zip` 为 R8 实验结果。只从 APK 提取静态依赖关系，生成保留规则，编译输入仍来自锁文件。使用 API 36 和可选 Apache HTTP 库作为编译参考，最低 API 仍为 32。
- `modules.lock` 固定运行依赖和编译器版本，`classpath.lock` 中的注解库仅供 R8 编译。候选版本不一定与原包完全一致。每个 AAR 提取 `classes.jar` 和 `libs/*.jar`，R8 另读取 AAR 使用方规则。构建结果只保存根目录 DEX。
- `shrink.pro` 关闭重命名和优化，保留系统入口、布局构造方法和部分动态加载类。原包的 R 类仅按类名声明为外部依赖，不生成替代实现，不把未链接的 AAR 资源索引写入 DEX。

## 游戏主体剥离

`strip_game.py` 默认使用 `cache/shrunk.zip`，可用 `--candidate cache/candidate.zip` 对照 D8 基线。初次执行会另下载 `tools.lock` 固定的 smali、baksmali 和相关依赖。脚本按源 DEX 选择游戏类和依赖需要的 R 类，临时反汇编，执行 `game_rules.py`，再单线程组装和复查。所有临时操作均在缓存目录完成。

- 恢复应用初始化、Activity 跳转和请求码，保留空 Intent 检查。游戏日志改用系统日志。
- 删除广告、视频广告、同意管理、统计与崩溃上报的控制器及相关引用。移除广告专用设置入口，保留隐私政策、年龄检查和正常购买路径。
- 基因菜单使用原有锁定提示。解药试用在需要广告时显示不可用提示。疫情模式隐藏广告按钮并保留购买按钮，不触发奖励或广告失败后继续游戏的回调。
- 任务提交沿用原 UID。保留供原生层查找的统计入口签名，移除发送逻辑和已识别的 Java 到原生统计调用。

成功后，`cache/lite.zip` 的首个 DEX 包含游戏代码和原有资源映射，其余 DEX 来自候选依赖。`cache/lite.json` 记录输入输出校验值、类数、未处理的清单差异和平台依赖。运行失败时不要使用缓存中上一次生成的文件。产物含本地游戏代码，请勿提交。GitHub Actions 只运行单元测试、D8 基线和独立原生补丁构建。

更新游戏时，先重新生成对应版本的候选库并运行扩展检查，再执行剥离。脚本遇到不识别的调用结构、残留 SDK 类型、资源映射变化、JNI 声明变化或关键调用丢失会停止。优先复核报错方法及其调用者。不要将缓存中的旧 DEX 用于新版本。

## 测试包与原生补丁

`python3 preview.py local/game.apk` 校验源 APK 和 `cache/lite.zip` 是否与 `cache/lite.json` 一致，更新清单和主库，生成 `cache/lite-unsigned.apk`。原包已有的签名会失效并被移除。使用完整单 APK 构建时保留原有 assets。样本缺少 assets 时，须先补回同版本的完整 assets，再对齐、签名和测试。请提前备份存档，不同签名无法直接覆盖安装。

- 清单按名称移除 WorkManager、Room 和 Chartboost 的失效入口，保留其他启动项。恢复 Billing 权限、商店查询、版本信息和 4 个非导出 Activity。Play Core 主题 ID 取自原资源表。未登记 DataTransport 后台组件。
- 主库按 ELF 符号和 PLT 重定位识别日志、错误报告函数，跳过 Sentry 上报，保留系统日志、解锁和清理。移除 `DT_NEEDED`，将相关重定位标记为 `R_AARCH64_NONE`，清除对应导入名称并保留符号表索引。包内不需要 `libsentry.so`。
- 目前支持 1.28.2 的 arm64 单 APK。缺少所需的 ELF 节、调用模式发生变化或清单仍有找不到的入口时停止。不要在不匹配的版本上复用生成的 SO。

只构建 Morphe 补丁可运行 `python3 preview.py --mpp`，输出 `cache/PlagueInc-Native-Sentry.mpp`。此补丁基于 Patcher 2.9.1，只处理原生 Sentry，供已替换 Lite DEX、仍使用原始主库的包使用。补丁与本地打包复用同一份 Kotlin 实现。整合包已包含该修改，无需重复应用。源码位于 `morphe/patches/`，使用 `preview.lock` 固定编译工具版本。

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

当前样本为修改过清单的 1.28.2 单 APK。`verify.py` 使用原包做候选库兼容性检查，`strip_game.py` 才生成移除相关代码后的本地 DEX。下表先比较纯第三方依赖，再列出整合结果。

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

对输入 APK 的严格检查仍返回 `2`，其中清单差异由后续打包步骤处理。当前样本打包后移除 17 个失效入口，保留或补回的 17 个入口均能在新 DEX 中找到。主库移除 10 个 Sentry 导入，覆盖 5 个函数中的 33 处调用，560 个 JNI 导出保持不变。两千余个 res 文件及资源表内容不变。

Google Billing 的日志代码仍引用 DataTransport 及编码依赖。尚未完成这部分的独立裁剪和真实网络验证。缺少完整 assets，未做真机启动、存档、购买或年龄检查验证。
