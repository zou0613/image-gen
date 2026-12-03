---
name: image-gen
description: 根据文字描述或参考图生成图片，支持多张参考图和多张输出。适用于用户想画图、按参考图创作或生成多个版本供挑选时。
---

# image-gen

**首次安装按 [安装指南](README.md) 执行；日常生图不重复安装教程。** 密钥从实际执行环境的 `EXTROCO_API_KEY` 读取，不打印、不扫描配置。客户端读不到已保存的密钥时先重新加载，不让用户重新申请。

1. **确定输入。** 提示词逐字传入，保留语言、空白和换行，不翻译、不润色、不拼接风格词。提示词与操作要求的边界不清楚时先问。只传用户明确选中的本地参考图，按原顺序传递；不扫描目录、不选替代图。用户明确选择图片用于生图，即同意把这些图发给 Extroco。不默认传既往对话、其他附件或元数据说明。
2. **运行生图脚本。** 在当前任务目录下，用 Python 运行本 Skill 的 `scripts/image_gen.py generate`。用 `--prompt` 传提示词，每张参考图单独传一个 `--reference`；通过独立参数传值，不把用户文本拼成 shell 命令。用 `--model` 或环境变量 `EXTROCO_IMAGE_MODEL` 指定模型。未指定时用安装验收返回的生图模型 ID；没有记录就运行 `scripts/check_models.py --check-image`，把查到的首个模型作为显式参数，不猜 ID。
3. **只发起一次请求。** 不指定张数时生成一张；用户明确要多张时用一次请求传入数量，不拆成多笔。参考图张数和输出张数是两个参数。模型不支持所需输入或数量时说明原因，不丢图、不换模型、不重发。超时或下载失败也不自动重试，重新生成可能再次扣费。
4. **交付。** 默认保存到任务工作目录下的 `outputs/`。使用脚本实际返回的本地路径展示或链接图片；少于请求数量时如实说明，不宣称全部成功。不转发签名下载链接、服务端原始响应或密钥。缺少 `EXTROCO_API_KEY` 时提示按安装指南配置环境变量，不要求用户把密钥发到对话里。

## 画第一张图

以下是从 Skill 目录运行的终端示例（sh/zsh/bash）。已配好密钥时，下面的命令会取安装验收返回的首个模型 ID，再用它画一张图，不需要参考文件。查模型不生图；只有 `generate` 可能计费，安装验收时不要执行它。

```sh
MODELS=$(python3 scripts/check_models.py --check-image) &&
  MODEL_ID=$(printf '%s\n' "$MODELS" | sed -n '1p') &&
  python3 scripts/image_gen.py generate --model "$MODEL_ID" --prompt '白色背景上的一个蓝色陶瓷杯'
```

第二个示例复用同一终端里的 `MODEL_ID`。仅在用户选了两张参考图、要两张结果时运行，把路径换成所选图片。Agent 从任务目录调用时，用脚本的绝对路径，结果仍保存到任务目录的 `outputs/`。

```sh
python3 scripts/image_gen.py generate --model "$MODEL_ID" \
  --prompt '保留杯子的外形和釉色，拍一张白底商品图' \
  --reference './正面.png' --reference './侧面.png' --count 2
```

## 接口参数与脚本保护值

- **接口参数：** `--count`（别名 `--n`）对应 `n`，指输出张数，不是参考图张数。不传参考图时走 `POST /v1/images/generations`；`--size`、`--quality`、`--style`、`--response-format` 分别对应 `size`、`quality`、`style`、`response_format`，只在用户指定时传。
- **参考图模式：** 传 `--reference` 时走 `POST /v1/images/edits`。本脚本暂不支持在此模式下传上述四个文生图选项，这不代表服务端一定不支持。上传的是原文件，可能包含 EXIF 位置信息；如需去除，请选脱敏副本。
- **脚本保护值（不是服务端规格）：** 参考图最多 16 张，输出 1–10 张。输入和输出均限 PNG、JPEG、WebP，单图最多 20 MiB；参考图合计最多 60 MiB，结果图另计 60 MiB。通过本地检查不保证模型接受该请求。

查账号可见的模型时，运行 `python3 scripts/check_models.py`（脚本路径相对于 Skill 目录）；加 `--model ID` 可精确检查某个 ID。它只请求模型列表，不生图；出现在列表里不代表支持参考图或某个具体参数。不知道模型名时先查，不要求用户猜。

安装或检查连接见 [README.md](README.md)。安装验收只确认生图模型可见，不消耗生图额度。
