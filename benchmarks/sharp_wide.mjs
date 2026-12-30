// Looks for jobs where our Node package is slower than the real sharp: every kind of job, on three sizes of picture.
//
//   node benchmarks/sharp_wide.mjs [words] [--ms N] [--rounds N] [--all]
//
// Each engine runs in processes of its own, in turns, one job after another. A time is the best round's median.
// Prints the jobs with a gain under 1.2, or every one with --all.

import { execFileSync } from 'node:child_process';
import { createRequire } from 'node:module';
import { homedir } from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const require = createRequire(import.meta.url);
const here = fileURLToPath(import.meta.url);
const REAL = process.env.SHARP_REF || path.join(homedir(), 'ti/sharp-ref/node_modules/sharp');
const OURS = path.join(path.dirname(here), '../bindings/node');
const photo = path.join(process.env.SHARP_SRC || path.join(homedir(), 'ti/sharp-src'), 'test/fixtures/2569067123_aca715a2ee_o.jpg');
const flag = (name, other) => (process.argv.includes(name) ? Number(process.argv[process.argv.indexOf(name) + 1]) : other);
const words = process.argv.slice(2).filter((a, i, all) => !a.startsWith('--') && !['--ms', '--rounds'].includes(all[i - 1]));

const outputs = {
  raw: (s) => s.raw(), jpeg: (s) => s.jpeg(), 'jpeg q95 444': (s) => s.jpeg({ quality: 95, chromaSubsampling: '4:4:4' }), 'jpeg progressive': (s) => s.jpeg({ progressive: true }),
  mozjpeg: (s) => s.jpeg({ mozjpeg: true }), png: (s) => s.png(), 'png level 9': (s) => s.png({ compressionLevel: 9 }), 'png level 1': (s) => s.png({ compressionLevel: 1 }),
  'png palette': (s) => s.png({ palette: true }), 'png quality 60': (s) => s.png({ quality: 60 }), 'png interlaced': (s) => s.png({ progressive: true }), gif: (s) => s.gif(),
  webp: (s) => s.webp(), 'webp effort 0': (s) => s.webp({ effort: 0 }), 'webp effort 6': (s) => s.webp({ effort: 6 }), 'webp lossless': (s) => s.webp({ lossless: true }),
  'webp nearLossless': (s) => s.webp({ nearLossless: true }), tiff: (s) => s.tiff(), 'tiff lzw': (s) => s.tiff({ compression: 'lzw' }), 'tiff deflate': (s) => s.tiff({ compression: 'deflate' }), 'tiff none': (s) => s.tiff({ compression: 'none' }),
};
const steps = {
  'resize half': (s, w) => s.resize(w >> 1), 'resize to 32': (s) => s.resize(32), 'enlarge 1.5x': (s, w) => s.resize(Math.round(w * 1.5)), 'resize nearest': (s, w) => s.resize(w >> 1, null, { kernel: 'nearest' }),
  'resize mitchell': (s, w) => s.resize(w >> 1, null, { kernel: 'mitchell' }), 'resize contain': (s, w) => s.resize(w >> 1, w >> 1, { fit: 'contain' }), attention: (s, w) => s.resize(w >> 1, w >> 2, { position: 'attention' }),
  entropy: (s, w) => s.resize(w >> 1, w >> 2, { position: 'entropy' }), extract: (s, w) => s.extract({ left: 3, top: 3, width: w >> 1, height: w >> 2 }), extend: (s) => s.extend(20), 'extend mirror': (s) => s.extend({ top: 9, left: 9, extendWith: 'mirror' }),
  trim: (s) => s.trim(), flip: (s) => s.flip(), flop: (s) => s.flop(), 'rotate 90': (s) => s.rotate(90), 'rotate 180': (s) => s.rotate(180), 'rotate 10': (s) => s.rotate(10), affine: (s) => s.affine([[1, 0.3], [0.1, 0.7]]),
  'blur fast': (s) => s.blur(), 'blur 1': (s) => s.blur(1), 'blur 10': (s) => s.blur(10), sharpen: (s) => s.sharpen(), 'sharpen 2': (s) => s.sharpen({ sigma: 2 }), 'median 3': (s) => s.median(3), 'median 5': (s) => s.median(5),
  dilate: (s) => s.dilate(2), erode: (s) => s.erode(2), convolve: (s) => s.convolve({ width: 3, height: 3, kernel: [0, 1, 0, 1, -4, 1, 0, 1, 0] }), greyscale: (s) => s.greyscale(), negate: (s) => s.negate(), normalise: (s) => s.normalise(),
  clahe: (s) => s.clahe({ width: 16, height: 16 }), gamma: (s) => s.gamma(), linear: (s) => s.linear(1.2, -10), recomb: (s) => s.recomb([[0.3, 0.6, 0.1], [0.2, 0.7, 0.1], [0.2, 0.6, 0.2]]), modulate: (s) => s.modulate({ brightness: 1.1, saturation: 1.3, hue: 20 }),
  tint: (s) => s.tint('#ff8800'), threshold: (s) => s.threshold(), ensureAlpha: (s) => s.ensureAlpha(0.5), extractChannel: (s) => s.extractChannel(1), 'toColourspace lab': (s) => s.toColourspace('lab'), 'cmyk jpeg': (s) => s.toColourspace('cmyk').jpeg(),
  bandbool: (s) => s.bandbool('and'), composite: (s) => s.composite([{ input: { create: { width: 16, height: 16, channels: 4, background: '#f008' } }, tile: true }]), 'composite multiply': (s) => s.composite([{ input: { create: { width: 16, height: 16, channels: 4, background: '#f008' } }, blend: 'multiply', gravity: 'centre' }]),
};
const inputs = ['jpeg', 'jpeg progressive', 'png', 'png palette', 'gif', 'webp', 'webp lossless', 'tiff lzw', 'tiff none'];

async function engine(module, ms) {
  const sharp = require(module);
  const judge = require(REAL);
  const out = {};
  const time = async (name, run) => {
    if (words.length && !words.some((w) => name.includes(w))) return;
    const took = [];
    try {
      await run();
      for (let spent = 0; spent < ms || took.length < 4;) {
        const t = process.hrtime.bigint();
        await run();
        took.push(Number(process.hrtime.bigint() - t) / 1e6);
        spent += took.at(-1);
      }
    } catch (error) { out[name] = error.message; return; }
    out[name] = took.sort((a, b) => a - b)[took.length >> 1];
  };
  for (const w of [64, 640, 2000]) {
    const { data, info } = await judge(photo).resize(w).raw().toBuffer({ resolveWithObject: true });
    const raw = { width: info.width, height: info.height, channels: info.channels };
    const alpha = await judge(data, { raw }).ensureAlpha(0.6).raw().toBuffer();
    for (const [name, save] of Object.entries(outputs)) {
      await time(`${w}: write ${name}`, () => save(sharp(data, { raw })).toBuffer());
      if (/^(raw|png|webp|webp lossless|gif|png palette)$/.test(name)) await time(`${w}: write ${name}, alpha`, () => save(sharp(alpha, { raw: { ...raw, channels: 4 } })).toBuffer());
    }
    for (const [name, step] of Object.entries(steps)) {
      await time(`${w}: ${name}`, () => step(sharp(data, { raw }), w).toBuffer());
      await time(`${w}: ${name}, alpha`, () => step(sharp(alpha, { raw: { ...raw, channels: 4 } }), w).toBuffer());
    }
    for (const name of inputs) {
      const file = await outputs[name](judge(data, { raw })).toBuffer();
      await time(`${w}: read ${name}`, () => sharp(file).raw().toBuffer());
      await time(`${w}: read ${name}, metadata`, () => sharp(file).metadata());
      await time(`${w}: read ${name}, stats`, () => sharp(file).stats());
      await time(`${w}: read ${name}, thumbnail`, () => sharp(file).resize(48).jpeg().toBuffer());
    }
  }
  process.stdout.write(JSON.stringify(out));
}

if (process.env.WIDE_ENGINE) {
  await engine(process.env.WIDE_ENGINE, flag('--ms', 15));
} else {
  const best = [{}, {}];
  for (let r = 0; r < flag('--rounds', 2); r++) {
    for (const [k, module] of [REAL, OURS].entries()) {
      const got = JSON.parse(execFileSync(process.execPath, [here, ...process.argv.slice(2)], { env: { ...process.env, WIDE_ENGINE: module }, maxBuffer: 1 << 26 }));
      for (const [name, v] of Object.entries(got)) best[k][name] = typeof v === 'number' ? Math.min(best[k][name] ?? Infinity, v) : v;
    }
  }
  const rows = Object.keys(best[0]).filter((n) => typeof best[0][n] === 'number' && typeof best[1][n] === 'number').map((n) => ({ name: n, sharp: best[0][n], ours: best[1][n], gain: best[0][n] / best[1][n] }));
  rows.sort((a, b) => a.gain - b.gain);
  for (const r of rows) if (process.argv.includes('--all') || r.gain < 1.2) console.log(`${r.name.padEnd(44)} ${r.sharp.toFixed(3).padStart(10)} ${r.ours.toFixed(3).padStart(10)} ${r.gain.toFixed(2).padStart(8)}x`);
  const failed = Object.keys(best[0]).filter((n) => typeof best[0][n] !== 'number' || typeof best[1][n] !== 'number');
  for (const n of failed) console.log(`${n}: ${best[0][n]} | ${best[1][n]}`);
  const mean = Math.exp(rows.reduce((s, r) => s + Math.log(r.gain), 0) / rows.length);
  console.log(`${rows.length} jobs, ${rows.filter((r) => r.gain < 1).length} slower than sharp, geometric mean ${mean.toFixed(2)}x`);
}
