from __future__ import annotations

import argparse
import re
import zipfile
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from xml.etree import ElementTree as ET

NS_A = "http://schemas.openxmlformats.org/drawingml/2006/main"
NS_P = "http://schemas.openxmlformats.org/presentationml/2006/main"
NS_R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
NS_REL = "http://schemas.openxmlformats.org/package/2006/relationships"

NS_CP = "http://schemas.openxmlformats.org/package/2006/metadata/core-properties"
NS_DC = "http://purl.org/dc/elements/1.1/"
NS_DCTERMS = "http://purl.org/dc/terms/"
NS_DCMITYPE = "http://purl.org/dc/dcmitype/"
NS_XSI = "http://www.w3.org/2001/XMLSchema-instance"
NS_EP = "http://schemas.openxmlformats.org/officeDocument/2006/extended-properties"
NS_VT = "http://schemas.openxmlformats.org/officeDocument/2006/docPropsVTypes"


@dataclass(frozen=True)
class SlideContent:
    title: str
    bullets: list[tuple[int, str]]  # (level, text)


def _clean_inline_md(text: str) -> str:
    text = re.sub(r"`([^`]*)`", r"\1", text)
    text = (
        text.replace("**", "")
        .replace("__", "")
        .replace("*", "")
        .replace("_", "")
        .replace("[", "")
        .replace("]", "")
    )
    return " ".join(text.split())


def _parse_presentation_md(markdown: str) -> list[SlideContent]:
    slides: list[SlideContent] = []
    current_title: str | None = None
    current_bullets: list[tuple[int, str]] = []

    for raw in markdown.splitlines():
        line = raw.rstrip("\n")
        stripped = line.strip()
        if stripped.startswith("## "):
            if current_title is not None:
                slides.append(SlideContent(title=current_title, bullets=current_bullets))
            current_title = _clean_inline_md(stripped[3:].strip())
            current_bullets = []
            continue

        m = re.match(r"^(?P<indent>\s*)-\s+(?P<text>.+)$", line)
        if m and current_title is not None:
            indent = len(m.group("indent").replace("\t", "  "))
            level = min(5, indent // 2)
            text = _clean_inline_md(m.group("text").strip())
            if text:
                current_bullets.append((level, text))
            continue

    if current_title is not None:
        slides.append(SlideContent(title=current_title, bullets=current_bullets))

    return slides


def _a(tag: str) -> str:
    return f"{{{NS_A}}}{tag}"


def _p(tag: str) -> str:
    return f"{{{NS_P}}}{tag}"


def _make_rel_xml(rels: list[tuple[str, str, str]]) -> bytes:
    # rels: (Id, Type, Target)
    ET.register_namespace("", NS_REL)
    root = ET.Element(f"{{{NS_REL}}}Relationships")
    for rid, rtype, target in rels:
        el = ET.SubElement(root, f"{{{NS_REL}}}Relationship")
        el.set("Id", rid)
        el.set("Type", rtype)
        el.set("Target", target)
    return ET.tostring(root, encoding="utf-8", xml_declaration=True)


def _content_types_xml(slide_count: int) -> bytes:
    lines: list[str] = [
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>',
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">',
        '  <Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>',
        '  <Default Extension="xml" ContentType="application/xml"/>',
        '  <Override PartName="/ppt/presentation.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.presentation.main+xml"/>',
        '  <Override PartName="/ppt/presProps.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.presProps+xml"/>',
        '  <Override PartName="/ppt/slideMasters/slideMaster1.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.slideMaster+xml"/>',
        '  <Override PartName="/ppt/slideLayouts/slideLayout1.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.slideLayout+xml"/>',
        '  <Override PartName="/ppt/theme/theme1.xml" ContentType="application/vnd.openxmlformats-officedocument.theme+xml"/>',
        '  <Override PartName="/docProps/core.xml" ContentType="application/vnd.openxmlformats-package.core-properties+xml"/>',
        '  <Override PartName="/docProps/app.xml" ContentType="application/vnd.openxmlformats-officedocument.extended-properties+xml"/>',
    ]
    for i in range(1, slide_count + 1):
        lines.append(
            f'  <Override PartName="/ppt/slides/slide{i}.xml" '
            'ContentType="application/vnd.openxmlformats-officedocument.presentationml.slide+xml"/>'
        )
    lines.append("</Types>")
    return ("\n".join(lines) + "\n").encode("utf-8")


def _presentation_xml(slide_count: int) -> bytes:
    ET.register_namespace("p", NS_P)
    ET.register_namespace("r", NS_R)

    pres = ET.Element(_p("presentation"))
    sld_master_id_lst = ET.SubElement(pres, _p("sldMasterIdLst"))
    sld_master_id = ET.SubElement(sld_master_id_lst, _p("sldMasterId"))
    sld_master_id.set("id", "2147483648")
    sld_master_id.set(_r_attr("id"), "rId1")

    sld_id_lst = ET.SubElement(pres, _p("sldIdLst"))
    for idx in range(slide_count):
        sld_id = ET.SubElement(sld_id_lst, _p("sldId"))
        sld_id.set("id", str(256 + idx))
        sld_id.set(_r_attr("id"), f"rId{2 + idx}")

    sld_sz = ET.SubElement(pres, _p("sldSz"))
    sld_sz.set("cx", "9144000")
    sld_sz.set("cy", "6858000")
    sld_sz.set("type", "screen4x3")

    notes_sz = ET.SubElement(pres, _p("notesSz"))
    notes_sz.set("cx", "6858000")
    notes_sz.set("cy", "9144000")

    ET.SubElement(pres, _p("defaultTextStyle"))
    return ET.tostring(pres, encoding="utf-8", xml_declaration=True)


def _r_attr(local: str) -> str:
    return f"{{{NS_R}}}{local}"


def _pres_props_xml() -> bytes:
    ET.register_namespace("p", NS_P)
    pr = ET.Element(_p("presentationPr"))
    return ET.tostring(pr, encoding="utf-8", xml_declaration=True)


def _slide_master_xml() -> bytes:
    # Based on Open XML SDK "minimum" slidemaster XML specimen.
    ET.register_namespace("p", NS_P)
    ET.register_namespace("a", NS_A)
    ET.register_namespace("r", NS_R)

    root = ET.Element(_p("sldMaster"))
    c_sld = ET.SubElement(root, _p("cSld"))
    sp_tree = ET.SubElement(c_sld, _p("spTree"))

    nv_grp = ET.SubElement(sp_tree, _p("nvGrpSpPr"))
    ET.SubElement(nv_grp, _p("cNvPr"), {"id": "1", "name": ""})
    ET.SubElement(nv_grp, _p("cNvGrpSpPr"))
    ET.SubElement(nv_grp, _p("nvPr"))

    grp_sp_pr = ET.SubElement(sp_tree, _p("grpSpPr"))
    ET.SubElement(grp_sp_pr, _a("xfrm"))

    sp = ET.SubElement(sp_tree, _p("sp"))
    nv_sp_pr = ET.SubElement(sp, _p("nvSpPr"))
    ET.SubElement(nv_sp_pr, _p("cNvPr"), {"id": "2", "name": "Title Placeholder 1"})
    c_nv_sp_pr = ET.SubElement(nv_sp_pr, _p("cNvSpPr"))
    ET.SubElement(c_nv_sp_pr, _a("spLocks"), {"noGrp": "1"})
    nv_pr = ET.SubElement(nv_sp_pr, _p("nvPr"))
    ET.SubElement(nv_pr, _p("ph"), {"type": "title"})

    ET.SubElement(sp, _p("spPr"))
    tx_body = ET.SubElement(sp, _p("txBody"))
    ET.SubElement(tx_body, _a("bodyPr"))
    ET.SubElement(tx_body, _a("lstStyle"))
    ET.SubElement(tx_body, _a("p"))

    clr_map = ET.SubElement(root, _p("clrMap"))
    clr_map.set("bg1", "lt1")
    clr_map.set("tx1", "dk1")
    clr_map.set("bg2", "lt2")
    clr_map.set("tx2", "dk2")
    clr_map.set("accent1", "accent1")
    clr_map.set("accent2", "accent2")
    clr_map.set("accent3", "accent3")
    clr_map.set("accent4", "accent4")
    clr_map.set("accent5", "accent5")
    clr_map.set("accent6", "accent6")
    clr_map.set("hlink", "hlink")
    clr_map.set("folHlink", "folHlink")

    sld_layout_id_lst = ET.SubElement(root, _p("sldLayoutIdLst"))
    sld_layout_id = ET.SubElement(sld_layout_id_lst, _p("sldLayoutId"))
    sld_layout_id.set("id", "2147483649")
    sld_layout_id.set(_r_attr("id"), "rId1")

    tx_styles = ET.SubElement(root, _p("txStyles"))
    ET.SubElement(tx_styles, _p("titleStyle"))
    ET.SubElement(tx_styles, _p("bodyStyle"))
    ET.SubElement(tx_styles, _p("otherStyle"))

    return ET.tostring(root, encoding="utf-8", xml_declaration=True)


def _slide_layout_xml() -> bytes:
    # Based on Open XML SDK "minimum" slidelayout XML specimen.
    ET.register_namespace("p", NS_P)
    ET.register_namespace("a", NS_A)

    root = ET.Element(_p("sldLayout"))
    c_sld = ET.SubElement(root, _p("cSld"))
    sp_tree = ET.SubElement(c_sld, _p("spTree"))

    nv_grp = ET.SubElement(sp_tree, _p("nvGrpSpPr"))
    ET.SubElement(nv_grp, _p("cNvPr"), {"id": "1", "name": ""})
    ET.SubElement(nv_grp, _p("cNvGrpSpPr"))
    ET.SubElement(nv_grp, _p("nvPr"))

    grp_sp_pr = ET.SubElement(sp_tree, _p("grpSpPr"))
    ET.SubElement(grp_sp_pr, _a("xfrm"))

    sp = ET.SubElement(sp_tree, _p("sp"))
    nv_sp_pr = ET.SubElement(sp, _p("nvSpPr"))
    ET.SubElement(nv_sp_pr, _p("cNvPr"), {"id": "2", "name": ""})
    c_nv_sp_pr = ET.SubElement(nv_sp_pr, _p("cNvSpPr"))
    ET.SubElement(c_nv_sp_pr, _a("spLocks"), {"noGrp": "1"})
    nv_pr = ET.SubElement(nv_sp_pr, _p("nvPr"))
    ET.SubElement(nv_pr, _p("ph"))

    ET.SubElement(sp, _p("spPr"))
    tx_body = ET.SubElement(sp, _p("txBody"))
    ET.SubElement(tx_body, _a("bodyPr"))
    ET.SubElement(tx_body, _a("lstStyle"))
    p_el = ET.SubElement(tx_body, _a("p"))
    ET.SubElement(p_el, _a("endParaRPr"))

    clr_map_ovr = ET.SubElement(root, _p("clrMapOvr"))
    ET.SubElement(clr_map_ovr, _a("masterClrMapping"))

    return ET.tostring(root, encoding="utf-8", xml_declaration=True)


def _theme_xml() -> bytes:
    # Theme definition adapted from the Open XML SDK "CreateTheme" sample.
    ET.register_namespace("a", NS_A)

    theme = ET.Element(_a("theme"), {"name": "Office Theme"})

    theme_elements = ET.SubElement(theme, _a("themeElements"))

    clr_scheme = ET.SubElement(theme_elements, _a("clrScheme"), {"name": "Office"})
    dk1 = ET.SubElement(clr_scheme, _a("dk1"))
    ET.SubElement(dk1, _a("sysClr"), {"val": "windowText", "lastClr": "000000"})
    lt1 = ET.SubElement(clr_scheme, _a("lt1"))
    ET.SubElement(lt1, _a("sysClr"), {"val": "window", "lastClr": "FFFFFF"})
    dk2 = ET.SubElement(clr_scheme, _a("dk2"))
    ET.SubElement(dk2, _a("srgbClr"), {"val": "1F497D"})
    lt2 = ET.SubElement(clr_scheme, _a("lt2"))
    ET.SubElement(lt2, _a("srgbClr"), {"val": "EEECE1"})
    accent1 = ET.SubElement(clr_scheme, _a("accent1"))
    ET.SubElement(accent1, _a("srgbClr"), {"val": "4F81BD"})
    accent2 = ET.SubElement(clr_scheme, _a("accent2"))
    ET.SubElement(accent2, _a("srgbClr"), {"val": "C0504D"})
    accent3 = ET.SubElement(clr_scheme, _a("accent3"))
    ET.SubElement(accent3, _a("srgbClr"), {"val": "9BBB59"})
    accent4 = ET.SubElement(clr_scheme, _a("accent4"))
    ET.SubElement(accent4, _a("srgbClr"), {"val": "8064A2"})
    accent5 = ET.SubElement(clr_scheme, _a("accent5"))
    ET.SubElement(accent5, _a("srgbClr"), {"val": "4BACC6"})
    accent6 = ET.SubElement(clr_scheme, _a("accent6"))
    ET.SubElement(accent6, _a("srgbClr"), {"val": "F79646"})
    hlink = ET.SubElement(clr_scheme, _a("hlink"))
    ET.SubElement(hlink, _a("srgbClr"), {"val": "0000FF"})
    fol_hlink = ET.SubElement(clr_scheme, _a("folHlink"))
    ET.SubElement(fol_hlink, _a("srgbClr"), {"val": "800080"})

    font_scheme = ET.SubElement(theme_elements, _a("fontScheme"), {"name": "Office"})
    major = ET.SubElement(font_scheme, _a("majorFont"))
    ET.SubElement(major, _a("latin"), {"typeface": "Calibri"})
    ET.SubElement(major, _a("ea"), {"typeface": ""})
    ET.SubElement(major, _a("cs"), {"typeface": ""})
    minor = ET.SubElement(font_scheme, _a("minorFont"))
    ET.SubElement(minor, _a("latin"), {"typeface": "Calibri"})
    ET.SubElement(minor, _a("ea"), {"typeface": ""})
    ET.SubElement(minor, _a("cs"), {"typeface": ""})

    fmt_scheme = ET.SubElement(theme_elements, _a("fmtScheme"), {"name": "Office"})

    # --- Fill styles ---
    fill_style_lst = ET.SubElement(fmt_scheme, _a("fillStyleLst"))
    solid_fill = ET.SubElement(fill_style_lst, _a("solidFill"))
    ET.SubElement(solid_fill, _a("schemeClr"), {"val": "phClr"})

    grad_fill = ET.SubElement(fill_style_lst, _a("gradFill"))
    gs_lst = ET.SubElement(grad_fill, _a("gsLst"))
    for pos, tint, sat_mod in [
        (0, "50000", "300000"),
        (35000, "37000", "300000"),
        (100000, "15000", "350000"),
    ]:
        gs = ET.SubElement(gs_lst, _a("gs"), {"pos": str(pos)})
        scheme = ET.SubElement(gs, _a("schemeClr"), {"val": "phClr"})
        ET.SubElement(scheme, _a("tint"), {"val": tint})
        ET.SubElement(scheme, _a("satMod"), {"val": sat_mod})
    ET.SubElement(grad_fill, _a("lin"), {"ang": "16200000", "scaled": "1"})

    ET.SubElement(fill_style_lst, _a("noFill"))
    ET.SubElement(fill_style_lst, _a("pattFill"))
    ET.SubElement(fill_style_lst, _a("grpFill"))

    # --- Line styles ---
    ln_style_lst = ET.SubElement(fmt_scheme, _a("lnStyleLst"))
    for _ in range(3):
        ln = ET.SubElement(
            ln_style_lst,
            _a("ln"),
            {"w": "9525", "cap": "flat", "cmpd": "sng", "algn": "ctr"},
        )
        solid = ET.SubElement(ln, _a("solidFill"))
        scheme = ET.SubElement(solid, _a("schemeClr"), {"val": "phClr"})
        ET.SubElement(scheme, _a("shade"), {"val": "95000"})
        ET.SubElement(scheme, _a("satMod"), {"val": "105000"})
        ET.SubElement(ln, _a("prstDash"), {"val": "solid"})

    # --- Effect styles ---
    effect_style_lst = ET.SubElement(fmt_scheme, _a("effectStyleLst"))
    for _ in range(3):
        effect_style = ET.SubElement(effect_style_lst, _a("effectStyle"))
        effect_lst = ET.SubElement(effect_style, _a("effectLst"))
        outer = ET.SubElement(
            effect_lst,
            _a("outerShdw"),
            {
                "blurRad": "40000",
                "dist": "20000",
                "dir": "5400000",
                "rotWithShape": "0",
            },
        )
        srgb = ET.SubElement(outer, _a("srgbClr"), {"val": "000000"})
        ET.SubElement(srgb, _a("alpha"), {"val": "38000"})

    # --- Background fill styles ---
    bg_fill_style_lst = ET.SubElement(fmt_scheme, _a("bgFillStyleLst"))
    bg_solid = ET.SubElement(bg_fill_style_lst, _a("solidFill"))
    ET.SubElement(bg_solid, _a("schemeClr"), {"val": "phClr"})

    def _add_simple_grad(parent: ET.Element, stops: list[tuple[int, str, str]]) -> None:
        gf = ET.SubElement(parent, _a("gradFill"))
        gsl = ET.SubElement(gf, _a("gsLst"))
        for pos, tint, sat_mod in stops:
            gs = ET.SubElement(gsl, _a("gs"), {"pos": str(pos)})
            scheme = ET.SubElement(gs, _a("schemeClr"), {"val": "phClr"})
            ET.SubElement(scheme, _a("tint"), {"val": tint})
            ET.SubElement(scheme, _a("satMod"), {"val": sat_mod})
        ET.SubElement(gf, _a("lin"), {"ang": "16200000", "scaled": "1"})

    _add_simple_grad(
        bg_fill_style_lst,
        [(0, "50000", "300000"), (0, "50000", "300000"), (0, "50000", "300000")],
    )
    _add_simple_grad(bg_fill_style_lst, [(0, "50000", "300000"), (0, "50000", "300000")])

    ET.SubElement(theme, _a("objectDefaults"))
    ET.SubElement(theme, _a("extraClrSchemeLst"))

    return ET.tostring(theme, encoding="utf-8", xml_declaration=True)


def _slide_xml(slide: SlideContent) -> bytes:
    ET.register_namespace("p", NS_P)
    ET.register_namespace("a", NS_A)
    ET.register_namespace("r", NS_R)

    root = ET.Element(_p("sld"))
    c_sld = ET.SubElement(root, _p("cSld"))
    sp_tree = ET.SubElement(c_sld, _p("spTree"))

    nv_grp = ET.SubElement(sp_tree, _p("nvGrpSpPr"))
    ET.SubElement(nv_grp, _p("cNvPr"), {"id": "1", "name": ""})
    ET.SubElement(nv_grp, _p("cNvGrpSpPr"))
    ET.SubElement(nv_grp, _p("nvPr"))

    grp_sp_pr = ET.SubElement(sp_tree, _p("grpSpPr"))
    ET.SubElement(grp_sp_pr, _a("xfrm"))

    # --- Title shape ---
    _add_text_shape(
        sp_tree,
        shape_id=2,
        name="Title 1",
        placeholder_type="title",
        x=457200,
        y=274320,
        cx=8229600,
        cy=914400,
        paragraphs=[(0, slide.title, 4400, True, False)],
    )

    # --- Body shape ---
    body_paras: list[tuple[int, str, int, bool, bool]] = []
    for lvl, text in slide.bullets:
        body_paras.append((lvl, text, 2400, False, True))
    if not body_paras:
        body_paras.append((0, "", 2400, False, False))

    _add_text_shape(
        sp_tree,
        shape_id=3,
        name="Content Placeholder 2",
        placeholder_type="body",
        x=685800,
        y=1371600,
        cx=8458200,
        cy=5214600,
        paragraphs=body_paras,
    )

    clr_map_ovr = ET.SubElement(root, _p("clrMapOvr"))
    ET.SubElement(clr_map_ovr, _a("masterClrMapping"))
    return ET.tostring(root, encoding="utf-8", xml_declaration=True)


def _add_text_shape(
    sp_tree: ET.Element,
    *,
    shape_id: int,
    name: str,
    placeholder_type: str | None,
    x: int,
    y: int,
    cx: int,
    cy: int,
    paragraphs: list[tuple[int, str, int, bool, bool]],
) -> None:
    """
    paragraphs: list of (level, text, size, bold, bullet)
    """
    sp = ET.SubElement(sp_tree, _p("sp"))
    nv_sp_pr = ET.SubElement(sp, _p("nvSpPr"))
    ET.SubElement(nv_sp_pr, _p("cNvPr"), {"id": str(shape_id), "name": name})
    c_nv_sp_pr = ET.SubElement(nv_sp_pr, _p("cNvSpPr"))
    ET.SubElement(c_nv_sp_pr, _a("spLocks"), {"noGrp": "1"})
    nv_pr = ET.SubElement(nv_sp_pr, _p("nvPr"))
    if placeholder_type:
        ET.SubElement(nv_pr, _p("ph"), {"type": placeholder_type})

    sp_pr = ET.SubElement(sp, _p("spPr"))
    xfrm = ET.SubElement(sp_pr, _a("xfrm"))
    ET.SubElement(xfrm, _a("off"), {"x": str(x), "y": str(y)})
    ET.SubElement(xfrm, _a("ext"), {"cx": str(cx), "cy": str(cy)})
    prst_geom = ET.SubElement(sp_pr, _a("prstGeom"), {"prst": "rect"})
    ET.SubElement(prst_geom, _a("avLst"))

    tx_body = ET.SubElement(sp, _p("txBody"))
    ET.SubElement(tx_body, _a("bodyPr"))
    ET.SubElement(tx_body, _a("lstStyle"))

    for lvl, text, size, bold, bullet in paragraphs:
        p_el = ET.SubElement(tx_body, _a("p"))
        if bullet:
            p_pr = ET.SubElement(p_el, _a("pPr"), {"lvl": str(int(lvl))})
            ET.SubElement(p_pr, _a("buChar"), {"char": "•"})

        r_el = ET.SubElement(p_el, _a("r"))
        r_pr_attrs = {"lang": "en-US", "sz": str(int(size))}
        if bold:
            r_pr_attrs["b"] = "1"
        ET.SubElement(r_el, _a("rPr"), r_pr_attrs)
        t_el = ET.SubElement(r_el, _a("t"))
        t_el.text = text
        ET.SubElement(p_el, _a("endParaRPr"), {"lang": "en-US"})


def _core_props_xml(title: str) -> bytes:
    ET.register_namespace("cp", NS_CP)
    ET.register_namespace("dc", NS_DC)
    ET.register_namespace("dcterms", NS_DCTERMS)
    ET.register_namespace("dcmitype", NS_DCMITYPE)
    ET.register_namespace("xsi", NS_XSI)

    now = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
    root = ET.Element(f"{{{NS_CP}}}coreProperties")
    ET.SubElement(root, f"{{{NS_DC}}}title").text = title
    ET.SubElement(root, f"{{{NS_DC}}}creator").text = "export_presentation_pptx.py"
    ET.SubElement(root, f"{{{NS_CP}}}lastModifiedBy").text = "export_presentation_pptx.py"
    created = ET.SubElement(root, f"{{{NS_DCTERMS}}}created")
    created.set(f"{{{NS_XSI}}}type", "dcterms:W3CDTF")
    created.text = now
    modified = ET.SubElement(root, f"{{{NS_DCTERMS}}}modified")
    modified.set(f"{{{NS_XSI}}}type", "dcterms:W3CDTF")
    modified.text = now
    return ET.tostring(root, encoding="utf-8", xml_declaration=True)


def _app_props_xml(slide_count: int) -> bytes:
    ET.register_namespace("", NS_EP)
    ET.register_namespace("vt", NS_VT)
    root = ET.Element(f"{{{NS_EP}}}Properties")
    ET.SubElement(root, f"{{{NS_EP}}}Application").text = "Microsoft Office PowerPoint"
    ET.SubElement(root, f"{{{NS_EP}}}Slides").text = str(slide_count)
    ET.SubElement(root, f"{{{NS_EP}}}PresentationFormat").text = "On-screen Show (4:3)"
    return ET.tostring(root, encoding="utf-8", xml_declaration=True)


def build_pptx(md_path: Path, out_path: Path) -> None:
    md_text = md_path.read_text(encoding="utf-8")
    slides = _parse_presentation_md(md_text)
    if not slides:
        raise SystemExit("No slides found. Ensure your markdown uses '## ' headings.")

    out_path.parent.mkdir(parents=True, exist_ok=True)

    # Root .rels
    root_rels = _make_rel_xml(
        [
            (
                "rId1",
                "http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument",
                "ppt/presentation.xml",
            ),
            (
                "rId2",
                "http://schemas.openxmlformats.org/package/2006/relationships/metadata/core-properties",
                "docProps/core.xml",
            ),
            (
                "rId3",
                "http://schemas.openxmlformats.org/officeDocument/2006/relationships/extended-properties",
                "docProps/app.xml",
            ),
        ]
    )

    # presentation.xml.rels
    pres_rels: list[tuple[str, str, str]] = [
        (
            "rId1",
            "http://schemas.openxmlformats.org/officeDocument/2006/relationships/slideMaster",
            "slideMasters/slideMaster1.xml",
        )
    ]
    for i in range(1, len(slides) + 1):
        pres_rels.append(
            (
                f"rId{1 + i}",
                "http://schemas.openxmlformats.org/officeDocument/2006/relationships/slide",
                f"slides/slide{i}.xml",
            )
        )
    pres_rels.append(
        (
            f"rId{2 + len(slides)}",
            "http://schemas.openxmlformats.org/officeDocument/2006/relationships/presProps",
            "presProps.xml",
        )
    )
    pres_rels.append(
        (
            f"rId{3 + len(slides)}",
            "http://schemas.openxmlformats.org/officeDocument/2006/relationships/theme",
            "theme/theme1.xml",
        )
    )
    presentation_rels_xml = _make_rel_xml(pres_rels)

    # slide master rels: layout + theme
    slide_master_rels = _make_rel_xml(
        [
            (
                "rId1",
                "http://schemas.openxmlformats.org/officeDocument/2006/relationships/slideLayout",
                "../slideLayouts/slideLayout1.xml",
            ),
            (
                "rId2",
                "http://schemas.openxmlformats.org/officeDocument/2006/relationships/theme",
                "../theme/theme1.xml",
            ),
        ]
    )

    # slide layout rels: master
    slide_layout_rels = _make_rel_xml(
        [
            (
                "rId1",
                "http://schemas.openxmlformats.org/officeDocument/2006/relationships/slideMaster",
                "../slideMasters/slideMaster1.xml",
            )
        ]
    )

    # per-slide rels: layout
    slide_rels_xml = _make_rel_xml(
        [
            (
                "rId1",
                "http://schemas.openxmlformats.org/officeDocument/2006/relationships/slideLayout",
                "../slideLayouts/slideLayout1.xml",
            )
        ]
    )

    with zipfile.ZipFile(out_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", _content_types_xml(len(slides)))
        zf.writestr("_rels/.rels", root_rels)

        zf.writestr("ppt/presentation.xml", _presentation_xml(len(slides)))
        zf.writestr("ppt/_rels/presentation.xml.rels", presentation_rels_xml)
        zf.writestr("ppt/presProps.xml", _pres_props_xml())

        zf.writestr("ppt/slideMasters/slideMaster1.xml", _slide_master_xml())
        zf.writestr("ppt/slideMasters/_rels/slideMaster1.xml.rels", slide_master_rels)

        zf.writestr("ppt/slideLayouts/slideLayout1.xml", _slide_layout_xml())
        zf.writestr("ppt/slideLayouts/_rels/slideLayout1.xml.rels", slide_layout_rels)

        zf.writestr("ppt/theme/theme1.xml", _theme_xml())

        for i, slide in enumerate(slides, start=1):
            zf.writestr(f"ppt/slides/slide{i}.xml", _slide_xml(slide))
            zf.writestr(f"ppt/slides/_rels/slide{i}.xml.rels", slide_rels_xml)

        zf.writestr("docProps/core.xml", _core_props_xml(slides[0].title))
        zf.writestr("docProps/app.xml", _app_props_xml(len(slides)))


def main() -> int:
    parser = argparse.ArgumentParser(description="Export PRESENTATION.md to a simple PowerPoint .pptx file.")
    parser.add_argument("--input", default="PRESENTATION.md", help="Markdown input path.")
    parser.add_argument("--output", default="Presentation.pptx", help="PPTX output path.")
    args = parser.parse_args()

    in_path = Path(args.input)
    if not in_path.exists():
        raise SystemExit(f"Input not found: {in_path}")
    out_path = Path(args.output)
    build_pptx(in_path, out_path)
    stamp = datetime.now(timezone.utc).isoformat(timespec="seconds")
    print(f"Wrote {out_path}  ({stamp} UTC)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

