# AgentVeil / CloakBrowser Manager 插件仓库

开源社区与官方维护的 **AgentVeil / CloakBrowser Manager** 业务插件商店仓库。管理器客户端会直接读取本仓库的 `registry.json` 实现：

- 浏览、搜索、筛选与一键安装插件
- 自动对比版本号并执行 **SHA-256 校验后的 OTA 在线升级**
- 升级时保留用户的启用状态、MCP 暴露开关、项目绑定与本地运行统计

## 目录结构

```text
agentveil-plugins/
├── registry.json                 # 客户端拉取的插件索引（由脚本自动生成）
├── packages/                     # 确定性打包的 .avplugin 归档（含 SHA-256）
│   └── <id>-v<version>.avplugin
├── plugins/                      # 插件源码目录（提交 PR 投稿在此）
│   ├── community-cookie-sync/
│   │   └── manifest.json
│   ├── community-web-monitor/
│   │   └── manifest.json
│   ├── community-form-filler/
│   │   └── manifest.json
│   └── community-social-kit/
│       └── manifest.json
├── scripts/
│   └── build_registry.py         # 校验清单、生成确定性 .avplugin 与 registry.json
└── .github/workflows/
    └── build-registry.yml        # PR 自动校验，合入 main 自动构建索引
```

## 插件 `manifest.json` 核心字段

| 字段 | 说明 |
| --- | --- |
| `id` | 唯一标识，仅允许字母、数字、`.`、`-`、`_`（1~80 字符） |
| `name` | 展示名称 |
| `version` | 语义化版本号（如 `1.0.0`），升级版本时必须递增 |
| `runtime` | `declarative`（零依赖内置 CDP） / `python` / `node` |
| `plugin_type` | `workflow` / `suite` / `recording` / `script` / `sdk` |
| `category` | `login` / `scrape` / `automation` / `ops` / `devtools` / `other` |
| `menus` | 菜单槽位：`project_menu` / `global_menu` / `profile_action` |
| `inputs` | 动态表单参数定义（支持 `secret` / `secret_textarea` 自动脱敏） |
| `nodes` | 声明式节点（`goto`、`set_cookies`、`fill`、`click`、`wait_selector`、`assert_selector`、`extract`、`eval`、`sleep`、`checkpoint`） |
| `actions` | 多工具套装（`suite`）子工具数组，可分别控制是否暴露给 MCP |
| `mcp` | 默认 MCP 暴露配置（`exposed`、`tool_name`、`description`） |

## 投稿流程

1. Fork 本仓库，在 `plugins/<your-plugin-id>/` 下放入 `manifest.json`（及可选脚本文件）。
2. 本地运行校验与打包测试：
   ```bash
   python scripts/build_registry.py --check
   ```
3. 提交 Pull Request；GitHub Actions 会自动校验清单、路径安全性与打包完整性。
4. 合并到 `main` 分支后，CI 会自动更新 `packages/` 与 `registry.json`，所有客户端即可发现并一键安装/升级。

## 开源许可

本仓库默认使用 [MIT + NO CLAUDE License (MITNC-1.0)](./LICENSE)。各第三方插件作者在各自目录中可补充独立说明。
