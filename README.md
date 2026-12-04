# image-gen

把提示词和你选定的参考图发给 Extroco，生成图片并保存到本地。可以直接运行 Python 命令行，也可以让支持执行本地命令的 Agent 按 [Skill 说明](SKILL.md) 调用同一脚本。

## 给收到仓库地址的 Agent：首次安装

需要 Git 和 Python 3（建议 3.8 或更新版本），不需要第三方 Python 包。只想用命令行？克隆到一个新的普通目录即可，然后跳到[检查密钥](#先查现有密钥不生图)。要让 Agent 发现这个 Skill，则按下面安装：

1. 查**当前客户端**的文档，找到它扫描的技能目录。只给某个项目用就选项目级目录；要跨项目用就选客户端支持的用户级目录。不要把另一个客户端的路径当成默认值。
2. 检查目标目录和客户端的技能列表。如果已经有 `image-gen`，先核对来源：同为 [zou0613/image-gen](https://github.com/zou0613/image-gen) 且包含下文所需脚本就复用；不同源或来源不明就停下，不覆盖，也不另装一份遮住它。
3. 确认没有同名项后，进入刚查到的技能目录，运行 `git clone https://github.com/zou0613/image-gen.git image-gen`。
4. 按客户端说明刷新技能列表或重开会话，确认列表中出现 `image-gen`，并能加载这份仓库的 [Skill 说明](SKILL.md)。如果没有，先核对扫描目录和安装范围；克隆成功不等于客户端已发现。

### 先查现有密钥，不生图

在实际运行生图脚本的环境里，从 Skill 目录执行：

```sh
python3 scripts/check_models.py --check-image
```

脚本只取 `EXTROCO_API_KEY`。不要打印它、列出全部环境变量或翻用户的配置文件找密钥。缺值时不联网；有值时只请求 `GET /v1/models`。按结果往下走：

| 检查结果 | 安装 Agent 怎么做 |
|---|---|
| 列出已支持的生图模型（退出码 0） | 复用这把密钥。若仅临时注入，按下文持久保存；已经持久配置则不用重写。安装验收只查可见性，生成时按下面的规则选模型。 |
| 当前进程缺密钥 | 如果用户已保存过，先重新加载或重启宿主；否则让用户提供已有密钥，没有再引导申请。 |
| 鉴权失败（401） | 核对是否复制完整；密钥已撤销或无效才引导重新申请。 |
| 密钥有效，但未查到已支持的生图模型 | 不能确认可生图。先检查密钥是否选了「生图专用」分组；只有语言模型不等于密钥无效。 |
| 权限不足（403）或列表为空 | 检查账号权限和分组，不自动换钥。 |
| 超时、服务异常或返回格式异常 | 保留原配置，稍后重查。 |

### 需要申请时，一次发完整路径

打开 [Extroco](https://extroco.com) → 左侧「API密钥」→ 右上角「创建API密钥」→ 选择「生图专用」分组并创建 → 回到「API密钥」列表点复制。用户卡住时再逐步带他操作。

### 验证后保存在用户自己的设备上

用户可把新密钥粘贴给自己的 Agent（优先使用对话中的隐藏输入；普通对话可能留存）。不要复述密钥、写进命令参数、项目或日志。宿主支持私密进程注入时，把候选值仅注入安装助手的 `EXTROCO_API_KEY`；不支持时，让用户在自己终端的隐藏提示处输入，不要把聊天内容拼成命令。

```sh
python3 scripts/setup_key.py            # 复用当前值；没有则隐藏输入
# 要输入另一把候选密钥，改用：python3 scripts/setup_key.py --new-key
```

助手先在线验证。若已有不同的用户级变量或持久值，说明替换也会影响其他使用 `EXTROCO_API_KEY` 的工具；**取得用户明确同意后**才使用 `--confirm-replace`。私密注入会遮住父进程的旧值，所以 Agent 必须在注入前判断是否需要征得同意。验证失败或不同意时保留旧配置。

macOS/Linux 助手把密钥存入仓库外的 `~/.config/extroco/image-gen.env`（明文，权限 `600`），只在 `.zshrc` 或 `.bashrc` 添加加载语句。可用 `--shell zsh` 或 `--shell bash` 指定；Bash 登录终端需加载 `.bashrc`。当前终端用 `source ~/.config/extroco/image-gen.env` 加载。Windows 用户先用同一检查脚本验证临时注入的值，再在系统「用户环境变量」中保存，替换前同样需要确认。

### 什么时候能说「可以直接画图了」

重开实际使用的 Agent 或让它重新加载持久配置，在**与生图相同的启动方式和环境映射下**再次运行 `python3 scripts/check_models.py --check-image`，不要临时传入候选密钥来代替验收。退出码为 0 才报告就绪。若只能验证另一个终端、无法在实际生图环境运行检查，就说「密钥已保存，客户端尚未验证」。离线 `image_gen.py check` 成功也不能替代这一步。查列表不验证余额、参考图能力或实际生成结果；安装时不用出测试图。

`--check-image` 识别 `gpt-image-2.6-flare`、`gpt-image-2.6-sunburst` 和 `doubao-seedream-5-5-261028`，只列出当前密钥可见的 ID。

## 安装后：生成与读取结果

验收通过后，按[文生图示例](SKILL.md#画第一张图)生成。没有 `--model` 或 `EXTROCO_IMAGE_MODEL` 覆写时，先查账号完整模型列表，有 `gpt-image-2.6-sunburst` 就用它；没有就输出 `available_models`、`selection_required: true`，退出码为 2，不出图、不自动换模型。选定后加 `--model ID`。需要先看完整列表可运行 `python3 scripts/check_models.py`，不用 `--check-image`。候选区别见[选模型](SKILL.md#选模型)。

默认一张；需要十张时，在同一条命令加 `--count 10`。脚本每张发一个可能单独计费的请求，先并行 8 个，全部成功后再发剩下 2 个。

图片默认放在运行命令的工作目录下的 `outputs/`，不是脚本的安装目录。可用 `--output-dir DIR` 指定位置，相对路径仍从当前工作目录算。生图前，脚本会创建缺少的目录，用临时文件测试写入和保存所需的硬链接，然后清理临时文件。测试失败时不发生成请求，也不会自动换目录。

已测三模型默认请求 `b64_json` 以便本地保存；显式 `--response-format url` 仍按原值提交，实际返回由服务端决定。下载检查不因指定 `url` 而放宽。

返回的 JSON 中，顶层 `requested_size` 记录请求值（如 `"1024x1024"`，未传则为 `null`）。每张已保存的图见 `images[]`：`path` 是本地路径，`width` 和 `height` 是实际像素数，`format` 为 `png`、`jpeg` 或 `webp`。不要从请求值推算成图尺寸。各模型的参考图接口、选项和实测限制见[参数说明](SKILL.md#接口参数与脚本保护值)。

### 生图失败时看哪里

- 提交前的错误写到标准错误，说明没有发出生图请求。例如密钥缺失、参考图读不到、输出目录无法写入。
- 批次失败时退出码为 1，标准输出仍保留成功图片和 `not_started`。`errors[]` 每项有从 1 开始的 `index`、`message` 和 `stage`：`preflight` 是该张图未提交，`request` 是请求或 HTTP 状态异常，`response` 是响应或图片无法解析，`download` 是取图失败，`save` 是本地保存失败。
- 除了提交前错误，不要把失败当成没有扣费。先看已保存的张数和失败阶段；脚本不会自动重试或重跑整批。

### 生成透明背景图片

做贴纸、图标或要叠在别的底图上的商品素材时，加 `--background transparent`。做白底商品图或带实际场景的插画时不用加。这个选项单独发送，不改写提示词。

**只有文字描述：** 从 Skill 目录运行下面的命令。也可以把模型换成 `gpt-image-2.6-flare`，这两个 GPT 模型只在不传 `--reference` 时开放此选项。

```sh
python3 scripts/image_gen.py generate --model gpt-image-2.6-sunburst \
  --prompt '一个居中的红色五角星' --background transparent
```

**有参考图：** 用 Seedream 5.5，换成你选定的图片。多图按顺序重复 `--reference`，最多 10 张。这个模型也能直接文生图，做透明底时脚本会补发 `output_format=png`。`--background auto` 和 `--background opaque` 仍只对 Seedream 开放。

```sh
python3 scripts/image_gen.py generate --model doubao-seedream-5-5-261028 \
  --prompt '保留杯子的外形和釉色，做成一张贴纸' --reference './杯子.png' \
  --size 1024x1024 --background transparent
```

要确认真透明，看原图的 Alpha 通道有没有透明像素。文件名以 `.png` 结尾不代表有透明底。

## 运行离线测试

在仓库根目录运行 `python3 -B -m unittest discover -s tests -v`。测试用模拟响应，不需要密钥，也不会发真实生图请求。[GitHub Actions](.github/workflows/tests.yml) 在推送 `main` 或提交拉取请求时运行同一套测试。
