// Our JPEG files against the real sharp's, byte for byte. First over every small size and the options that
// change the layout of blocks: both must make the same choices at the right and bottom edges. Then from
// JPEG to JPEG, where pixels may go straight from the decoder to the resizer to the encoder.
//
//   node tests/sharp_jpegs.mjs
//
// SHARP_REF (default ~/ti/sharp-ref/node_modules/sharp) is the real sharp: a judge, for tests only.

import { createRequire } from 'node:module';
import { homedir } from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const require = createRequire(import.meta.url);
const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const ours = require(path.join(root, 'bindings/node'));
const real = require(process.env.SHARP_REF || path.join(homedir(), 'ti/sharp-ref/node_modules/sharp'));
const at = (name) => path.join(process.env.SHARP_SRC || path.join(homedir(), 'ti/sharp-src'), 'test/fixtures', name);
const photo = at('2569067123_aca715a2ee_o.jpg');
real.cache(false);

const kinds = {
  plain: { channels: 3 },
  'full chroma': { channels: 3, chromaSubsampling: '4:4:4' },
  progressive: { channels: 3, progressive: true },
  'fixed tables': { channels: 3, optimiseCoding: false, quality: 95 },
  grey: { channels: 1, quality: 40 },
  trellis: { channels: 3, trellisQuantisation: true },
  mozjpeg: { channels: 3, mozjpeg: true },
  'mozjpeg, grey': { channels: 1, mozjpeg: true, quality: 95 }
};

let bad = 0;
for (const [name, { channels, ...options }] of Object.entries(kinds)) {
  const wrong = [];
  for (let width = 1; width <= 34; width++) {
    for (let height = 1; height <= 34; height++) {
      const cut = real(photo).extract({ left: 1000, top: 800, width, height });
      const data = await (channels === 1 ? cut.greyscale() : cut).raw().toBuffer();
      const [a, b] = await Promise.all([ours, real].map((s) => s(data, { raw: { width, height, channels } }).jpeg(options).toBuffer()));
      if (!a.equals(b)) wrong.push(`${width}x${height}`);
    }
  }
  bad += wrong.length;
  console.log(`${name.padEnd(14)} ${wrong.length ? `${wrong.length} differ: ${wrong.slice(0, 8).join(' ')}` : 'the same at 1156 sizes'}`);
}

// Everything that comes after or before a resize, alone and with one: the pixels must be back in their
// usual form by the time any step needs that.
const steps = {
  nothing: (s) => s, flip: (s) => s.flip(), flop: (s) => s.flop(), 'turn 90': (s) => s.rotate(90), 'turn 180': (s) => s.rotate(180),
  'turn 270 flip': (s) => s.rotate(270).flip(), 'turn 7': (s) => s.rotate(7), 'auto orient': (s) => s.autoOrient(), 'orient and turn': (s) => s.autoOrient().rotate(90).flop(),
  extract: (s) => s.extract({ left: 11, top: 13, width: 55, height: 47 }), extend: (s) => s.extend(5), trim: (s) => s.trim(), affine: (s) => s.affine([1, 0.2, 0, 1]),
  blur: (s) => s.blur(2), sharpen: (s) => s.sharpen(), median: (s) => s.median(3), threshold: (s) => s.threshold(100), gamma: (s) => s.gamma(), negate: (s) => s.negate(),
  normalise: (s) => s.normalise(), linear: (s) => s.linear(1.2, -4), clahe: (s) => s.clahe({ width: 20, height: 20 }), grey: (s) => s.greyscale(), tint: (s) => s.tint('#8040c0'),
  modulate: (s) => s.modulate({ saturation: 0.5 }), hue: (s) => s.modulate({ hue: 40 }), recomb: (s) => s.recomb([[0, 1, 0], [1, 0, 0], [0, 0, 1]]), dilate: (s) => s.dilate(1), erode: (s) => s.erode(1),
  channel: (s) => s.extractChannel('green'), alpha: (s) => s.ensureAlpha(0.5), 'no alpha': (s) => s.removeAlpha(), flatten: (s) => s.flatten({ background: 'red' }), unflatten: (s) => s.unflatten(),
  convolve: (s) => s.convolve({ width: 3, height: 3, kernel: [1, 2, 1, 2, 4, 2, 1, 2, 1] }), composite: (s) => s.composite([{ input: { create: { width: 9, height: 9, channels: 4, background: '#f008' } } }]),
  boolean: (s) => s.bandbool('and'), nearest: (s) => s.resize(170, null, { kernel: 'nearest' }), metadata: (s) => s.keepMetadata(), p3: (s) => s.withIccProfile('p3'), wide: (s) => s.pipelineColourspace('rgb16'), quality: (s) => s.jpeg({ quality: 33, progressive: true }),
  cover: (s) => s.resize(200, 80, { position: 'north' }), attention: (s) => s.resize(90, 200, { position: 'attention' }), contain: (s) => s.resize(200, 200, { fit: 'contain', background: 'blue' })
};
const files = ['Landscape_1.jpg', 'Landscape_6.jpg', 'Portrait_5.jpg', 'Portrait_8.jpg', 'flowers.jpeg', 'testimgl.jpg', 'gamma_dalai_lama_gray.jpg', 'Channel_digital_image_CMYK_color.jpg'];
const sizes = { whole: (s) => s, smaller: (s) => s.resize(150), larger: (s) => s.resize(700), wider: (s) => s.resize(700, 90, { fit: 'fill' }) };
const answer = async (s, file, ...work) => {
  try { return await work.reduce((im, f) => f(im), s(at(file)).jpeg()).toBuffer(); } catch (err) { return Buffer.from('failed'); }
};
// Some steps are known to round a few samples the other way, and profiles are written with other words. Then the
// pixels must be one apart at most.
const close = async (file, ...work) => {
  const [a, b] = await Promise.all([ours, real].map((s) => answer(s, file, ...work, (im) => im.raw())));
  return a.length === b.length && a.every((v, i) => Math.abs(v - b[i]) <= 1);
};
for (const [size, resize] of Object.entries(sizes)) {
  const wrong = [];
  let count = 0;
  let near = 0;
  for (const [name, step] of Object.entries(steps)) {
    for (const file of files) {
      const [a, b] = await Promise.all([ours, real].map((s) => answer(s, file, resize, step)));
      count++;
      if (a.equals(b)) continue;
      if (await close(file, resize, step)) near++; else wrong.push(`${name} of ${file}`);
    }
  }
  bad += wrong.length;
  console.log(`${size.padEnd(14)} ${wrong.length ? `${wrong.length} of ${count} differ: ${wrong.join('; ')}` : `the same in ${count - near} jobs, within one step in ${near}`}`);
}

// The ways to a smaller file, over whole pictures: every choice of the search for scans comes up here.
const smaller = {
  deringing: { overshootDeringing: true }, 'best scans': { optimiseScans: true }, trellis: { trellisQuantisation: true }, 'trellis, progressive': { trellisQuantisation: true, progressive: true },
  ...Object.fromEntries([30, 50, 80, 95, 100].map((quality) => [`mozjpeg ${quality}`, { mozjpeg: true, quality, chromaSubsampling: quality > 90 ? '4:4:4' : '4:2:0' }]))
};
const photos = ['2569067123_aca715a2ee_o.jpg', 'flowers.jpeg', 'testimgl.jpg', 'gamma_dalai_lama_gray.jpg', 'Channel_digital_image_CMYK_color.jpg', 'blackbug.png'];
const wrong = [];
for (const [name, options] of Object.entries(smaller)) {
  for (const file of photos) {
    const { data, info: { width, height, channels } } = await real(at(file)).resize({ width: 1100, withoutEnlargement: true }).flatten({ background: 'white' }).raw().toBuffer({ resolveWithObject: true });
    const [a, b] = await Promise.all([ours, real].map((s) => s(data, { raw: { width, height, channels } }).jpeg(options).toBuffer()));
    if (!a.equals(b)) wrong.push(`${name} of ${file} (${a.length} against ${b.length} bytes)`);
  }
}
bad += wrong.length;
console.log(`${'small files'.padEnd(14)} ${wrong.length ? `${wrong.length} differ: ${wrong.join('; ')}` : `the same in ${Object.keys(smaller).length * photos.length} jobs`}`);
process.exitCode = bad ? 1 : 0;
