// Draws a set of SVGs with the real sharp and with ours: the sizes must agree, and the pixels nearly.
//   node tests/sharp_svgs.mjs [-v] [--sheet out.png] [name...]
// librsvg's curves and letters are its own, so what is asked for is closeness: see `allowed` below.
import { createRequire } from 'node:module';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { drawings } from './sharp_svg_set.mjs';

const root = path.dirname(path.dirname(fileURLToPath(import.meta.url)));
const real = createRequire(`${process.env.SHARP_REF ?? `${process.env.HOME}/ti/sharp-ref`}/`)('sharp');
const ours = createRequire(import.meta.url)(path.join(root, 'bindings/node'));

const args = process.argv.slice(2);
const loud = args.includes('-v');
const at = args.indexOf('--sheet');
const sheet = at < 0 ? null : args[at + 1];
const names = args.filter((a, i) => !a.startsWith('-') && (at < 0 || i !== at + 1));

const draw = async (sharp, { svg, density, stylesheet }) => {
  const options = { ...(density ? { density } : {}), ...(stylesheet ? { svg: { stylesheet } } : {}) };
  try {
    const { data, info } = await sharp(Buffer.from(svg), options).ensureAlpha().raw().toBuffer({ resolveWithObject: true });
    return { data, w: info.width, h: info.height };
  } catch (e) {
    return { error: e.message };
  }
};

// Both over white and over black, so that a wrong alpha shows. In levels of 255: the mean over the
// picture, and the share of pixels that are more than 32 off.
const distance = (a, b) => {
  let sum = 0;
  let far = 0;
  let most = 0;
  for (let i = 0; i < a.length; i += 4) {
    let worst = Math.abs(a[i + 3] - b[i + 3]);
    for (let c = 0; c < 3; c++) {
      const [x, y] = [a[i + c] * a[i + 3], b[i + c] * b[i + 3]];
      worst = Math.max(worst, Math.abs(x - y) / 255, Math.abs(x - y - 255 * (a[i + 3] - b[i + 3])) / 255);
    }
    sum += worst;
    most = Math.max(most, worst);
    if (worst > 32) far++;
  }
  return { mean: sum / (a.length / 4), far: far / (a.length / 4), most };
};

let bad = 0;
const pictures = [];
for (const d of drawings) {
  if (names.length && !names.some((n) => d.name.includes(n))) continue;
  const [a, b] = [await draw(real, d), await draw(ours, d)];
  // `mean` and the share of far pixels, unless the drawing says otherwise.
  const [mean, far] = d.allowed ?? [0.7, 0.007];
  let line;
  let fine;
  if (a.error || b.error) {
    fine = Boolean(a.error) === Boolean(b.error);
    line = `real: ${a.error ?? 'drawn'}; ours: ${b.error ?? 'drawn'}`;
  } else if (a.w !== b.w || a.h !== b.h) {
    fine = false;
    line = `real is ${a.w}x${a.h}, ours ${b.w}x${b.h}`;
  } else {
    const off = distance(a.data, b.data);
    fine = off.mean <= mean && off.far <= far;
    line = `mean ${off.mean.toFixed(3)}, far ${(off.far * 100).toFixed(2)}%, most ${off.most.toFixed(0)}`;
  }
  if (!fine) bad++;
  if (!fine || loud) console.log(`${fine ? 'ok  ' : 'BAD '} ${d.name}: ${line}`);
  if (sheet && a.data && b.data) pictures.push([a, b]);
}

if (sheet) {
  const layers = [];
  let [x, y, tall, width, height] = [0, 0, 0, 0, 0];
  for (const [a, b] of pictures) {
    if (x > 0 && x + a.w + b.w > 1500) { x = 0; y += tall + 6; tall = 0; }
    for (const p of [a, b]) {
      layers.push({ input: p.data, raw: { width: p.w, height: p.h, channels: 4 }, left: x, top: y });
      x += p.w + (p === a ? 2 : 14);
      tall = Math.max(tall, p.h);
    }
    [width, height] = [Math.max(width, x), Math.max(height, y + tall)];
  }
  const canvas = { width, height, channels: 3, background: '#fff' };
  await real({ create: canvas }).composite(layers).png().toFile(sheet);
}
console.log(bad ? `${bad} drawings are off` : 'all drawings agree');
process.exit(bad ? 1 : 0);
