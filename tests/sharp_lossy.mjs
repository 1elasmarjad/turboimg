// Compares files that lose something with the real sharp's: how large they are, and how close to the original.
//
//   node tests/sharp_lossy.mjs [words] [--each]
//
// Words filter the cases by name; --each lists every picture. PHOTOS may name a folder of pictures to use
// instead of the few from sharp's own tests. Exits with 1 if a case is worse than the limits at the end.

import { readdirSync } from 'node:fs';
import { createRequire } from 'node:module';
import { homedir } from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const require = createRequire(import.meta.url);
const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const ours = require(path.join(root, 'bindings/node'));
const real = require(process.env.SHARP_REF || path.join(homedir(), 'ti/sharp-ref/node_modules/sharp'));
const fixtures = path.join(process.env.SHARP_SRC || path.join(homedir(), 'ti/sharp-src'), 'test/fixtures');
const pictures = process.env.PHOTOS
  ? readdirSync(process.env.PHOTOS).sort().map((f) => path.join(process.env.PHOTOS, f))
  : ['2569067123_aca715a2ee_o.jpg', 'Landscape_1.jpg', 'concert.jpg', 'flowers.jpeg', 'Flag_of_the_Netherlands.png', 'test-pattern.png'].map((f) => path.join(fixtures, f));

const cases = {
  'png palette': (s) => s.png({ palette: true }),
  'png 16 colours': (s) => s.png({ colours: 16 }),
  'png no dither': (s) => s.png({ palette: true, dither: 0 }),
  gif: (s) => s.gif(),
};
for (const quality of [20, 60, 80]) cases[`png quality ${quality}`] = (s) => s.png({ quality });
for (const quality of [30, 80, 95]) cases[`webp quality ${quality}`] = (s) => s.webp({ quality });
for (const effort of [5, 6]) cases[`webp effort ${effort}`] = (s) => s.webp({ effort });
for (const quality of [80, 40]) cases[`webp nearLossless ${quality}`] = (s) => s.webp({ nearLossless: true, quality });

const words = process.argv.slice(2);
const each = words.includes('--each') && words.splice(words.indexOf('--each'), 1);
const psnr = (a, b) => {
  let sum = 0;
  for (let i = 0; i < a.length; i++) sum += (a[i] - b[i]) ** 2;
  return 10 * Math.log10((65025 * a.length) / Math.max(sum, a.length * 6.5e-6));
};
const mean = (list) => list.reduce((a, b) => a + b, 0) / list.length;

const sources = [];
for (const f of pictures) {
  const { data, info } = await real(f).resize(1000, 1000, { fit: 'inside', withoutEnlargement: true }).toColourspace('srgb').removeAlpha().raw().toBuffer({ resolveWithObject: true });
  sources.push({ name: path.basename(f), data, raw: { width: info.width, height: info.height, channels: info.channels } });
}
let bad = 0;
console.log(`${'case'.padEnd(22)}  total  worst   PSNR sharp   ours  worst`);
for (const [name, make] of Object.entries(cases)) {
  if (words.length && !words.some((w) => name.includes(w))) continue;
  const rows = [];
  for (const { name: picture, data, raw } of sources) {
    const [a, b] = [await make(real(data, { raw })).toBuffer(), await make(ours(data, { raw })).toBuffer()];
    // The real sharp reads both files back.
    const [x, y] = await Promise.all([a, b].map((f) => real(f).toColourspace('srgb').removeAlpha().raw().toBuffer()));
    rows.push([b.length / a.length, psnr(data, x), psnr(data, y), a.length, b.length]);
    if (each) console.log(`  ${picture.padEnd(34)} ${rows.at(-1).map((v) => +v.toFixed(3)).join('  ')}`);
  }
  const [want, got, theirs, own] = [1, 2, 3, 4].map((k) => mean(rows.map((r) => r[k])));
  const size = own / theirs; // of all files together, or one of 60 bytes would count like a photograph
  const worst = Math.max(...rows.map((r) => r[0]));
  const lost = Math.min(...rows.map((r) => r[2] - r[1]));
  const fine = size < 1.05 && got > want - 0.5;
  if (!fine) bad++;
  console.log(`${name.padEnd(22)} ${size.toFixed(3)}  ${worst.toFixed(3)}  ${want.toFixed(2).padStart(10)} ${got.toFixed(2).padStart(6)}  ${lost.toFixed(2).padStart(5)}${fine ? '' : '   WORSE'}`);
}
console.log(`\n${bad} cases worse than sharp by more than 5% in size or 0.5 dB in quality`);
process.exitCode = bad ? 1 : 0;
