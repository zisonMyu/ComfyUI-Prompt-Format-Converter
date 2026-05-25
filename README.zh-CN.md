# ComfyUI Prompt Format Converter

[English](README.md) | 简体中文

这是一个用于 ComfyUI 的提示词格式转换节点集合，主要解决不同动漫生图生态之间的 prompt 迁移问题。

支持的目标包括：

- `SD`
- `SD(anima)`，使用 `@artist`
- `NAI3`
- `NAI4`
- `NewBie` XML 结构
- 独立画师名 / 画师前缀转换

插件无额外依赖，适合直接放入标准 ComfyUI 的 `custom_nodes` 目录使用。

## 功能

- 在 `SD`、`SD(anima)`、`NAI3`、`NAI4`、`NewBie` 之间转换 prompt
- 自动检测输入 prompt 格式
- 如果当前输入已经接近目标格式，则直接返回，避免重复转换
- 自动处理画师前缀：
  - 普通画师名
  - `@artist`
  - `artist:artist`
- 可选使用本地 Danbooru 画师 CSV 做精确画师识别
- 支持通过 OpenAI 兼容接口进行 AI 提示词生成/分类（OpenAI、OpenRouter）
- 提供独立的画师名转换节点
- 在保持当前格式的前提下缩放显式权重
- 自动转义普通括号，例如 `ask(askzy)` -> `ask\(askzy\)`
- 转换到 `NAI3` 时，对过高权重给出嵌套过深警告

## 包含的节点

### 1. Prompt Format Converter

主转换节点。

输入：

- `prompt`
- `source_format`
  - `Auto-detect`
  - `SD`
  - `SD(anima)`
  - `NAI3`
  - `NAI4`
- `target_format`
  - `SD`
  - `SD(anima)`
  - `NAI3`
  - `NAI4`
  - `NewBie`
- `escape_parentheses`
- `include_comments`
- `use_exact_artist_detection`
- `artist_csv_path`

输出：

- `converted_prompt`
- `detected_source_format`
- `warnings`

### 2. Prompt Weight Scaler

用于在不改变当前格式的情况下，对显式权重进行统一缩放。

### 3. Danbooru Artist CSV Manager

用于检查或下载精确画师识别所需的本地 CSV。

默认来源：

```text
https://huggingface.co/datasets/Laxhar/noob-wiki/resolve/main/danbooru_artist.csv
```

默认本地路径：

```text
data/danbooru_artist.csv
```

CSV 文件体积较大，默认不会提交到 git。用户可以在节点里选择 `download/update` 更新，也可以通过 `artist_csv_path` 指向自己的 CSV 文件。

### 4. AI Danbooru Prompt Generator (OpenAI/OpenRouter)

通过标准 OpenAI 兼容 `chat/completions` 接口，根据以下输入生成 Danbooru 顺序提示词：

- 用户需求描述
- 原始提示词（可选）
- 目标格式（`SD` / `NAI3` / `NAI4`）
- 自定义 tag 顺序模板

Provider 选项：

- `openai`
- `openrouter`

鉴权方式：

- 节点输入 `api_key`
- 或环境变量：
  - `OPENAI_API_KEY`
  - `OPENROUTER_API_KEY`

高级选项：

- `custom_base_url`：自定义 OpenAI 兼容网关
- `tag_order_template` 与 `general_tag_order`：自定义排序逻辑

### 5. Artist Tag Formatter

将原始画师名列表格式化为指定目标格式。

### 6. Artist Name Converter

用于独立画师名列表的转换，支持：

- `plain SD`
- `@ - SD(anima)`
- `artist: - NAI`
- `NewBie <style>`

### 7. Artist Prefix Converter

只修改整段 prompt 内的画师前缀，不改动权重语法。

## 支持的转换规则

### 权重语法

- `SD -> NAI3`
  - `(tag:1.05)` -> `{tag}`
  - `(tag:0.95)` -> `[tag]`
- `NAI3 -> SD`
  - `{tag}` -> `(tag:1.05)`
  - `[tag]` -> `(tag:0.9524)`
- `SD -> NAI4`
  - `(tag:1.2)` -> `1.2::tag::`
- `NAI4 -> SD`
  - `1.5::tag::` -> `(tag:1.5)`

### 画师前缀规则

- `SD`
  - `wlop`
- `SD(anima)`
  - `@wlop`
- `NAI3 / NAI4`
  - `artist:wlop`
- `NewBie`
  - 画师会写入 `<style>`

## 安装

### 方式 1：克隆到 `custom_nodes`

```bash
cd ComfyUI/custom_nodes
git clone <你的仓库地址> prompt_format_converter
```

### 方式 2：手动复制

将当前目录复制到：

```text
ComfyUI/custom_nodes/prompt_format_converter
```

然后重启 ComfyUI。

## 示例

输入：

```text
artist:wlop, 1.2::blue hair::, 1girl
```

目标格式：`SD(anima)`

输出：

```text
@wlop, (blue hair:1.2), 1girl
```

## 说明

- `plain SD` 画师名可以通过可选的 Danbooru 画师 CSV 做精确识别。没有 CSV 时，它和普通 tag 在文本层面仍然没有可靠边界。
- `NewBie` 转换使用启发式分类，目标是实用转换，不是严格语义解析。
- 如果输入文本检测后已经是目标格式，主转换节点会直接返回原文本，以减少不必要的正则处理。

## 目录结构

```text
prompt_format_converter/
  __init__.py
  nodes.py
  README.md
  README.zh-CN.md
  data/
    danbooru_artist.csv  # 可选本地文件，已被 git 忽略
```

## 许可证

MIT License，见 [LICENSE](LICENSE)。
