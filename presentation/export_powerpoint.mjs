import fs from "node:fs/promises";
import path from "node:path";
import { pathToFileURL } from "node:url";

const [scenePath, scriptPath, outputPath, previewDir] = process.argv.slice(2);
if (!scenePath || !scriptPath || !outputPath) {
  throw new Error("Usage: node export_powerpoint.mjs SCENE NOTES OUTPUT [PREVIEWS]");
}
const packagePath = process.env.YAMBA_ARTIFACT_TOOL;
const { Presentation, PresentationFile } = packagePath
  ? await import(pathToFileURL(packagePath).href) : await import("@oai/artifact-tool");
const scene = JSON.parse(await fs.readFile(scenePath, "utf8"));
const script = await fs.readFile(scriptPath, "utf8");
const notesByPage = new Map(script.split(/(?=^## \d+\.)/m).slice(1).map(section => {
  const match = /^## (\d+)\. ([^\n]+)\n/.exec(section);
  return [Number(match[1]), match[2] + "\n\n" + section.slice(match[0].length).trim()];
}));
const ppt = Presentation.create({ slideSize: { width: 960, height: 540 } });
const stroke = (fill, width = 1, style = "solid") => ({ fill, width: fill === "none" ? 0 : width, style });
const position = (x, y, w, h) => ({ left: x, top: y, width: w, height: h });

function draw(slide, item, index) {
  const type = item.type;
  if (type === "gradient") {
    const [x1, y1, x2, y2] = item.line;
    slide.background.fill = {
      type: "gradient", gradientKind: "linear", angleDeg: (Math.atan2(y2-y1, x2-x1)*180/Math.PI+360)%360,
      stops: item.colors.map((color, i) => ({ color, offset: Math.round(100000*i/(item.colors.length-1)) })),
    };
    return;
  }
  if (type === "path") {
    const xs = item.points.map(point => point[1]);
    const ys = item.points.map(point => point[2]);
    const x = Math.min(...xs), y = Math.min(...ys);
    const w = Math.max(1, Math.max(...xs)-x), h = Math.max(1, Math.max(...ys)-y);
    slide.shapes.add({
      name: "Линия "+index, geometry: "custom", position: position(x, y, w, h),
      fill: "none", line: stroke(item.stroke, item.weight, item.dash.length ? "dashed" : "solid"),
      customPaths: [{ width: w, height: h, commands: item.points.map(([command, px, py]) => ({
        [command === "M" ? "moveTo" : "lineTo"]: { x: px-x, y: py-y },
      })) }],
    });
    return;
  }
  if (type === "image") {
    slide.images.add({ blob: new Uint8Array(Buffer.from(scene.images[item.asset], "base64")),
      contentType: "image/png", alt: "Декоративный мотив обложки дататона",
      position: position(item.x, item.y, item.w, item.h), fit: "contain" });
    return;
  }
  if (type === "text") {
    item.lines.forEach((line, i) => {
      if (!line) return;
      const options = item.link ? { hyperlink: { uri: item.link, isExternal: true } } : {};
      const shape = slide.shapes.add({ name: line.slice(0, 80).trim(), geometry: "textbox",
        position: position(item.x, item.y+i*item.leading, item.w+4, item.leading),
        fill: "none", line: stroke("none"), ...options });
      shape.text = line;
      shape.text.style = { typeface: item.font, fontSize: item.size, bold: item.bold, color: item.fill,
        verticalAlignment: "top", wrap: "none", autoFit: "none", insets: 0 };
    });
    return;
  }
  const geometry = type === "circle" ? "ellipse" : item.radius ? "roundRect" : "rect";
  const shape = slide.shapes.add({ name: "Фигура "+index, geometry,
    position: position(item.x, item.y, item.w, item.h), fill: item.fill, line: stroke(item.stroke) });
  if (type === "rect" && item.radius) {
    shape.adjustmentList = [{ name: "adj", formula: "val "+Math.round(100000*item.radius/Math.min(item.w,item.h)) }];
  }
}

for (const [page, objects] of scene.slides.entries()) {
  const slide = ppt.slides.add();
  objects.forEach((item, i) => draw(slide, item, i+1));
  const notes = notesByPage.get(page+1);
  if (!notes) throw new Error("Missing speaker notes for slide "+(page+1));
  slide.speakerNotes.text = notes;
}
if (previewDir) {
  await fs.mkdir(previewDir, { recursive: true });
  for (const [page, slide] of ppt.slides.items.entries()) {
    const output = await ppt.export({ slide, format: "png", scale: 1 });
    await fs.writeFile(path.join(previewDir, "slide-"+String(page+1).padStart(2,"0")+".png"),
      new Uint8Array(await output.arrayBuffer()));
  }
}
await (await PresentationFile.exportPptx(ppt)).save(outputPath);
console.log("Exported "+ppt.slides.items.length+" editable PowerPoint slides");
