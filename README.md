<div align="center">

# image-gen

[![MIT License](https://img.shields.io/badge/License-MIT-1F6FEB)](LICENSE) [![Python 3.8+](https://img.shields.io/badge/Python-3.8%2B-3776AB)](#快速开始) [![离线测试](https://github.com/zou0613/image-gen/actions/workflows/tests.yml/badge.svg?branch=main)](https://github.com/zou0613/image-gen/actions/workflows/tests.yml)

**给 Agent 和命令行用的生图工具。**

写一句描述就能出图，也可以带上你选好的参考图，一次生成多个版本。请求发给 [Extroco](https://extroco.com)，成图保存到本地。

[安装到 Agent](#安装到-agent) · [快速开始](#快速开始) · [配置密钥](#配置密钥) · [常用选项](#常用选项) · [透明背景](#生成透明背景图片)

</div>

## 安装到 Agent

把这句话发给 Agent 就行：

> 帮我安装 https://github.com/zou0613/image-gen。已有的就复用，缺密钥时打开输入框帮我配好。只查模型，不出测试图。

### DeepSeek Harness 快速安装

默认装到当前项目，只需要 Git 和 Python 3.8+，不用 Node、npm 或 pip。Agent 先看本会话的技能列表：已有 `image-gen`，确认是本仓库且文件齐全就复用；有同名但来源不同或不明就停，不覆盖，也不再装一份把它遮住。

没有同名项时，从任务目录运行下面这条命令。它找到项目根目录，浅克隆到 `.agents/skills/image-gen`，并输出安装路径。重复运行时，已有的同源完整克隆不会再下载。

```sh
(
  set -eu
  repo=https://github.com/zou0613/image-gen.git
  root=$(git rev-parse --show-toplevel 2>/dev/null || pwd -P)
  target="$root/.agents/skills/image-gen"
  if [ ! -e "$target" ] && [ ! -L "$target" ]; then
    mkdir -p "$(dirname "$target")"
    GIT_TERMINAL_PROMPT=0 git clone --depth 1 -- "$repo" "$target"
  elif [ -L "$target" ] || [ ! -d "$target/.git" ] ||
       [ "$(git -C "$target" config --local --get remote.origin.url)" != "$repo" ]; then
    printf '目标已有同名项，未覆盖：%s\n' "$target" >&2
    exit 1
  fi
  for file in SKILL.md README.md scripts/image_gen.py scripts/image_dimensions.py scripts/check_models.py scripts/setup_key.py; do
    if [ ! -f "$target/$file" ] || [ ! -r "$target/$file" ]; then
      printf '安装文件缺失或不可读：%s\n' "$target/$file" >&2
      exit 1
    fi
  done
  printf '%s\n' "$target"
)
```

要跨项目使用，把 `target` 改成 `"${DSH_AGENTS_HOME:-$HOME/.agents}/skills/image-gen"`。默认开启技能目录监听，下一步尝试加载 `image-gen` 即可，不必先重启。只有没加载到时，才核对会话的项目根目录和自定义扫描设置。以后从任务目录执行脚本的绝对路径，成图仍保存到任务目录。

### 其他 Agent

在目标项目里运行 [Skills 安装器](https://github.com/vercel-labs/skills#install-a-skill)，选择自己的客户端。先确认没有来源不明的同名 Skill；跨项目安装再加 `-g`。

```sh
npx skills add zou0613/image-gen --skill image-gen
```

没有 Node 也能装：用 DSH 小节里的 Git 命令，把 `target` 改为客户端实际扫描的技能目录下的 `image-gen`。不确定目录时再查该客户端文档。

**安装后由 Agent 验收：** 在实际执行生图的环境里[检查已有密钥](#先查现有密钥不生图)。已配置就复用；确实缺少时才[打开输入框代配](#由-agent-代配)。验收只查模型，不生图。

## 快速开始

需要 Git、Python 3.8 或更新版本，以及 Extroco 的生图密钥。不用安装第三方 Python 包。

**1. 克隆仓库，检查账号可用的生图模型。** 这一步不会出图。缺密钥就先去[配置密钥](#配置密钥)。

```sh
git clone --depth 1 https://github.com/zou0613/image-gen.git
cd image-gen
python3 scripts/check_models.py --check-image
```

**2. 看到可用模型后，生成第一张图。** 这条命令会发送生图请求，可能扣费。默认生成一张，放在当前工作目录的 `outputs/`。

```sh
python3 scripts/image_gen.py generate --prompt '白色背景上的一个蓝色陶瓷杯'
```

未用 `--model` 或 `EXTROCO_IMAGE_MODEL` 指定模型时，账号能看到 `gpt-image-2.6-sunburst` 才默认用它。否则脚本会列出模型并停止，等你用 `--model ID` 选定再生成。

## 配置密钥

### 先查现有密钥，不生图

从仓库或 Skill 目录执行下面这一条检查。当前环境有密钥就用它；没有时，先加载安装助手写入的配置，再查模型。能看到至少一个已支持模型且退出码为 `0`，就复用现有密钥，不重新保存。只有临时注入的值才需要[持久保存](#保存密钥)。

```sh
(
  set -e
  env_file="$HOME/.config/extroco/image-gen.env"
  if [ -z "${EXTROCO_API_KEY:-}" ] && [ -f "$env_file" ]; then
    . "$env_file"
  fi
  python3 scripts/check_models.py --check-image
)
```

没配密钥时不联网；配了只发一次 `GET /v1/models`。从任务目录执行时，把脚本换成绝对路径。在 DSH 的非交互 Bash 里，查模型和生图都要在同一次命令里加载所需配置。不要打印密钥、列出全部环境变量，也不要翻用户配置找密钥。

<details>
<summary>检查没有通过？</summary>

| 检查结果 | 怎么处理 |
| --- | --- |
| 缺少密钥 | 有现成的就[由 Agent 代配](#由-agent-代配)，没有再申请。 |
| 鉴权失败（401） | 先核对密钥是否复制完整，确认已撤销或无效再申请新的。 |
| 密钥有效，但没有已支持的生图模型 | 检查是否选了「生图专用」分组。只看到语言模型不等于密钥无效。 |
| 权限不足（403）或列表为空 | 查账号权限和分组，不自动换钥。 |
| 超时、服务异常或返回格式异常 | 保留原配置，稍后重查。 |

</details>

### 申请密钥

进 [Extroco](https://extroco.com) → 左侧「API密钥」→ 右上角「创建API密钥」→ 选择「生图专用」并创建 → 回到列表复制密钥。

### 由 Agent 代配

1. 确实缺密钥时，请用户在密钥输入框粘贴**现有的**生图密钥，没有才引导[申请](#申请密钥)。如果用户已贴进普通聊天，不复述、不让用户在聊天里重发，也不凭这件事要求换钥。聊天可能留存；可以用同一把仍有效的密钥在专用输入框完成配置。
2. **macOS 本机桌面**：Agent 告诉用户会弹出系统窗口，再运行下面的命令。用户只需在 3 分钟内粘贴密钥、点「验证并保存」。如果命令工具默认等待时间较短，Agent 用它的后台任务功能等待结果。客户端如果自带可私密注入的密钥框，优先用它，只把值传入安装助手进程的 `EXTROCO_API_KEY`，不加 `--dialog`。密钥不进命令文本、普通工具参数、仓库或日志。两种入口都没有时，先看能否由 Agent 启动不回显的交互提示，实在不行再给出[手动配置](#保存密钥)。

   ```sh
   python3 scripts/setup_key.py --dialog
   ```

3. 助手只查 `GET /v1/models`，验证通过才保存。替换已有密钥会影响其他读取 `EXTROCO_API_KEY` 的工具：先说明影响并取得明确同意，再用 `--confirm-replace`。私密注入会遮住父进程的旧值，须在注入前判断是否需要征得同意。验证失败、取消或未获同意，保留旧配置。
4. 由 Agent 在实际生图环境[加载并检查](#先查现有密钥不生图)保存后的配置，不用临时注入的候选值代替验收。如果只能在另一个终端验证，就说明「密钥已保存，客户端尚未验证」，不让用户反复重配。只查模型，不出测试图。若明确获准替换，且执行环境里还留着以前的值，应先更新客户端的来源，或在该 Skill 的同一次命令里显式加载新配置；不要在验收时查到旧值却报告成功。

### 保存密钥

macOS / Linux 自己配置时，可在交互式终端运行安装助手。它会复用当前进程中的密钥；没有时会提示粘贴，输入不回显。指定 `--new-key` 可重新输入候选密钥。

```sh
python3 scripts/setup_key.py
```

助手验证通过才保存。密钥以明文保存在仓库外的 `~/.config/extroco/image-gen.env`，文件权限为 `600`；`.zshrc` 或 `.bashrc` 只添加加载语句。可用 `--shell zsh` 或 `--shell bash` 指定；Bash 登录终端需要加载 `.bashrc`。当前终端可运行 `source ~/.config/extroco/image-gen.env`。Windows 先检查临时注入的值，再将 `EXTROCO_API_KEY` 保存到系统「用户环境变量」；替换已有值也要确认。

保存后，在实际生图环境重新加载并运行 `python3 scripts/check_models.py --check-image`。退出码为 `0` 才算验收通过。离线 `python3 scripts/image_gen.py check` 只看变量有没有设置；查模型也只验证可见性，不代表余额足够、支持参考图或一定能出图。

## 选模型

| Extroco 模型 ID | 什么时候用 |
| --- | --- |
| `gpt-image-2.6-sunburst` | 账号可见时的默认模型。原厂推荐给更讲究细节、排版和复杂构图的成图。 |
| `gpt-image-2.6-flare` | 原厂定位是快速打草稿、试构图。没有实测证明它在 Extroco 一定更快或更便宜。 |
| `doubao-seedream-5-5-261028` | 指定像素尺寸、多图参考，或带参考图做透明素材时优先考虑。 |

`--model ID` 优先于环境变量 `EXTROCO_IMAGE_MODEL`。两者都没设时，脚本查账号的完整模型列表。没有 Sunburst 就返回 `available_models` 和 `selection_required: true`，退出码为 `2`，不出图，也不自动换模型。`python3 scripts/check_models.py` 可单独查完整列表；加 `--check-image` 只列出上表中当前账号可见的模型。更多限制见 [Extroco 实测](SKILL.md#extroco-模型实测)。

## 常用选项

| 想做什么 | 怎么传 |
| --- | --- |
| 带参考图 | 每张传一个 `--reference 路径`，按选定顺序传。只上传你明确选中的图，原文件可能带 EXIF 信息。 |
| 生成多张 | `--count N`，范围 1–10，默认 1。每张单独发请求，最多同时 8 个，可能分别计费。 |
| 指定像素尺寸 | `--size 1024x1024`。返回尺寸由模型决定；带参考图时只对 Seedream 开放。 |
| 控制可见水印 | 仅 Seedream 5.5：默认关闭；`--watermark true` 开启。见 [Seedream 可见水印](#seedream-可见水印)。 |
| 改保存位置 | `--output-dir DIR`。相对路径以当前工作目录为准。 |
| 指定响应格式 | 三个已测模型默认请求 `b64_json`。显式 `--response-format url` 会原样提交，但服务端未必返回 URL，下载仍需通过公网 HTTPS 检查。 |

例如，`--count 10` 会先并行发 8 个请求，这批都成功后才发剩下 2 个。某批出错会收完已发的请求，保留成功图片，不启动下一批，也不自动重试。完整参数和参考图上限见 [Skill 参数说明](SKILL.md#接口参数与脚本保护值)。

### 生成透明背景图片

做贴纸、图标或要叠到其他底图上的商品素材时，加 `--background transparent`。白底商品图或有场景的插画不用加。这个选项单独发送，不改写提示词。

**只有文字描述**：从仓库目录运行，也可把模型换成 `gpt-image-2.6-flare`。这两个 GPT 模型都只在不带参考图时开放透明背景参数。

```sh
python3 scripts/image_gen.py generate --model gpt-image-2.6-sunburst \
  --prompt '一个居中的红色五角星' --background transparent
```

**有参考图**：用 Seedream 5.5，把路径换成你选中的图片。多图重复写 `--reference`，最多 10 张。

```sh
python3 scripts/image_gen.py generate --model doubao-seedream-5-5-261028 \
  --prompt '保留杯子的外形和釉色，做成一张贴纸' --reference './杯子.png' \
  --size 1024x1024 --background transparent
```

Seedream 也可以直接文生图。打开透明底时，脚本会给 Seedream 补上 `output_format=png`；`--background auto` 和 `--background opaque` 也只对它开放。判断成图是否真透明，看原图 Alpha 通道有没有透明像素，不能只看 `.png` 扩展名。

### Seedream 可见水印

用 Seedream 5.5 生新图时，脚本默认发送 `watermark: false`，关闭接口叠加的「AI生成」可见水印。不用额外传参数，透明背景也一样：

```sh
python3 scripts/image_gen.py generate --model doubao-seedream-5-5-261028 \
  --prompt '一个红色五角星贴纸' --background transparent
```

想加上可见水印就传 `--watermark true`；也可以用 `--watermark false` 显式关闭。这不会擦除已有图片上的水印，也不代表图片里没有不可见标记。其他模型不受影响。

## 找到成图和失败原因

默认目录是**当前工作目录的 `outputs/`**，不跟着 Skill 安装路径走。脚本会在发送生图请求前创建缺少的目录，用临时文件测试写入和保存所需的硬链接，再清理临时文件。测试失败就停止，不自动换目录。

返回的 JSON 里，`requested_size` 是请求值，没传时为 `null`。每张已保存的图在 `images[]` 中都有 `path`、实际像素宽高 `width` / `height`，以及 `format`（`png`、`jpeg` 或 `webp`）。交付时以实际尺寸为准。

提交前的错误写到标准错误。批次失败时退出码为 `1`，标准输出仍保留成功图片和 `not_started`。`errors[]` 有从 `1` 开始的图片序号 `index`、错误消息 `message` 和失败阶段 `stage`：

| 阶段 | 含义 |
| --- | --- |
| `preflight` | 该张还没提交。 |
| `request` | 请求或 HTTP 状态异常。 |
| `response` | 响应或图片无法解析。 |
| `download` | 图片下载失败。 |
| `save` | 本地保存失败。 |

除确认未提交的错误外，失败不等于没扣费。先看已保存的张数和失败阶段，不要直接重跑整批。

## 离线测试

```sh
python3 -B -m unittest discover -s tests -v
```

在仓库根目录执行。测试用模拟响应，不需要密钥，不会发真实生图请求。[GitHub Actions](.github/workflows/tests.yml) 在推送 `main` 或提交拉取请求时运行同一套测试。

## 许可证

本仓库的代码和文档采用 [MIT License](LICENSE)。这份许可证不替代 Extroco 的服务条款，也不对生成图片另行授权。
