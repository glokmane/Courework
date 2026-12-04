import re
import xml.etree.ElementTree as ET
from zipfile import ZipFile

DRAWING = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
PACKAGE = "{http://schemas.openxmlformats.org/package/2006/relationships}"
OFFICE = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
PRESENTATION = "{http://schemas.openxmlformats.org/presentationml/2006/main}"


def read_slides(path):
    with ZipFile(path) as archive:
        relationships = ET.fromstring(archive.read("ppt/_rels/presentation.xml.rels"))
        members = {}
        for item in relationships.findall(PACKAGE + "Relationship"):
            target = item.get("Target", "")
            if re.fullmatch(r"(?:/ppt/)?slides/slide\d+\.xml", target):
                members[item.get("Id")] = "ppt/" + target.removeprefix("/ppt/")
        deck = ET.fromstring(archive.read("ppt/presentation.xml"))
        slides = []
        for slide in deck.findall(f"{PRESENTATION}sldIdLst/{PRESENTATION}sldId"):
            member = members.get(slide.get(OFFICE + "id"))
            if member is None:
                slides.append("")
                continue
            contents = ET.fromstring(archive.read(member))
            paragraphs = []
            for paragraph in contents.iter(DRAWING + "p"):
                text = "".join(node.text or "" for node in paragraph.iter(DRAWING + "t"))
                if text.strip():
                    paragraphs.append(text.strip())
            slides.append("\n".join(paragraphs))
        return slides
