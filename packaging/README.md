# Windows 封装工作目录

按软件版本分别保存两项程序的封装源码、依赖和输出，目录及程序名称统一使用英文。

当前社区版为 **2.0.2-community**，工作目录为 `packaging/2.0.2/`，正式下载见 [GitHub Release](https://github.com/FIGHTFATE2023/Match_management/releases/tag/v2.0.2-community)。公开构建支持文件放在 [windows/](windows/README.md)，版本工作副本仍由 `.gitignore` 排除。使用 `python tools/build_community_release.py --prepare-only` 准备公开清单内的源码，再按版本目录说明构建和验证。源码与 EXE 的匹配以归档 SHA-256 为准，未提交改动不冒充已发布提交。

```text
packaging/
└── 2.0.1/
    ├── README.md
    ├── manifest.json
    ├── EventConfigurator/
    │   ├── source/        配置器及共享规则源码、公开演示文件
    │   ├── build/         预留构建中间文件
    │   └── dist/          预留 EventConfigurator.exe 发行文件
    └── EventRuntime/
        ├── source/        运行端、前端资源、共享规则及公开演示文件
        ├── vendor/        封装所需的 cloudflared.exe
        ├── build/         预留构建中间文件
        └── dist/          预留 EventRuntime.exe 发行文件
```

版本目录是本机封装工作副本，由 `.gitignore` 排除；此说明文件可以随源码上传。工作副本不包含当前赛事配置、草稿、比赛数据库、会话密钥、隧道账号配置或真实比赛导出记录。`examples/` 中明确允许公开的 AIA 配置及名单模板作为演示资源保留。

每个版本的 `manifest.json` 记录来源提交及文件校验值。后续源码变更不会自动修改已有版本的封装副本；需要更新时明确更新对应版本并重新校验。

`2.0.1` 目录作为历史封装副本保留，原始 AGPL 发行物不覆盖。新的社区版发行 ZIP 位于 `2.0.2/releases/`，直接运行入口分别在两项程序的 `dist/` 内。详细使用方法、源码快照与校验信息见对应版本目录内的说明。
