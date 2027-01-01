# PlagueInc-Lite

项目处于稳定维护阶段，支持 **Plague Inc. 1.28.3（185279581）arm64 单 APK** 的本地精简。

## 构建

准备 Python 3.10+、JDK 21、curl 和完整原版 APK，在仓库根目录运行以下命令。

```sh
python3 -m lite build local/game.apk
```

首次构建会下载并校验工具和依赖，缓存在 `cache/`。输出为 `out/lite-unsigned.apk`，签名后安装。更换签名前请备份存档。缺少 `res/` 或游戏素材的样本仅适合构建验证。

## 默认处理

- 移除广告、统计、崩溃上报、Google Play 服务和 Billing，隐藏升级横幅、Google 登录和恢复入口。
- 关闭启动公告请求和任务成绩上传，不再获取全球成绩百分位。保留自定义剧本浏览、下载及帮助中心反馈。
- 使用 R8 裁剪依赖，保留类名，清除 DEX 行号和未使用的游戏资源常量。
- 清理清单和 SDK 文件，解除游戏主库对 Sentry 的依赖。删除根目录 `com/`、`google/`、`okhttp3/` 和广告目录 `assets/ad-viewer/`、`assets/audience_network/`。
- 保留 `resources.arsc`、`res/` 和其他游戏素材的原始内容，资源表不压缩，资源 XML 不重编。

Google 登录、云存档、在线成就、排行榜、购买和恢复购买不可用。Play 年龄信号走游戏原有的服务不可用分支。本地 `PurchaseManager.isPremium()` 固定返回 `true`，不生成交易记录或广告奖励。

请勿公开上传 APK 或游戏文件。分步构建与检查见[维护说明](docs/maintenance.md)。
