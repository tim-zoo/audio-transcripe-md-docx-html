# audio-transcripe-md-docx-html

将本地录音整理成摘要和带发言人、时间的完整转录。Markdown 是审订稿，Word 读取参考文档的样式，单页 HTML 内嵌界面、主题和记录，可以双击离线阅读。

## 安装

```bash
npx skills add tim-zoo/audio-transcripe-md-docx-html --skill audio-transcripe-md-docx-html
```

## 运行依赖

- **本地转写**需要 Python 3.11+ 和 `uv`。缺依赖时脚本在 `~/.audio-transcribe/venv` 准备 Python 3.12 环境。模型、相对时间转写和发言人缓存分别保存在 `models/` 和 `jobs/`。也可用 `--runtime-python` 选择已有环境。
- **导出**需要 Pandoc。可设置 `PANDOC` 或传入 `--pandoc` 来指定可执行文件。HTML 构建另需 Node.js 22.12+ 和 pnpm，依赖版本由锁文件固定，构建缓存保存在 `~/.audio-transcribe/web/`。
- **视觉验收**需要 WPS 或 LibreOffice，以及 Playwright Chromium。浏览器尚未安装时运行 `node "$skill/scripts/verify_html.mjs" install-browser`，也可用 `PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH` 指定已有 Chromium。

## 调用

在对话中使用 `$audio-transcripe-md-docx-html`，提供一份或多份本地录音。示例请求可以写成“用 $audio-transcripe-md-docx-html 转写这两段中文录音。第一段 14:20 起录，第二段 14:32 起录，时区为 Asia/Shanghai。交付摘要、全文和青绿主题网页。”

以下命令在录音所在目录运行。将 `skill` 指向实际安装目录。示例假定已确认主要语言和起录时刻。

```bash
skill="$HOME/.codex/skills/audio-transcripe-md-docx-html"
python3 "$skill/scripts/transcribe_local.py" --inspect '录音一.m4a' '录音二.m4a'
python3 "$skill/scripts/transcribe_local.py" --language zh --also-language en \
  --output raw.json '录音一.m4a' '录音二.m4a'
python3 "$skill/scripts/align_turns.py" raw.json --absolute --timezone Asia/Shanghai \
  --start '1=2026-01-02T14:20:00' --start '2=2026-01-02T14:32:00' \
  --out turns.json --markdown '录音摘要和转录文本.md'
```

在 Markdown 中填写摘要，复听并修订发言人和正文，保留 HTML 注释标记。审订后执行以下命令。

```bash
python3 "$skill/scripts/export_docx.py" '录音摘要和转录文本.md'
node "$skill/scripts/verify_html.mjs" build '录音摘要和转录文本.md' --theme teal
node "$skill/scripts/verify_html.mjs" check '录音摘要和转录文本.html' --offline
```

`raw.json` 是本地识别和分段清单，`turns.json` 是带稳定 ID 和时钟信息的记录。Markdown 草稿保存到指定路径。Word 默认写入 Markdown 所在目录，文件名为 `{日期}_录音摘要和转录文本.docx`。HTML 默认同目录同名，可分别通过 `--output` 指定位置。浏览器中的改名保存在当前浏览器，修改定稿后重新导出即可同步到三种成品。

## 成品示例

两份录音各选一组问答作脱敏改写。示例使用相对时间，三种成品来自同一份 Markdown。

- [Markdown 示例](examples/录音摘要和转录文本示例.md)
- [Word 示例](examples/录音摘要和转录文本示例.docx)
- [离线 HTML 示例](examples/录音摘要和转录文本示例.html)

## 参考

- [本地模型、缓存和语言选择](references/local-models.md)
- [时间对齐、修订及校时](references/alignment.md)
- [Word 和离线网页验收](references/rendering.md)

## 许可证

项目采用 [MIT 许可证](LICENSE)。[第三方声明](THIRD_PARTY_NOTICES.txt) 适用于复用的界面组件和样式。单页 HTML 在文件源码中附带相关许可声明。
