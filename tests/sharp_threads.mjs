// Files our Node package writes must be the same however many threads made them.
//
//   node tests/sharp_threads.mjs
//
// Runs itself with BLOOD_THREADS=1, 3 and 24 and compares digests. The jobs also run side by side
// with others, because each then gets a smaller share of the threads.

import { execFileSync } from 'node:child_process';
import { createHash } from 'node:crypto';
import { createRequire } from 'node:module';
import { homedir } from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const here = fileURLToPath(import.meta.url);
const sharp = createRequire(import.meta.url)(path.resolve(path.dirname(here), '../bindings/node'));
const at = (name) => path.join(process.env.SHARP_SRC || path.join(homedir(), 'ti/sharp-src'), 'test/fixtures', name);
const JPG = at('2569067123_aca715a2ee_o.jpg');
const OVER = at('alpha-premultiply-1024x768-paper.png');
const GIF = at('rotating-squares.gif');
const HDR = at('gain-map.jpg');

const SVG = Buffer.from(`<svg xmlns="http://www.w3.org/2000/svg" width="1500" height="1100"><defs>
  <radialGradient id="g"><stop stop-color="gold"/><stop offset="1" stop-color="navy"/></radialGradient>
  <filter id="s"><feTurbulence baseFrequency=".02" numOctaves="3"/><feComposite operator="in" in2="SourceAlpha"/><feGaussianBlur stdDeviation="3"/></filter></defs>
  <rect width="1500" height="1100" fill="url(#g)"/><g opacity=".7"><circle cx="700" cy="500" r="380" fill="teal" filter="url(#s)"/></g>
  <text x="750" y="560" font-size="160" text-anchor="middle" stroke="#fff" stroke-width="6">Threads</text></svg>`);

const jobs = {
  svg: () => sharp(SVG).raw(),
  'svg over a photo': () => sharp(JPG).composite([{ input: SVG }]).jpeg(),
  png: () => sharp(JPG).png(),
  'png adaptive': () => sharp(JPG).png({ adaptiveFiltering: true }),
  'png 9': () => sharp(JPG).resize(900).png({ compressionLevel: 9 }),
  'png palette': () => sharp(JPG).resize(1500).png({ palette: true }),
  'png alpha': () => sharp(OVER).png(),
  jpeg: () => sharp(JPG).jpeg(),
  'tiles in a zip': () => sharp(JPG).tile(),
  'jpeg mozjpeg': () => sharp(JPG).resize(1500).jpeg({ mozjpeg: true }),
  'jpeg progressive': () => sharp(JPG).jpeg({ progressive: true, chromaSubsampling: '4:4:4' }),
  'jpeg with a new gain map': () => sharp(HDR).withGainMap(),
  'jpeg keeping its gain map': () => sharp(HDR).keepGainMap().resize(1500),
  webp: () => sharp(JPG).webp(),
  'webp best': () => sharp(JPG).resize(900).webp({ effort: 6, smartSubsample: true, smartDeblock: true }),
  'webp alpha': () => sharp(OVER).webp(),
  'webp lossless': () => sharp(OVER).resize(700).webp({ lossless: true }),
  gif: () => sharp(JPG).resize(900).gif(),
  'gif animated': () => sharp(GIF, { animated: true }).resize(300).gif(),
  'tiff deflate': () => sharp(JPG).tiff({ compression: 'deflate' }),
  'tiff jpeg': () => sharp(JPG).tiff({ compression: 'jpeg', tile: true }),
  'tiff lzw': () => sharp(JPG).tiff({ compression: 'lzw' }),
  blur: () => sharp(JPG).blur(9).raw(),
  sharpen: () => sharp(JPG).resize(1500).sharpen({ sigma: 2 }).raw(),
  clahe: () => sharp(JPG).clahe({ width: 40, height: 40 }).raw(),
  normalise: () => sharp(JPG).normalise().raw(),
  trim: () => sharp(OVER).trim().raw(),
  attention: () => sharp(JPG).resize(300, 700, { position: 'attention' }).raw(),
  composite: () => sharp(JPG).composite([{ input: OVER, blend: 'soft-light' }]).raw(),
  rotate: () => sharp(JPG).rotate(17).raw(),
};
const digest = (b) => `${createHash('sha1').update(b).digest('hex')} ${b.length}`;

if (process.argv[2] === '--child') {
  const out = {};
  for (const [name, job] of Object.entries(jobs)) out[name] = digest(await job().toBuffer());
  const crowd = await Promise.all(Object.entries(jobs).map(async ([name, job]) => [`${name}, in a crowd`, digest(await job().toBuffer())]));
  process.stdout.write(JSON.stringify(Object.assign(out, Object.fromEntries(crowd), { stats: digest(JSON.stringify(await sharp(JPG).stats())) })));
} else {
  const made = [1, 3, 24].map((n) => JSON.parse(execFileSync(process.execPath, [here, '--child'], { env: { ...process.env, BLOOD_THREADS: String(n) } })));
  let bad = 0;
  for (const name of Object.keys(made[0])) {
    const base = made[0][name.replace(', in a crowd', '')];
    if (made.some((m) => m[name] !== base)) {
      bad++;
      console.log(`${name.padEnd(28)} ${made.map((m) => m[name].slice(0, 8) + m[name].slice(40)).join('  ')}`);
    }
  }
  console.log(`${Object.keys(made[0]).length} files with 1, 3 and 24 threads, ${bad} differ`);
  process.exitCode = bad ? 1 : 0;
}
