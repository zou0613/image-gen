<div align="center">

# image-gen

[![MIT License](https://img.shields.io/badge/License-MIT-1F6FEB)](LICENSE) [![Python 3.8+](https://img.shields.io/badge/Python-3.8%2B-3776AB)](#快速开始) [![离线测试](https://github.com/zou0613/image-gen/actions/workflows/tests.yml/badge.svg?branch=main)](https://github.com/zou0613/image-gen/actions/workflows/tests.yml)

**给 Agent 和命令行用的生图工具。**

写一句描述就能出图，也可以带上你选好的参考图，一次生成多个版本。请求发给 [Extroco](https://extroco.com)，成图保存到本地。

[快速开始](#快速开始) · [安装到 Agent](#安装到-agent) · [配置密钥](#配置密钥) · [常用选项](#常用选项) · [透明背景](#生成透明背景图片)

</div>

## 快速开始

需要 Git、Python 3.8 或更新版本，以及 Extroco 的生图密钥。不用安装第三方 Python 包。

**1. 克隆仓库，检查账号可用的生图模型。** 这一步不会出图。缺密钥就先去[配置密钥](#配置密钥)。

```sh
git clone https://github.com/zou0613/image-gen.git
cd image-gen
python3 scripts/check_models.py --check-image
```

**2. 看到可用模型后，生成第一张图。** 这条命令会发送生图请求，可能扣费。默认生成一张，放在当前工作目录的 `outputs/`。

```sh
python3 scripts/image_gen.py generate --prompt '白色背景上的一个蓝色陶瓷杯'
```

未用 `--model` 或 `EXTROCO_IMAGE_MODEL` 指定模型时，账号能看到 `gpt-image-2.6-sunburst` 才默认用它。否则脚本会列出模型并停止，等你用 `--model ID` 选定再生成。

## 安装到 Agent

可以把仓库地址发给 Agent，或自己按下面几步安装。客户端需要支持读取 [Skill 说明](SKILL.md) 和执行本地命令。

1. **找对目录。** 查当前客户端文档，确认它扫描哪个技能目录。只给一个项目用就选项目级目录，跨项目用就选它支持的用户级目录。
2. **查重，再克隆。** 先看目标目录和客户端技能列表。已有同名 Skill，且来源是 [zou0613/image-gen](https://github.com/zou0613/image-gen)、脚本齐全，就复用。若来源不同或不明，停下，不覆盖也不另装一份遮住它。没有同名项时，在技能目录下执行 `git clone https://github.com/zou0613/image-gen.git image-gen`。
3. **确认客户端能加载。** 按客户端说明刷新技能列表或重开会话，确认列表里出现 `image-gen`，且能加载这份 [Skill 说明](SKILL.md)。若没有，先核对扫描目录和安装范围。
4. **在真正执行生图命令的环境里验收。** 按下方[密钥检查](#先查现有密钥不生图)操作，只查模型，不出测试图。日常调用时，从 Agent 的任务目录用脚本的绝对路径执行；相对参考图路径和默认输出目录都以任务目录为准。

## 配置密钥

### 先查现有密钥，不生图

在实际执行生图命令的环境里，从仓库目录运行：

```sh
python3 scripts/check_models.py --check-image
```

命令只读取 `EXTROCO_API_KEY`。缺值时不联网，有值时只查 `GET /v1/models`。列出至少一个已支持的模型且退出码为 `0`，就可以复用现有密钥。已持久配置的不用重存；只在当前进程临时设置的，见下方[保存密钥](#保存密钥)。不要打印密钥、列出全部环境变量，也不要翻用户配置找密钥。

<details>
<summary>检查没有通过？</summary>

| 检查结果 | 怎么处理 |
| --- | --- |
| 当前进程缺密钥 | 已保存过就先重新加载配置或重启客户端。有现成密钥就用它，没有再申请。 |
| 鉴权失败（401） | 先核对密钥是否复制完整，确认已撤销或无效再申请新的。 |
| 密钥有效，但没有已支持的生图模型 | 检查是否选了「生图专用」分组。只看到语言模型不等于密钥无效。 |
| 权限不足（403）或列表为空 | 查账号权限和分组，不自动换钥。 |
| 超时、服务异常或返回格式异常 | 保留原配置，稍后重查。 |

</details>

### 申请密钥

进 [Extroco](https://extroco.com) → 左侧「API密钥」→ 右上角「创建API密钥」→ 选择「生图专用」并创建 → 回到列表复制密钥。

### 保存密钥

macOS / Linux 可以在自己的终端运行安装助手。它会复用当前进程中的密钥；如果没有，会通过不回显的提示接收。指定 `--new-key` 可重新输入候选密钥。

```sh
python3 scripts/setup_key.py
```

助手验证通过才保存。密钥以明文保存在仓库外的 `~/.config/extroco/image-gen.env`，文件权限为 `600`；`.zshrc` 或 `.bashrc` 只添加加载语句。可用 `--shell zsh` 或 `--shell bash` 指定；Bash 登录终端需要加载 `.bashrc`。当前终端可运行 `source ~/.config/extroco/image-gen.env`。Windows 先检查临时注入的值，再将 `EXTROCO_API_KEY` 保存到系统「用户环境变量」。

<details>
<summary>由 Agent 代配置，或需要更换已有密钥</summary>

优先使用隐藏输入。客户端支持私密进程注入时，只把候选值注入安装助手的 `EXTROCO_API_KEY`；否则让用户在自己的交互式终端输入。不要把聊天里的密钥拼进命令、写进仓库或日志，也不要复述它。普通聊天可能留存。

替换已有密钥会影响其他读取 `EXTROCO_API_KEY` 的工具。先说明影响并取得用户明确同意，再加 `--confirm-replace`（Windows 手动替换也要确认）。私密注入会遮住父进程的旧值，须在注入前判断是否需要征得同意。未通过验证或未获同意，保留旧配置。

</details>

保存后，重新加载或重开实际用来生图的客户端，再跑一次 `python3 scripts/check_models.py --check-image`。退出码为 `0` 才算验收通过，不要临时注入候选值来代替验收。如果只能在另一个终端验证，就如实说明「密钥已保存，客户端尚未验证」。离线 `python3 scripts/image_gen.py check` 只看变量有没有设置；查模型也只验证可见性，不代表余额足够、支持参考图或一定能出图。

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
