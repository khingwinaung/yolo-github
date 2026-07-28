from __future__ import annotations

import argparse
import re
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable
from xml.etree import ElementTree as ET

NS_W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
NS_R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
NS_REL = "http://schemas.openxmlformats.org/package/2006/relationships"


def _clean_inline_md(text: str) -> str:
    # Keep it simple: remove common inline markdown markers.
    text = re.sub(r"`([^`]*)`", r"\1", text)
    return (
        text.replace("**", "")
        .replace("__", "")
        .replace("*", "")
        .replace("_", "")
        .replace("[", "")
        .replace("]", "")
    )


def _parse_md_blocks(markdown: str) -> Iterable[tuple[str, int, str]]:
    """
    Yields (kind, level, text)
    kind: heading|paragraph|bullet|code
    level: heading level else 0
    """
    lines = markdown.splitlines()
    in_code = False
    para: list[str] = []

    def flush_para() -> Iterable[tuple[str, int, str]]:
        nonlocal para
        if para:
            text = " ".join(x.strip() for x in para if x.strip())
            para = []
            if text:
                yield ("paragraph", 0, _clean_inline_md(text))

    for raw in lines:
        line = raw.rstrip("\n")
        stripped = line.strip()

        if stripped.startswith("```"):
            for blk in flush_para():
                yield blk
            in_code = not in_code
            continue

        if in_code:
            # Preserve empty lines as a visible blank line.
            yield ("code", 0, line if line else " ")
            continue

        m = re.match(r"^(#{1,6})\s+(.*)$", line)
        if m:
            for blk in flush_para():
                yield blk
            level = len(m.group(1))
            text = _clean_inline_md(m.group(2).strip())
            yield ("heading", level, text)
            continue

        if stripped.startswith("- "):
            for blk in flush_para():
                yield blk
            yield ("bullet", 0, _clean_inline_md(stripped[2:].strip()))
            continue

        if not stripped:
            for blk in flush_para():
                yield blk
            continue

        para.append(line)

    for blk in flush_para():
        yield blk


def _w(tag: str) -> str:
    return f"{{{NS_W}}}{tag}"


def _r(tag: str) -> str:
    return f"{{{NS_R}}}{tag}"


def _make_run(text: str, *, bold: bool = False, size: int = 22, font: str | None = None) -> ET.Element:
    r_el = ET.Element(_w("r"))
    rpr = ET.SubElement(r_el, _w("rPr"))
    if bold:
        ET.SubElement(rpr, _w("b"))
    if font:
        fonts = ET.SubElement(rpr, _w("rFonts"))
        fonts.set(_w("ascii"), font)
        fonts.set(_w("hAnsi"), font)
        fonts.set(_w("cs"), font)
    sz = ET.SubElement(rpr, _w("sz"))
    sz.set(_w("val"), str(size))
    sz_cs = ET.SubElement(rpr, _w("szCs"))
    sz_cs.set(_w("val"), str(size))

    t_el = ET.SubElement(r_el, _w("t"))
    t_el.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
    t_el.text = text
    return r_el


def _make_paragraph(
    text: str,
    *,
    bold: bool = False,
    size: int = 22,
    font: str | None = None,
    before: int | None = None,
    after: int | None = None,
    indent_left: int | None = None,
) -> ET.Element:
    p_el = ET.Element(_w("p"))
    ppr = ET.SubElement(p_el, _w("pPr"))
    if before is not None or after is not None:
        spacing = ET.SubElement(ppr, _w("spacing"))
        if before is not None:
            spacing.set(_w("before"), str(before))
        if after is not None:
            spacing.set(_w("after"), str(after))
    if indent_left is not None:
        ind = ET.SubElement(ppr, _w("ind"))
        ind.set(_w("left"), str(indent_left))

    p_el.append(_make_run(text, bold=bold, size=size, font=font))
    return p_el


def _build_document_xml(blocks: Iterable[tuple[str, int, str]]) -> bytes:
    ET.register_namespace("w", NS_W)
    ET.register_namespace("r", NS_R)

    doc = ET.Element(_w("document"))
    body = ET.SubElement(doc, _w("body"))

    for kind, level, text in blocks:
        if kind == "heading":
            if level <= 1:
                body.append(_make_paragraph(text, bold=True, size=40, after=200))
            elif level == 2:
                body.append(_make_paragraph(text, bold=True, size=32, before=120, after=160))
            else:
                body.append(_make_paragraph(text, bold=True, size=28, before=80, after=120))
        elif kind == "bullet":
            body.append(_make_paragraph(f"• {text}", size=22, indent_left=360, after=40))
        elif kind == "code":
            body.append(_make_paragraph(text, font="Consolas", size=20, indent_left=360, after=0))
        else:
            body.append(_make_paragraph(text, size=22, after=120))

    sect = ET.SubElement(body, _w("sectPr"))
    pg_sz = ET.SubElement(sect, _w("pgSz"))
    pg_sz.set(_w("w"), "12240")  # 8.5in
    pg_sz.set(_w("h"), "15840")  # 11in
    pg_mar = ET.SubElement(sect, _w("pgMar"))
    pg_mar.set(_w("top"), "1440")
    pg_mar.set(_w("right"), "1440")
    pg_mar.set(_w("bottom"), "1440")
    pg_mar.set(_w("left"), "1440")
    pg_mar.set(_w("header"), "720")
    pg_mar.set(_w("footer"), "720")
    pg_mar.set(_w("gutter"), "0")

    xml = ET.tostring(doc, encoding="utf-8", xml_declaration=True)
    return xml


def _content_types_xml() -> bytes:
    types = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
  <Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
  <Default Extension="xml" ContentType="application/xml"/>
  <Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>
</Types>
"""
    return types.encode("utf-8")


def _rels_xml() -> bytes:
    rels = f"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="{NS_REL}">
  <Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>
</Relationships>
"""
    return rels.encode("utf-8")


def _doc_rels_xml() -> bytes:
    rels = f"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="{NS_REL}">
</Relationships>
"""
    return rels.encode("utf-8")


def build_docx(md_path: Path, out_path: Path) -> None:
    md_text = md_path.read_text(encoding="utf-8")
    blocks = list(_parse_md_blocks(md_text))
    document_xml = _build_document_xml(blocks)

    out_path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(out_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", _content_types_xml())
        zf.writestr("_rels/.rels", _rels_xml())
        zf.writestr("word/document.xml", document_xml)
        zf.writestr("word/_rels/document.xml.rels", _doc_rels_xml())


def main() -> int:
    parser = argparse.ArgumentParser(description="Export REPORT.md to a simple Word .docx file.")
    parser.add_argument("--input", default="REPORT.md", help="Markdown input path.")
    parser.add_argument("--output", default="Report.docx", help="Docx output path.")
    args = parser.parse_args()

    in_path = Path(args.input)
    if not in_path.exists():
        raise SystemExit(f"Input not found: {in_path}")
    out_path = Path(args.output)
    build_docx(in_path, out_path)
    stamp = datetime.now(timezone.utc).isoformat(timespec="seconds")
    print(f"Wrote {out_path}  ({stamp} UTC)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

