# ComfyUI Prompt Format Converter

English | [简体中文](README.zh-CN.md)

ComfyUI custom nodes for converting prompt text between common anime image-generation formats.

This plugin focuses on practical prompt migration work:

- `SD` weight syntax
- `SD(anima)` artist prefix style with `@artist`
- `NAI3` brace weight syntax
- `NAI4` numeric `weight::tag::` syntax
- `NewBie` XML-style prompt structure
- standalone artist name / artist prefix conversion

The nodes are dependency-free and run in a standard ComfyUI install.

## Features

- Convert prompt formats between `SD`, `SD(anima)`, `NAI3`, `NAI4`, and `NewBie`
- Auto-detect prompt format before conversion
- Skip conversion when the input already matches the target format
- Convert artist prefixes automatically:
  - plain artist tags
  - `@artist`
  - `artist:artist`
- Convert standalone artist name lists with a dedicated node
- Scale explicit weights without changing the selected prompt format
- Escape literal parentheses such as `ask(askzy)` to `ask\(askzy\)`
- Warn when converting heavy weights to `NAI3` where deep nesting is required

## Included Nodes

### 1. Prompt Format Converter

Main prompt conversion node.

Inputs:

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

Outputs:

- `converted_prompt`
- `detected_source_format`
- `warnings`

### 2. Prompt Weight Scaler

Scales explicit weights while preserving the current format.

### 3. Artist Tag Formatter

Formats a raw list of artist names for a target format.

### 4. Artist Name Converter

Converts standalone artist name lists between:

- plain SD
- `@ - SD(anima)`
- `artist: - NAI`
- `NewBie <style>`

### 5. Artist Prefix Converter

Converts explicit artist prefixes inside a full prompt without changing weight syntax.

## Supported Conversion Rules

### Weight syntax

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

### Artist prefix rules

- `SD`
  - `wlop`
- `SD(anima)`
  - `@wlop`
- `NAI3 / NAI4`
  - `artist:wlop`
- `NewBie`
  - artists are placed in `<style>`

## Installation

### Option 1: Clone into `custom_nodes`

```bash
cd ComfyUI/custom_nodes
git clone <your-repo-url> prompt_format_converter
```

### Option 2: Manual copy

Copy this folder into:

```text
ComfyUI/custom_nodes/prompt_format_converter
```

Then restart ComfyUI.

## Example

Input:

```text
artist:wlop, 1.2::blue hair::, 1girl
```

Target format: `SD(anima)`

Output:

```text
@wlop, (blue hair:1.2), 1girl
```

## Notes

- `plain SD` artist tags cannot be auto-detected with perfect accuracy, because plain artist names are indistinguishable from ordinary tags.
- `NewBie` classification uses heuristic tag grouping. It is designed for practical conversion, not perfect semantic parsing.
- If a prompt already looks like the target format, the main converter returns it directly for performance.

## File Structure

```text
prompt_format_converter/
  __init__.py
  nodes.py
  README.md
  README.zh-CN.md
```

## License

No license file is included yet. Add one before publishing if you want other users to reuse the code under explicit terms.
