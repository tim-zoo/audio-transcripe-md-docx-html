#!/usr/bin/env python3
"""Export the reviewed Markdown through Pandoc and the supplied Word reference doc."""

import argparse
from datetime import date
import os
from pathlib import Path
import subprocess
from xml.etree import ElementTree
from zipfile import ZipFile

from local_io import atomic_output

REFERENCE = Path(__file__).resolve().parents[1] / "assets/custom-reference.docx"
DC = "{http://purl.org/dc/elements/1.1/}"
APP = "{http://schemas.openxmlformats.org/officeDocument/2006/extended-properties}"


def clear_document_properties(path):
    with atomic_output(path) as temporary, ZipFile(path) as original, ZipFile(temporary, "w") as output:
        for entry in original.infolist():
            data = original.read(entry)
            if entry.filename in {"docProps/core.xml", "docProps/app.xml", "docProps/custom.xml"}:
                properties = ElementTree.fromstring(data)
                keep = {DC + "title", DC + "language"} if entry.filename == "docProps/core.xml" else set()
                for item in list(properties):
                    if item.tag not in keep:
                        properties.remove(item)
                if entry.filename == "docProps/app.xml":
                    ElementTree.SubElement(properties, APP + "Application").text = "Pandoc"
                data = ElementTree.tostring(properties, encoding="utf-8", xml_declaration=True)
            entry.date_time = (1980, 1, 1, 0, 0, 0)
            output.writestr(entry, data)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("markdown", type=Path)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--reference-doc", type=Path, default=REFERENCE)
    parser.add_argument("--pandoc", default=os.environ.get("PANDOC", "pandoc"))
    parser.add_argument("--anonymous", action="store_true", help="清理文档属性，保留标题和语言")
    args = parser.parse_args()
    source = args.markdown.resolve()
    reference = args.reference_doc.resolve()
    output = (args.output or source.with_name(f"{date.today().isoformat()}_录音摘要和转录文本.docx")).resolve()
    if output.suffix.lower() != ".docx" or output in (source, reference):
        parser.error("请指定独立的 .docx 输出路径。")
    if not source.is_file() or not reference.is_file():
        parser.error("请检查 Markdown 源文件和 Word 样式模板。")
    try:
        with atomic_output(output) as temporary:
            subprocess.run([
                args.pandoc, "--from=markdown-smart", "--to=docx", "--standalone",
                "--reference-doc", str(reference), "--resource-path", str(source.parent),
                "--output", str(temporary), str(source),
            ], check=True)
            if args.anonymous:
                clear_document_properties(temporary)
    except FileNotFoundError:
        parser.exit(1, "未找到 Pandoc。请设置 PANDOC 或使用 --pandoc 指定本机可执行文件。\n")
    except (OSError, subprocess.CalledProcessError) as exc:
        parser.exit(1, f"Word 导出失败：{exc}\n")
    print(output)


if __name__ == "__main__":
    main()
