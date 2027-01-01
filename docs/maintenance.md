# 构建与维护

常规构建见 [README](../README.md#构建)。仅修改游戏 smali 处理规则时，可复用同一原包和依赖配置生成的 `shrunk.zip`，直接执行最后两步。

```sh
python3 -m lite deps --shrink local/game.apk
python3 -m lite verify local/game.apk --candidate out/shrunk.zip --extended
python3 -m lite strip local/game.apk
python3 -m lite preview local/game.apk
```

- `deps --shrink` 生成 R8 依赖包。单独运行 `deps` 可生成 D8 基线 `candidate.zip`。
- `verify --extended` 将依赖、入口和资源检查写入 `out/reports/`。检查 R8 产物时显式指定 `--candidate out/shrunk.zip`，默认检查 D8 基线。
- `strip` 核对包名与版本后生成 `lite.zip` 和 `lite.json`，可单独处理缺少原生库的样本。
- `preview` 核验工具版本及输入摘要后打包。使用 `--out` 时与 `strip` 指定同一目录。

`verify` 报告中的 `pending_calls` 来自待裁剪的原包。检查成品时看 `lite.json` 的 `pending_game_calls` 和 `pending_game_types`，两者应为零。

## 维护位置

| 位置 | 职责 |
| --- | --- |
| [config](../config/) | 依赖版本、SHA-256 和 R8 保留规则 |
| [lite/analysis](../lite/analysis/) | 核对 DEX 引用、平台接口、资源映射和 APK 版本标记 |
| [lite/game](../lite/game/) | 游戏代码裁剪、离线回调、HUD 和 JNI 检查 |
| [ScenarioIcons.java](../lite/ScenarioIcons.java) | 剧本图标的本地解码和 Volley 加载，修改后需重新构建依赖包 |
| [preview.py](../lite/preview.py) | 目标版本、原包校验和 APK 打包 |
| [apk](../apk/) | 清单、文件清理和原生库处理 |

构建从 `META-INF/*.version` 读取可识别的版本，差异记录在 `lite.json` 的 `dependency_versions`。下载以锁文件为准。调整依赖后对比 D8 和 R8 的检查结果。

## 验证

```sh
python3 -m unittest -v
python3 -m tests.check_tools
```

横幅由 `Localization.setPremiumUpgradeBanner()` 隐藏。主栏由 `Hud.setMainBarUI()` 选择布局，`updateMainBar()` 按实际状态更新计数。

用完整原包比对 `resources.arsc` 和 `res/`。签名后实测冷启动、普通和解药模式主栏、游戏结算、存档读写、设置及帮助中心。检查剧本列表快速滚动、离线图标、下载和取消。
