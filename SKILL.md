---
name: audio-transcripe-md-docx-html
description: 在本机转写一份或多份录音，区分发言人，整理录音摘要和带时间的完整转录，交付 Markdown、Word 和可离线打开的单页 HTML。也用于核对起录时刻、修订发言人和从定稿重新导出。
license: MIT
---

# 录音转写

1. 确认主要语言和混用语言。以用户说明和可靠的音轨语言信息为依据。用 `scripts/transcribe_local.py --inspect` 查看音轨信息。如果仍无法确定语言，直接询问用户。选择模型及准备本地环境时读 [本地模型与运行环境](references/local-models.md)。
2. 用 `scripts/transcribe_local.py` 本地解码、识别和区分发言人。先复用 `~/.audio-transcribe/` 中已有依赖、权重和任务中间结果。首次缺依赖或模型时下载公开运行资源。音频、波形和声纹在本机处理，向对话模型提供纯文本转写结果。
3. 用 `scripts/align_turns.py` 生成 `turns.json` 和 Markdown 草稿。各段录音独立编号，归属不明时保留“发言人待核”。实际时刻以已确认的起录时刻加音频偏移计算。媒体字段确认为结束时刻时，先减去录音时长。用户需要实际时间而起点未明时，询问起录时刻和时区。校时和定稿格式见 [时间与记录对齐](references/alignment.md)。
4. 通读完整转录，按当次任务组织摘要。保留有用的问答、条件、结论和后续事项。摘要标题省略时间，转录每条保留时间、发言人和正文。重点复听专名、数字、重叠语音及录音尾部。定稿保留脚本生成的录音及记录 ID。
5. 从同一份 Markdown 定稿导出 Word 和 HTML。运行 `scripts/export_docx.py` 使用随技能附带的 Word 样式模板。运行 `node scripts/verify_html.mjs build` 生成单页 HTML，可用 `--theme teal` 和 `--theme-css` 选择配色。网页版支持在当前录音内统一改名、只改一条和选择已有发言人。
6. 比对三个成品的时间、发言人和正文。用 WPS 或 LibreOffice 逐页查看 Word，再用 `node scripts/verify_html.mjs check` 检查离线网页、桌面及窄屏交互。发现问题时修订定稿或样式，重新导出后验收。参见 [渲染与验收](references/rendering.md)。

运行命令与成品示例见 [README](README.md)。
