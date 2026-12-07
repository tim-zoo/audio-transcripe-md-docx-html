# 渲染与验收

## Word

`export_docx.py` 通过 Pandoc 的 `--reference-doc` 应用 `assets/custom-reference.docx`。当次任务有其他模板时，使用 `--reference-doc` 指定。发布脱敏稿时，加 `--anonymous` 清理继承的文档属性、作者及生成时间，保留标题和语言。预览文件建议写入临时目录。

在 Windows PowerShell 里运行 WPS 辅助脚本。WSL 环境用 `wslpath -w` 转换文件路径；WPS 无法访问 WSL 文件系统时可先把输入复制到 Windows 用户临时目录。脚本通过唯一路径打开只读副本。

```powershell
.\scripts\render_wps.ps1 -InputDocx 'C:\work\录音摘要和转录文本.docx' -OutputPdf 'C:\work\preview.pdf'
```

也可用 LibreOffice 的 `soffice --headless --convert-to pdf --outdir 预览目录 文件.docx`。检查渲染后的每一页，关注中文字体、标题与正文是否分离、行尾断字、记录的换页和末尾完整性。改动 Markdown 或模板后重新导出和渲染。可用 Pandoc 或 DOCX 的 `word/document.xml` 按记录逐条核对时间、发言人和正文。发布脱敏示例时，同时查看 DOCX 的文档属性和 HTML 的内嵌 JSON。

## HTML

`verify_html.mjs build` 使用 shadcn/ui 组件和 Lucide 图标生成单个 HTML。默认浅色，`--theme teal` 默认使用青绿。用户可以在页面切换浅色、深色、青绿。青绿配色取自 `assets/teal.css`，另可用 `--theme-css` 叠加当次任务的主题样式。请使用随页面内嵌的样式或本机字体，摘要内的 Markdown 图片会保留替代文字，正文中的原始 HTML 不会进入页面。

单击任一彩色发言人标签打开编辑窗口，可以输入名称或选择已有发言人。默认影响当前录音内同一发言人的记录，勾选“仅修改此处”只影响当前记录。名称和单条覆盖按录音 ID 与记录 ID 保存在浏览器本地存储。刷新当前文件后保留修改。移动文件或更换浏览器时，能否读取原来的改名取决于浏览器对本地文件的存储规则。

先安装 Chromium，然后用 `verify_html.mjs check 成品.html --offline --screenshots 预览目录` 打开最终文件。脚本断开 Chromium 网络，检查桌面、390px 和 320px 的布局、主题切换、改名弹窗、单条及整段改名和刷新保留。多段录音会逐条验证改名不会越过录音边界。复查截图中的长正文、点击区域与弹窗。用相同的最终 Markdown、DOCX 和 HTML 核对内容。
