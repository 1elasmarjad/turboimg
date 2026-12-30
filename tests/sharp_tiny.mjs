// Runs every kind of job on pictures from 1x1 to 17x17 pixels, in our package and in the real sharp.
//
//   node tests/sharp_tiny.mjs [words] [--each]
//
// Tiny pictures are where averages divide by nothing and tables come out empty. Jobs that keep every pixel have
// to match to a rounding step. Files that lose something may differ, but have to be as close to the original as sharp's.
// SHARP_REF (default ~/ti/sharp-ref/node_modules/sharp) is the real sharp: a judge, for tests only.

import { createRequire } from 'node:module';
import { homedir } from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const require = createRequire(import.meta.url);
const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const ours = require(path.join(root, 'bindings/node'));
const real = require(process.env.SHARP_REF || path.join(homedir(), 'ti/sharp-ref/node_modules/sharp'));

const exact = {
  raw: (s) => s, png: (s) => s.png(), 'webp lossless': (s) => s.webp({ lossless: true }), jpeg: (s) => s.jpeg(),
  mozjpeg: (s) => s.jpeg({ mozjpeg: true }), 'jpeg 4:4:4': (s) => s.jpeg({ chromaSubsampling: '4:4:4' }),
  'tiff lzw': (s) => s.tiff({ compression: 'lzw' }), 'tiff jpeg': (s) => s.tiff({ compression: 'jpeg' }),
  blur: (s) => s.blur(), 'blur 3': (s) => s.blur(3), sharpen: (s) => s.sharpen(), 'sharpen 2': (s) => s.sharpen({ sigma: 2 }),
  median: (s) => s.median(3), dilate: (s) => s.dilate(1), erode: (s) => s.erode(1), 'rotate 33': (s) => s.rotate(33),
  'rotate 90': (s) => s.rotate(90), enlarge: (s) => s.resize(23, 11, { fit: 'fill' }), 'to 1x1': (s) => s.resize(1, 1),
  '2 wide': (s) => s.resize({ width: 2 }), nearest: (s) => s.resize(7, 5, { kernel: 'nearest', fit: 'fill' }),
  attention: (s) => s.resize(2, 1, { position: 'attention' }), entropy: (s) => s.resize(1, 2, { position: 'entropy' }),
  contain: (s) => s.resize(8, 3, { fit: 'contain' }), mirror: (s) => s.extend({ top: 1, left: 2, bottom: 1, right: 1, extendWith: 'mirror' }),
  normalise: (s) => s.normalise(), clahe: (s) => s.clahe({ width: 3, height: 3 }), trim: (s) => s.trim(),
  convolve: (s) => s.convolve({ width: 3, height: 3, kernel: [0, 1, 0, 1, -4, 1, 0, 1, 0] }),
  affine: (s) => s.affine([[1, 0.3], [0.1, 0.7]]), modulate: (s) => s.modulate({ hue: 70, saturation: 1.4 }),
  gamma: (s) => s.gamma(), greyscale: (s) => s.greyscale(), negate: (s) => s.negate(), threshold: (s) => s.threshold(),
};
const lossy = {
  'png palette': (s) => s.png({ palette: true }), 'png 4 colours': (s) => s.png({ colours: 4 }), 'png quality 50': (s) => s.png({ quality: 50 }),
  'png quality 5': (s) => s.png({ quality: 5, effort: 1 }), gif: (s) => s.gif(), 'gif 2 colours': (s) => s.gif({ colours: 2, dither: 0 }),
  webp: (s) => s.webp(), 'webp effort 0': (s) => s.webp({ effort: 0 }), 'webp effort 6': (s) => s.webp({ effort: 6, quality: 50 }),
  'webp nearLossless': (s) => s.webp({ nearLossless: true, quality: 20 }),
};

let seed = 5;
const random = () => (seed = (seed * 1103515245 + 12345) & 0x7fffffff) / 0x7fffffff;
const sources = [];
const sizes = [[1, 40], [40, 1], [1, 17], [17, 1], [16, 16], [17, 17]];
for (let w = 1; w <= 9; w++) for (let h = 1; h <= 9; h++) if (w * h <= 24 || w === h) sizes.push([w, h]);
for (const [width, height] of sizes) {
  for (const channels of [1, 2, 3, 4]) {
    for (const flat of [false, true]) {
      const data = Buffer.alloc(width * height * channels);
      for (let i = 0; i < data.length; i++) data[i] = flat ? [200, 30, 90, 128][i % channels] : random() * 256;
      sources.push({ name: `${width}x${height}x${channels}${flat ? ' flat' : ''}`, data, raw: { width, height, channels } });
    }
  }
}

const words = process.argv.slice(2);
const each = words.includes('--each') && words.splice(words.indexOf('--each'), 1);
const attempt = async (sharp, make, { data, raw }) => {
  try { return await make(sharp(data, { raw })).toBuffer({ resolveWithObject: true }); } catch (error) { return error.message.split('\n')[0]; }
};
// The real sharp reads both files back, always as RGBA over grey, so that hidden colours don't count.
const seen = (b) => real(b).toColourspace('srgb').flatten({ background: '#808080' }).removeAlpha().raw().toBuffer();
const pixels = ({ data, info }) => (info.format === 'raw' ? { data, info } : real(data).raw().toBuffer({ resolveWithObject: true }));

let bad = 0;
for (const [name, make] of Object.entries({ ...exact, ...lossy })) {
  if (words.length && !words.some((w) => name.includes(w))) continue;
  const wrong = [];
  const lost = [0, 0];
  for (const source of sources) {
    const [a, b] = await Promise.all([attempt(real, make, source), attempt(ours, make, source)]);
    if (typeof a === 'string' || typeof b === 'string') {
      if (typeof a !== typeof b) wrong.push(`${source.name}: sharp ${typeof a === 'string' ? a : 'works'}, ours ${typeof b === 'string' ? b : 'works'}`);
    } else if (exact[name]) {
      const [x, y] = await Promise.all([pixels(a), pixels(b)]);
      const shape = ({ info }) => `${info.width}x${info.height}x${info.channels}`;
      const n = x.info.channels;
      let gap = 0;
      for (let i = 0; i < x.data.length && shape(x) === shape(y); i++) {
        // One rounding step, which dividing by the pixel's alpha afterwards makes larger.
        const step = n % 2 ? 1 : Math.ceil(255 / Math.max(x.data[i - (i % n) + n - 1], 1));
        const off = Math.abs(x.data[i] - y.data[i]);
        if (off > step) gap = Math.max(gap, off);
      }
      if (shape(x) !== shape(y) || gap) wrong.push(`${source.name}: ${shape(x)} and ${shape(y)}, ${gap} apart`);
    } else {
      const before = await seen(await real(source.data, { raw: source.raw }).png().toBuffer());
      for (const [k, file] of [a, b].entries()) {
        const after = await seen(file.data);
        for (let i = 0; i < before.length; i++) lost[k] += (after[i] - before[i]) ** 2 / before.length / sources.length;
      }
    }
  }
  if (lost[1] > lost[0] * 1.1 + 0.5) wrong.push(`mean squared error ${lost[1].toFixed(1)}, sharp's ${lost[0].toFixed(1)}`);
  if (wrong.length) bad++;
  const note = lossy[name] ? `  mean squared error: sharp ${lost[0].toFixed(1)}, ours ${lost[1].toFixed(1)}` : '';
  if (wrong.length || each) console.log(`${name.padEnd(18)} ${wrong.length ? `${wrong.length} WRONG` : 'fine'}${note}`);
  for (const w of wrong.slice(0, 5)) console.log(`    ${w}`);
}
console.log(`${sources.length} pictures; ${bad} jobs with something wrong`);
process.exitCode = bad ? 1 : 0;
