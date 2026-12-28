"""Add P0 input sheets to a separate XLSX, preserving the original RTD parts."""
from __future__ import annotations

import argparse
from io import BytesIO
from pathlib import Path, PurePosixPath
from xml.dom import minidom
from xml.etree import ElementTree as ET
from zipfile import ZIP_DEFLATED, ZipFile

from curve_lab.master_rtd import validate_layout
from curve_lab.master_schema import column_name, extension_tables

BOOK = "xl/workbook.xml"
RELS = "xl/_rels/workbook.xml.rels"
TYPES = "[Content_Types].xml"
SHEET_NS = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
REL_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
SHEET_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"


def sheet_parts(package):
    links = ET.fromstring(package.read(RELS))
    targets = {link.attrib["Id"]: link.attrib["Target"] for link in links
               if link.attrib["Type"] == f"{REL_NS}/worksheet"}
    book = ET.fromstring(package.read(BOOK))
    return {sheet.attrib["name"]: (target.lstrip("/") if target.startswith("/") else
                                   str(PurePosixPath("xl") / target))
            for sheet in book.findall(f"{{{SHEET_NS}}}sheets/{{{SHEET_NS}}}sheet")
            for target in [targets[sheet.attrib[f"{{{REL_NS}}}id"]]]}


def check_source_layout(package, parts):
    def formulas(sheet):
        doc = ET.fromstring(package.read(parts[sheet]))
        return {cell.attrib["r"]: "=" + formula.text for cell in doc.iter(f"{{{SHEET_NS}}}c")
                for formula in cell.findall(f"{{{SHEET_NS}}}f") if formula.text}

    book = formulas("Sheet1")
    extra = formulas("추가RTD")
    validate_layout([[book.get(f"{column_name(c)}{r}") for c in range(2, 16)]
                     for r in range(2, 13)], [[extra.get(f"B{r}")] for r in range(1, 12)])


def sheet_xml(table):
    sheet = ET.Element("worksheet", xmlns=SHEET_NS)
    view = ET.SubElement(ET.SubElement(sheet, "sheetViews"), "sheetView", workbookViewId="0")
    ET.SubElement(view, "pane", ySplit="1", topLeftCell="A2", activePane="bottomLeft", state="frozen")
    columns = ET.SubElement(sheet, "cols")
    for col, heading in enumerate(table[0], 1):
        width = max(14, min(42, 3 + max(len(str(row[col - 1])) for row in table
                                        if len(row) >= col and row[col - 1] is not None)))
        ET.SubElement(columns, "col", min=str(col), max=str(col), width=str(width), customWidth="1")
    data = ET.SubElement(sheet, "sheetData")
    for index, values in enumerate(table, 1):
        row = ET.SubElement(data, "row", r=str(index))
        for col, value in enumerate(values, 1):
            if value is None:
                continue
            cell = ET.SubElement(row, "c", r=f"{column_name(col)}{index}", t="inlineStr")
            ET.SubElement(ET.SubElement(cell, "is"), "t").text = value
    ET.SubElement(sheet, "autoFilter", ref=f"A1:{column_name(len(table[0]))}{len(table)}")
    return ET.tostring(sheet, encoding="utf-8", xml_declaration=True)


def extension_bytes(original):
    output = BytesIO()
    with ZipFile(BytesIO(original)) as source, ZipFile(output, "w", ZIP_DEFLATED) as result:
        parts = sheet_parts(source)
        check_source_layout(source, parts)
        tables = extension_tables()
        if {n.casefold() for n in parts} & {n.casefold() for n in tables}:
            raise ValueError("extension sheets already exist")
        workbook, rels, types = (minidom.parseString(source.read(path)) for path in (BOOK, RELS, TYPES))
        sheets = workbook.getElementsByTagNameNS(SHEET_NS, "sheets")[0]
        sheet_id = max(int(s.getAttribute("sheetId")) for s in sheets.getElementsByTagNameNS(SHEET_NS, "sheet"))
        ids = {r.getAttribute("Id") for r in rels.documentElement.getElementsByTagName("Relationship")}
        names = set(source.namelist())

        for name, table in tables.items():
            sheet_id += 1
            rid = f"rIdKtbExtension{sheet_id}"
            target = f"worksheets/ktbExtension{sheet_id}.xml"
            part = f"xl/{target}"
            if rid in ids or part in names:
                raise ValueError("extension package part collision")
            for doc, parent, tag, attrs in (
                (workbook, sheets, "sheet", {"name": name, "sheetId": str(sheet_id), "r:id": rid}),
                (rels, rels.documentElement, "Relationship", {"Id": rid, "Type": f"{REL_NS}/worksheet", "Target": target}),
                (types, types.documentElement, "Override", {"PartName": f"/{part}", "ContentType": SHEET_TYPE}),
            ):
                element = doc.createElement(tag)
                for key, value in attrs.items():
                    element.setAttribute(key, value)
                parent.appendChild(element)
            result.writestr(part, sheet_xml(table))

        for entry in source.infolist():
            docs = {BOOK: workbook, RELS: rels, TYPES: types}
            contents = docs[entry.filename].toxml(encoding="utf-8") if entry.filename in docs else source.read(entry)
            result.writestr(entry, contents)
    return output.getvalue()


def create_extension(source, destination, backup):
    paths = [Path(path) for path in (source, destination, backup)]
    if len({path.resolve() for path in paths}) != 3 or any(path.suffix.lower() != ".xlsx" for path in paths):
        raise ValueError("source, extension and backup must be separate XLSX paths")
    source, destination, backup = paths
    if destination.exists() or backup.exists():
        raise FileExistsError("extension or backup already exists")
    original = source.read_bytes()
    extended = extension_bytes(original)
    with backup.open("xb") as file:
        file.write(original)
    with destination.open("xb") as file:
        file.write(extended)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--backup", type=Path, required=True)
    args = parser.parse_args()
    create_extension(args.source, args.output, args.backup)


if __name__ == "__main__":
    main()
