"""Export the existing defense as editable SVG pages and a PowerPoint scene."""

import argparse
from base64 import b64encode
from html import escape
import io
import json
from pathlib import Path
from xml.etree.ElementTree import Element, SubElement, tostring
from zipfile import ZIP_DEFLATED, ZipFile

from PIL import Image
from reportlab.lib.colors import HexColor
from reportlab.lib.styles import ParagraphStyle
from reportlab.pdfbase.pdfmetrics import stringWidth
from reportlab.platypus import Paragraph

from build_datathon_defense import draw_deck
from build_pdf import H, ROOT, W


def hex_color(color):
    return "#" + color.hexval()[2:]


class PathRecorder:
    def __init__(self):
        self.points = []

    def moveTo(self, x, y):
        self.points.append(["M", x, H-y])

    def lineTo(self, x, y):
        self.points.append(["L", x, H-y])


class SceneRecorder:
    def __init__(self):
        self.pages, self.objects = [], []
        self.image_assets = []

    def setTitle(self, title):
        self.title = title

    def showPage(self):
        self.pages.append(self.objects)
        self.objects = []

    def setFillColor(self, color):
        self.fill = hex_color(color)

    def setFillColorRGB(self, red, green, blue):
        from reportlab.lib.colors import Color
        self.setFillColor(Color(red, green, blue))

    def setStrokeColor(self, color):
        self.stroke = hex_color(color)

    def setLineWidth(self, width):
        self.stroke_width = width

    def setDash(self, *pattern):
        self.dash = pattern

    def setFont(self, name, size):
        self.font = name, size

    @staticmethod
    def stringWidth(*args):
        return stringWidth(*args)

    def record_text(self, _, value, x, top, width, size, color, bold):
        font = "Strong" if bold else "Body"
        leading = size*1.29
        para = Paragraph(escape(value).replace("\n", "<br/>"), ParagraphStyle("p", fontName=font, fontSize=size, leading=leading))
        _, height = para.wrap(width, H)
        if top + height > H - 28:
            raise ValueError(f"Text doesn't fit: {value[:60]}")
        if para.blPara.kind == 0:
            lines = [" ".join(line[1]) for line in para.blPara.lines]
        else:
            lines = ["".join(word.text for word in line.words) for line in para.blPara.lines]
        self.objects.append({"type": "text", "x": x, "y": top, "w": width, "leading": leading,
                             "size": size, "bold": bold, "font": "Segoe UI", "fill": hex_color(color), "lines": lines})
        return height

    def drawString(self, x, y, value):
        name, size = self.font
        self.objects.append({"type": "text", "x": x, "y": H-y-size,
                             "w": stringWidth(value, name, size)+6, "leading": size*1.29,
                             "size": size, "bold": False, "font": "Courier New", "fill": self.fill, "lines": [value]})

    def rect(self, x, y, w, h, fill=False, stroke=True):
        self.roundRect(x, y, w, h, 0, fill, stroke)

    def roundRect(self, x, y, w, h, radius, fill=False, stroke=True):
        self.objects.append({"type": "rect", "x": x, "y": H-y-h, "w": w, "h": h, "radius": radius,
                             "fill": self.fill if fill else "none", "stroke": self.stroke if stroke else "none"})

    def circle(self, x, y, radius, fill=False, stroke=True):
        self.objects.append({"type": "circle", "x": x-radius, "y": H-y-radius, "w": radius*2, "h": radius*2,
                             "fill": self.fill if fill else "none", "stroke": self.stroke if stroke else "none"})

    def linearGradient(self, x1, y1, x2, y2, colors):
        self.objects.append({"type": "gradient", "colors": [hex_color(c) for c in colors],
                             "line": [x1, H-y1, x2, H-y2]})

    def beginPath(self):
        return PathRecorder()

    def line(self, x1, y1, x2, y2):
        path = self.beginPath()
        path.moveTo(x1, y1)
        path.lineTo(x2, y2)
        self.drawPath(path)

    def drawPath(self, path):
        self.objects.append({"type": "path", "points": path.points, "stroke": self.stroke,
                             "weight": getattr(self, "stroke_width", 1), "dash": getattr(self, "dash", ())})

    def drawImage(self, filename, x, y, width, height, mask=None):
        top = H-y-height
        left, lower, right, upper = max(0, x), max(0, top), min(W, x+width), min(H, top+height)
        with Image.open(filename) as im:
            crop = ((left-x)*im.width/width, (lower-top)*im.height/height,
                    (right-x)*im.width/width, (upper-top)*im.height/height)
            png = io.BytesIO()
            im.crop(crop).save(png, "PNG")
        self.image_assets.append(b64encode(png.getvalue()).decode("ascii"))
        self.objects.append({"type": "image", "x": left, "y": lower, "w": right-left, "h": upper-lower,
                             "asset": len(self.image_assets)-1})

    def linkURL(self, url, bounds):
        x, bottom, x2, top = bounds
        links = [item for item in self.objects if item["type"] == "text"
                 and x <= item["x"] < x2 and H-top <= item["y"] < H-bottom]
        for item in links:
            item["link"] = url


def svg_page(objects, images, title):
    svg = Element("svg", {"xmlns": "http://www.w3.org/2000/svg", "xmlns:xlink": "http://www.w3.org/1999/xlink",
                          "width": str(W), "height": str(H), "viewBox": f"0 0 {W} {H}"})
    SubElement(svg, "title").text = title
    for item in objects:
        kind = item["type"]
        if kind == "gradient":
            attrs = dict(zip(("x1", "y1", "x2", "y2"), map(str, item["line"]), strict=True))
            gradient = SubElement(SubElement(svg, "defs"), "linearGradient", attrs | {"id": "page-fill", "gradientUnits": "userSpaceOnUse"})
            for i, color in enumerate(item["colors"]):
                SubElement(gradient, "stop", {"offset": str(i/(len(item["colors"])-1)), "stop-color": color})
            SubElement(svg, "rect", {"width": str(W), "height": str(H), "fill": "url(#page-fill)"})
        elif kind in ("rect", "circle", "image"):
            geom = {key: str(item[key]) for key in ("x", "y", "w", "h")}
            geom.update(width=geom.pop("w"), height=geom.pop("h"))
            if kind == "rect":
                SubElement(svg, "rect", geom | {"rx": str(item["radius"]), "fill": item["fill"], "stroke": item["stroke"]})
            elif kind == "circle":
                radius = item["w"]/2
                SubElement(svg, "circle", {"cx": str(item["x"]+radius), "cy": str(item["y"]+radius), "r": str(radius),
                                           "fill": item["fill"], "stroke": item["stroke"]})
            else:
                SubElement(svg, "image", geom | {"xlink:href": "data:image/png;base64,"+images[item["asset"]]})
        elif kind == "path":
            style = {"d": " ".join(f"{cmd} {x} {y}" for cmd, x, y in item["points"]),
                     "fill": "none", "stroke": item["stroke"], "stroke-width": str(item["weight"])}
            if item["dash"]:
                style["stroke-dasharray"] = ",".join(map(str, item["dash"]))
            SubElement(svg, "path", style)
        elif kind == "text":
            parent = SubElement(svg, "a", {"xlink:href": item["link"]}) if "link" in item else svg
            attrs = {"x": str(item["x"]), "fill": item["fill"], "font-size": str(item["size"]),
                     "font-family": item["font"], "font-weight": "bold" if item["bold"] else "normal"}
            label = SubElement(parent, "text", attrs)
            for i, line in enumerate(item["lines"]):
                SubElement(label, "tspan", {"x": str(item["x"]), "y": str(item["y"]+item["size"]+i*item["leading"])}).text = line
    return tostring(svg, encoding="utf-8", xml_declaration=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scene", required=True, type=Path)
    parser.add_argument("--svg-zip", type=Path, default=ROOT/"presentation/yambda-datathon-svg.zip")
    args = parser.parse_args()
    recorder = SceneRecorder()
    draw_deck(recorder)
    args.scene.write_text(json.dumps({"slides": recorder.pages, "images": recorder.image_assets}, ensure_ascii=False), encoding="utf-8")
    with ZipFile(args.svg_zip, "w", compression=ZIP_DEFLATED) as archive:
        for i, objects in enumerate(recorder.pages, 1):
            archive.writestr(f"slide-{i:02d}.svg", svg_page(objects, recorder.image_assets, f"{recorder.title} · {i}"))
    print(f"Exported {len(recorder.pages)} editable SVG pages.")


if __name__ == "__main__":
    main()
