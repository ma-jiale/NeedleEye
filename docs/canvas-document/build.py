#!/usr/bin/env python3
"""生成可离线打开、可直接分享的单文件 HTML 方案文档。

在仓库根目录运行：python3 docs/canvas-document/build.py

页面结构、样式、插画和交互分开维护，方便阅读；交付时嵌入同一个文件。
完整规则从已有 canvas-usage.md 读取，避免 HTML 附录与文字规范维护两份内容。
本转换器只处理这份规范用到的 Markdown：标题、段落、列表、表格与行内样式。
"""
from html import escape
from pathlib import Path
import re

SOURCE_DIR = Path(__file__).resolve().parent
DOCS_DIR = SOURCE_DIR.parent


def inline(text: str) -> str:
    """先转义原始文字，再添加有限的排版标记，原文不能注入 HTML。"""
    text = escape(text, quote=True)
    text = re.sub(r"`([^`]+)`", r"<code>\1</code>", text)
    return re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", text)


def render_blocks(lines: list[str]) -> str:
    """按行识别规范中的内容块，表格保留表头语义并包在可横向滚动的容器中。"""
    blocks = []
    index = 0
    while index < len(lines):
        line = lines[index].strip()
        if not line:
            index += 1
            continue
        if line.startswith("|"):
            rows = []
            while index < len(lines) and lines[index].strip().startswith("|"):
                cells = [cell.strip() for cell in lines[index].strip().strip("|").split("|")]
                # Markdown 的分隔行仅用来标记表头，不是表格内容。
                if not all(re.fullmatch(r":?-+:?", cell) for cell in cells):
                    rows.append(cells)
                index += 1
            if rows:
                header = "".join(f'<th scope="col">{inline(cell)}</th>' for cell in rows[0])
                body = "".join("<tr>" + "".join(f"<td>{inline(cell)}</td>" for cell in row) + "</tr>" for row in rows[1:])
                blocks.append(f'<div class="spec-table-wrap"><table><thead><tr>{header}</tr></thead><tbody>{body}</tbody></table></div>')
            continue
        heading = re.match(r"^(#{3,6})\s+(.+)$", line)
        if heading:
            level = len(heading[1])
            blocks.append(f"<h{level}>{inline(heading[2])}</h{level}>")
            index += 1
            continue
        list_item = re.match(r"^(\d+\.|[-*])\s+(.+)$", line)
        if list_item:
            ordered = list_item[1][0].isdigit()
            tag = "ol" if ordered else "ul"
            items = []
            while index < len(lines):
                item = re.match(r"^(\d+\.|[-*])\s+(.+)$", lines[index].strip())
                if not item or item[1][0].isdigit() != ordered:
                    break
                items.append(f"<li>{inline(item[2])}</li>")
                index += 1
            blocks.append(f"<{tag}>" + "".join(items) + f"</{tag}>")
            continue
        paragraph = []
        while index < len(lines) and lines[index].strip():
            current = lines[index].strip()
            if current.startswith(("|", "###")) or re.match(r"^(\d+\.|[-*])\s+", current):
                break
            paragraph.append(current)
            index += 1
        blocks.append(f"<p>{inline(' '.join(paragraph))}</p>")
    return "\n".join(blocks)


def render_spec(markdown: str) -> str:
    """每个二级标题成为可展开的规则章节；导语保留以说明第一版的评审性质。"""
    sections = re.split(r"^## (.+)$", markdown, flags=re.MULTILINE)
    preface = re.sub(r"^# .+\n", "", sections[0])
    output = [f'<div class="spec-preface">{render_blocks(preface.splitlines())}</div>']
    for index in range(1, len(sections), 2):
        title, body = sections[index], sections[index + 1]
        output.append(
            f'<details class="spec-section"><summary>{inline(title)}</summary>'
            f'<div class="spec-content">{render_blocks(body.splitlines())}</div></details>'
        )
    return "\n".join(output)


def main() -> None:
    template = (SOURCE_DIR / "template.html").read_text(encoding="utf-8")
    css = (SOURCE_DIR / "styles.css").read_text(encoding="utf-8")
    visuals = (SOURCE_DIR / "visuals.js").read_text(encoding="utf-8")
    script = (SOURCE_DIR / "document.js").read_text(encoding="utf-8")
    spec = (DOCS_DIR / "canvas-usage.md").read_text(encoding="utf-8")
    replacements = {
        "<!-- DOCUMENT_STYLES -->": f"<style>\n{css}\n</style>",
        "<!-- DOCUMENT_VISUALS -->": "<script>\n" + visuals.replace("</script", r"<\/script") + "\n</script>",
        "<!-- DOCUMENT_SCRIPT -->": "<script>\n" + script.replace("</script", r"<\/script") + "\n</script>",
        "<!-- FULL_SPEC -->": render_spec(spec),
    }
    for marker, replacement in replacements.items():
        if template.count(marker) != 1:
            raise ValueError(f"模板必须包含且仅包含一次标记：{marker}")
        template = template.replace(marker, replacement)
    destination = DOCS_DIR / "canvas-usage.html"
    destination.write_text(template, encoding="utf-8")
    print(f"已生成 {destination}（{len(template.encode('utf-8')):,} 字节，无外部依赖）")


if __name__ == "__main__":
    main()
