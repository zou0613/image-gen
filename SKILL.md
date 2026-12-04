---
name: image-gen
description: 根据文字描述或用户选定的参考图生成图片。适用于文生图、多参考图创作或请求多个版本；实际输出张数取决于模型和接口。
---

# image-gen

**首次安装按 [安装指南](README.md) 执行；日常生图不重复安装教程。** 密钥从实际执行环境的 `EXTROCO_API_KEY` 读取，不打印、不扫描配置。客户端读不到已保存的密钥时先重新加载，不让用户重新申请。

1. **确定输入。** 提示词逐字传入，保留语言、空白和换行，不翻译、不润色、不拼接风格词。提示词与操作要求的边界不清楚时先问。只传用户明确选中的本地参考图，按原顺序传递；不扫描目录、不选替代图。用户明确选择图片用于生图，即同意把这些图发给 Extroco。不默认传既往对话、其他附件或元数据说明。
2. **选模型并运行脚本。** 先按下文选模型。在当前任务目录下，用 Python 运行本 Skill 的 `scripts/image_gen.py generate`。用 `--prompt` 传提示词，每张参考图单独传一个 `--reference`；通过独立参数传值，不把用户文本拼成 shell 命令。明确要透明底或控制可见水印时，按[透明背景](#透明背景)或[可见水印](#可见水印)传参。
3. **按总张数调用一次脚本。** 默认一张；用户明确要 N 张时传 `--count N`（1–10），不要再从外层并行调用脚本。脚本对每张图单独发一个 `n=1` 请求，最多同时 8 个；每个请求可能单独计费。每次都用同一提示词、模型和完整的参考图列表，不把参考图张数当作输出张数。任一请求失败时，收完已启动的这一批，保留成功图片，不启动下一批，也不自动重试。
4. **交付。** 默认保存到 Agent 当前任务目录下的 `outputs/`。用户指定位置时传 `--output-dir`，相对路径以当前任务目录为准。脚本在生图前创建缺少的目录并试写，失败就不发生成请求。标准输出 JSON 的顶层 `requested_size` 是用户传的 `--size`，未传时为 `null`；`images` 中每项的 `path`、`width`、`height`、`format` 对应已保存的文件。用实际路径和像素宽高交付，不把请求尺寸当成实测尺寸。`paths` 仍保留。失败时按标准错误或 JSON 的 `errors[].stage`、`message` 说明卡在哪一步。请求、响应、下载或保存阶段出错不等于未扣费。只交付已保存的图片，说明实际张数和未启动数，不重新执行整条命令。不转发签名下载链接、服务端原始响应或密钥。缺密钥时请用户在执行环境配置，不要发到对话里。

## 选模型

- 用户指定模型时传 `--model ID`；其次用已配置的 `EXTROCO_IMAGE_MODEL`。都没有时查当前账号的完整列表：`python3 scripts/check_models.py`。查得到 `gpt-image-2.6-sunburst` 就默认用它；查不到就把完整列表给用户，说明已知候选的差异，等用户选定，不按列表顺序自动换模型。查询失败也不猜 ID。直接调用 CLI 不带模型时，脚本也会查列表；需要用户选择时，不生图，返回 `selection_required: true`、`available_models`，退出码 2。
- 完整列表可能有聊天模型。遇到新的、可能能生图的 ID，先用完整 ID 查提供方或模型厂商的官方资料，对照当前已知候选的长处、限制和适用场景。厂商能力和 Extroco 实测分开说，查不到就标未知。不因看到新 ID 就选它、把它算成已支持，或擅自发计费测试。

| 模型 | 适合什么 | 需要注意 |
|---|---|---|
| `gpt-image-2.6-sunburst` | [OpenAI](https://openai.com/zh-Hans-CN/index/introducing-images-2-6/) 推荐用于讲究细节、文字排版、复杂构图和精细编辑的成图。 | Extroco 没做同题质量对比；不能保证 `size` 指定的像素。 |
| `gpt-image-2.6-flare` | 同一[官方说明](https://openai.com/zh-Hans-CN/index/introducing-images-2-6/)推荐它用于快速出草图、尝试构图。 | 复杂细节优先考虑 Sunburst；没有测出它在 Extroco 一定更快或更便宜。 |
| `doubao-seedream-5-5-261028` | 需要精确像素、用一张或多张图做参考，或要用参考图做透明素材时优先考虑。见[火山引擎文档](https://ark.volcengine.com/region:cn-beijing/docs/seedream-5-5.md)与下方 Extroco 实测。 | 不照搬原厂尺寸上限；脚本未提供拆层或 OCR。 |

## Extroco 模型实测

**Seedream 5.5（`doubao-seedream-5-5-261028`）：** 2026-12-04，同一账号的 generations 接口按 `2560x1440` 和 `1440x2560` 原尺寸出图；`4K`、`3840x2160` 被拒。透明贴纸的 PNG 样本有真实透明像素，透明配 JPEG 返回 400。同一贴纸提示词下，`watermark=true` 的样本有「AI生成」字样，`watermark=false` 的样本未见该水印；未检测不可见标记。JSON 参考图测过一张和两张，两图合成样本保留了指定的左右关系。显式 `url` 返回的链接在本机被公网检查拦下，`b64_json` 能直接取到图片字节。这些是样本结果，不是对每次生成的保证。

**GPT 文生图：** 2026-12-04，在同一账号的 `POST /v1/images/generations` 上，首轮参数测试中 `gpt-image-2.6-flare` 和 `gpt-image-2.6-sunburst` 各成功出图 50 次，随后分别做了双请求并发测试。两个模型在以下参数上的表现一致；这些结果不代表其他账号、平台或参考图编辑接口的能力。

| 用户要求 | 两个模型的实测表现 |
|---|---|
| 一次出多张 | 单次请求把 `n` 从 1 到 10 逐值测试，每次只返回 **1 张**。两个模型分别并发发出两个 `n=1` 请求时，各得到两张不同的图。8 路是脚本的并发上限，不是已测出的服务端上限。 |
| 指定比例或像素 | 同一句不含画幅要求的提示词，单改 `size`，两个模型各测 17 个值，都得到 **1536×1024**。把画幅写进提示词后，得到过 1:1、2:3、约 16:9、约 9:16 和 4:3。要求 1024×1024 时实际是 **1254×1254**：比例可引导，精确像素不能保证。样本均约 157 万像素，未证明这是硬上限。若原提示词未写画幅，可建议用户补充，不擅自改写。 |
| 指定画质或风格 | 单改 `quality` 的 18 次请求（含 `hd`、`high`、`max`）响应均标为 `low`；其他提示词下出现过 `medium`，不能保证用参数选中高清档。`vivid`、`natural` 和无效 `style` 值都返回 200，未证实风格字段生效。 |
| 要下载链接 | 显式传 `response_format=url` 时，两个模型都返回 `b64_json` 编码的 PNG，没有可用的 URL。交付脚本保存的本地图片。 |
| 透明背景 | 两个模型各测过这样的请求：提示词只描述红星，单独传 `background=transparent`，不传 `output_format`，均得到 **1536×1024 RGBA PNG**，四角 Alpha 为 0。只在提示词里写透明也测到过真透明；明确要求时优先用独立参数。GPT 的参考图编辑透明底未测。 |

## 画第一张图

已配好密钥时，从 Skill 目录运行。没有环境变量覆写的话，查得到 Sunburst 才出图；查不到时会列出全模型，等你选后再加 `--model ID`。安装验收只用查询脚本，不运行 `generate`。

```sh
python3 scripts/image_gen.py generate --prompt '白色背景上的一个蓝色陶瓷杯'
```

第二个示例假设已将选定的模型 ID 设为 `MODEL_ID`。仅在用户选了两张参考图、要两张结果时运行，把路径换成所选图片。Agent 从任务目录调用时，用脚本的绝对路径，结果仍保存到任务目录的 `outputs/`。

```sh
python3 scripts/image_gen.py generate --model "$MODEL_ID" \
  --prompt '保留杯子的外形和釉色，拍一张白底商品图' \
  --reference './正面.png' --reference './侧面.png' --count 2
```

## 透明背景

明确要可叠在别的底图上的素材时用 `--background transparent`，比如透明贴纸、图标或独立商品素材。仅说「背景干净」或要求白底、纯色背景、真实场景时不要加；省略时不发送 `background` 字段。不要为这个选项往 `--prompt` 里拼词。若用户要求同一块背景既保留又透明，先确认要哪一种。

- **无参考图：** `gpt-image-2.6-flare`、`gpt-image-2.6-sunburst` 和 `doubao-seedream-5-5-261028` 都能用 `--background transparent`。两种命令示例见[使用指南](README.md#生成透明背景图片)。
- **有参考图：** 透明底参数只对 Seedream 5.5 开放。若选到 GPT 又要用参考图和透明底，说明限制；经用户选定 Seedream 后显式传 `--model doubao-seedream-5-5-261028`，不自动换模型。Seedream 透明请求会额外发送 `output_format=png`，也只有它可选 `--background opaque`（不透明）或 `--background auto`（由模型决定）。其他模型不接受 `--background`。
- **交付：** `.png` 扩展名不代表透明。交付前用可用的图像工具检查原图 Alpha 是否有透明像素；没查到透明像素或无法验证时如实说明，不自动再生成。

## 可见水印

`doubao-seedream-5-5-261028` 默认发送 JSON `watermark: false`，关闭新图上由接口叠加的「AI生成」可见水印。用户明确要开启时才传 `--watermark true`；`--watermark false` 也可显式传入。可与透明背景同用，不改提示词，不擦除参考图上已有的标记。其他模型不发送 `watermark`，不为关水印擅自换模型。

## 接口参数与脚本保护值

| 模型与输入 | 请求方式 | `--size` |
|---|---|---|
| 任意模型，无参考图 | `POST /v1/images/generations`，JSON | 用户指定时传 `size` |
| `doubao-seedream-5-5-261028`，有参考图 | 同一 generations 接口、JSON 的 `image` 字段：一张用 data URI 字符串，多张用按 `--reference` 顺序排列的 data URI 数组，最多 10 张 | 用户指定时传 `size` |
| 其他模型，有参考图（含两个 GPT） | `POST /v1/images/edits`，multipart，最多 16 张 | 脚本不支持；不静默丢弃 |

- **响应载体：** 为保存到本地，脚本对 `gpt-image-2.6-flare`、`gpt-image-2.6-sunburst`、`doubao-seedream-5-5-261028` 默认请求 `response_format=b64_json`（含参考图）；其他 ID 不补默认值。所有路由都优先传用户显式给的 `--response-format`。请求值不保证服务端遵从；GPT 的 edits 路由未做同样的实测。若返回 URL，仍须通过脚本的公网 HTTPS 下载检查；被拒绝就报错，不绕过检查下载。
- **输入与输出：** `--count`（别名 `--n`）是输出总张数，与参考图数量无关。图片限 PNG、JPEG、WebP，单图最多 20 MiB；参考图合计最多 60 MiB，结果图另计 60 MiB。这些是脚本保护值，不是服务端承诺。参考图按原文件内容上传，可能含 EXIF 位置信息；如需去除，请选脱敏副本。

查账号可见的模型时，运行 `python3 scripts/check_models.py`（脚本路径相对于 Skill 目录）；加 `--model ID` 可精确检查某个 ID。它只请求模型列表，不生图；出现在列表里不代表支持参考图或某个具体参数。不知道模型名时先查，不要求用户猜。

安装或检查连接见 [README.md](README.md)。安装验收只确认生图模型可见，不消耗生图额度。
