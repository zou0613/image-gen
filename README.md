# image-gen

把提示词和你选定的参考图发给 Extroco，生成图片并保存到本地。人可以直接用 Python 命令行；Agent 可以读取 [Skill 说明](SKILL.md)，再用同一脚本或 stdio MCP 工具 `image_gen`。只想在终端生图，不用安装 DSH 或配置 MCP。

## 安装与离线检查

需要 Git 和 Python 3（建议 3.8 或更新版本）；不用装第三方 Python 包。先检查宿主的 Skill 目录、会话技能列表里是否已有 `image-gen`，核对来源是否为 [zou0613/image-gen](https://github.com/zou0613/image-gen)。**遇到同名副本就停下，不覆盖，也不要再装一份来遮住它。** 如果只想试 CLI，可克隆到一个新的普通目录。

DSH 默认会扫描项目根目录下的 `.agents/skills/`。在需要使用这个 Skill 的项目根目录执行以下命令（其他 Agent 换成其文档指定的技能目录）：

```sh
mkdir -p .agents/skills &&
  test ! -e .agents/skills/image-gen && test ! -L .agents/skills/image-gen &&
  git clone https://github.com/zou0613/image-gen.git .agents/skills/image-gen
```

在克隆的 `image-gen` 目录里运行：

```sh
python3 scripts/image_gen.py --help
python3 scripts/image_gen.py check
```

`check` 是本地配置检查，不联网、不生图，也不能证明余额充足或模型可用。看返回的 `api_key_configured` 和 `model_configured`：`false` 表示对应环境变量未设置，不是远端鉴权失败。不要靠生成一张图来验收安装。

## 密钥与模型

脚本只从运行时环境变量 `EXTROCO_API_KEY` 取密钥。由用户在自己的终端输入，或由启动器注入；**不发到聊天，不写进命令参数、配置、`.env`、凭据库、仓库或日志。** 例如在自己的交互式 Bash 中运行下面这行，再按提示输入密钥并回车，输入不回显：

```bash
set +x; IFS= read -r -s -p 'Extroco API key: ' EXTROCO_API_KEY && export EXTROCO_API_KEY; printf '\n'
```

在同一个 shell 再运行 `check`。用完可执行 `unset EXTROCO_API_KEY`。模型 ID 请以自己 Extroco 账号当前可用、且支持所需输入的模型为准，用 `--model` 指定，或在当前 shell 执行 `export EXTROCO_IMAGE_MODEL='账号可用的模型ID'`（先替换示例值）。`--model` 优先；两者都不提供就不会发起请求。

## 在 DeepSeek Harness 中接入 MCP（可选）

以下字段按 DSH `0.2.2-rc.5` 随附的 `dsh-mcp-manager`、`dsh-mcp-client` 和 `dsh-credentials-local` 文档核对。**只有用户明确要安装 MCP 时才修改设置**；Skill 可以单独使用。

1. **先注入密钥，再启动 DSH Host。** macOS 从 Dock/Finder 打开的应用一般不会继承当前终端的 `export`。应完全退出旧 Host，从已经注入变量的环境启动实际 Host 进程；只刷新网页、重开会话或在 Agent 的临时 shell 里 `export` 无效。
2. 在 DSH 设置的 MCP 服务器列表中新增一项，不替换已有列表。按下表填写；Python 路径可以用 `command -v python3` 核对。已有同名服务时先核实来源，不覆盖。

   | 字段 | 值 |
   |---|---|
   | 服务器名 | `extroco` |
   | 传输 | `stdio` |
   | 命令 | Python 3 可执行文件的绝对路径 |
   | 参数 | 两个独立参数：`/绝对路径/image-gen/scripts/image_gen.py`、`mcp` |
   | 环境变量 | 名称 `EXTROCO_API_KEY`，值原样填 **`${credential:EXTROCO_API_KEY}`** |

   DSH 会清理 stdio 子进程继承的敏感变量，所以不能省略这个映射。设置里的 MCP 管理器会自动展开引用；若自行使用底层 `dsh-mcp-client` 配置，须设置 `expandTemplates: true`。不要填 `$EXTROCO_API_KEY`、`${env:EXTROCO_API_KEY}` 或实际密钥。

   生图耗时可能超过 MCP 默认的 60 秒。管理器支持按服务器设置 `toolCallTimeoutMs`，例如 `300000`（5 分钟）；这不是启动超时 `startupTimeoutMs`。调用超时不能证明服务端未扣费，不要自动重试。

   **保证来源只有 Host 环境：** 此版本的 `${credential:…}` 并非环境专用语法；默认提供器按「凭据库 → Host 启动环境 → 项目 `.env` → DSH 的 `.env`」查找。不要在这些文件或凭据库保存同名项。如果无法确认来源，别启用这项连接，改用上面的 CLI。
3. 在新会话检查工具列表是否有 `mcp__extroco__image_gen`，无需实际调用。缺工具时先核对 Host 启动环境和两个绝对路径；看到工具仅说明本地服务已注册，不代表远端模型可用。

**给代装的 Agent：** 安装验收到 `check` 或 MCP 工具发现为止，不索取密钥，不调用付费接口。实际使用见 [Skill 说明](SKILL.md)。
