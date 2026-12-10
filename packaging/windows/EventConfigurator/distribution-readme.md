# EventConfigurator 2.0.2-community 社区版 · Windows 64 位

完整解压文件夹，双击 `EventConfigurator.exe` 即可使用，无需安装 Python。请保留同目录的 `_internal/`，不能只复制 EXE。

1. 新建赛事，或通过「文件 → 导入配置」选择演示 JSON。
2. 在「导入参赛名单」中导入填写好的 Excel／CSV 名单。
3. 保存草稿，完成校验后导出正式 JSON，交给 EventRuntime 后台导入。

公开演示配置和名单模板位于 `_internal/examples/`。程序不会自动载入主项目中的赛事信息。

草稿与日志默认保存在 EXE 同目录的 `data/` 中，草稿为 `data/config/event.eventdraft`。如所在位置不可写，则使用 `%LOCALAPPDATA%/MatchManagement/Configurator/`。升级时保留数据目录，再替换程序文件；可通过 `EVENT_DATA_DIR` 环境变量指定其他数据目录。

启动异常请查看数据目录中的 `logs/configurator.log`。

项目社区版采用 MMCL-1.0 源码可用许可，禁止商用；分发或提供网络服务时须按同许可公开改进版对应源码，商用须事先取得作者书面授权，详见 `LICENSE` 和 `LICENSING.md`。历史 AGPL 授权不受追溯撤销。本次封装适配源码和构建配置在 `SourceCode.zip` 中，第三方组件信息在 `THIRD_PARTY_NOTICES.md` 与 `licenses/` 中。
