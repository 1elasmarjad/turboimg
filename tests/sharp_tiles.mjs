// Compares our tile pyramids with those of the real sharp: the same files, the same text in the small
// ones, and tiles whose pixels are the same.
//
//   node tests/sharp_tiles.mjs [words in the case's name]
//
// SHARP_REF (default ~/ti/sharp-ref/node_modules/sharp) is the real sharp: a judge, for tests only.

import { existsSync, mkdtempSync, readdirSync, readFileSync, rmSync } from 'node:fs';
import { createRequire } from 'node:module';
import { homedir, tmpdir } from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const require = createRequire(import.meta.url);
const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const ours = require(path.join(root, 'bindings/node'));
const real = require(process.env.SHARP_REF || path.join(homedir(), 'ti/sharp-ref/node_modules/sharp'));
const fixtures = path.join(process.env.SHARP_SRC || path.join(homedir(), 'ti/sharp-src'), 'test/fixtures');
const at = (name) => path.join(fixtures, name);
real.cache(false);

const JPG = at('2569067123_aca715a2ee_o.jpg');
const RGBA = at('blackbug.png');
const WHITE = at('alpha-layer-2-ink.jpg');

const cases = {
  'dz plain.dzi': (s) => s(JPG).resize(701).tile(),
  'dz whole.dzi': (s) => s(JPG).tile({ size: 512, overlap: 16 }),
  'dz odd.dzi': (s) => s(JPG).resize(333, 77).tile({ size: 50, overlap: 7 }),
  'dz alpha jpeg.dzi': (s) => s(RGBA).tile(),
  'dz alpha png.dzi': (s) => s(RGBA).png().tile({ size: 100 }),
  'dz alpha webp.dzi': (s) => s(RGBA).webp({ lossless: true }).tile({ size: 100 }),
  'dz webp.dzi': (s) => s(JPG).resize(701).webp({ quality: 60 }).tile(),
  'dz grey png.dzi': (s) => s(JPG).resize(500).toColourspace('b-w').png().tile(),
  'dz 16 bit.dzi': (s) => s(JPG).resize(500).toColourspace('rgb16').png().tile(),
  'dz angle 90.dzi': (s) => s(JPG).resize(500).tile({ angle: 90 }),
  'dz angle -90.dzi': (s) => s(JPG).resize(500).tile({ angle: -90 }),
  'dz one.dzi': (s) => s(JPG).resize(500).tile({ depth: 'one' }),
  'dz onetile.dzi': (s) => s(JPG).resize(900).tile({ depth: 'onetile' }),
  'dz blanks.dzi': (s) => s(WHITE).tile({ skipBlanks: 0 }),
  'dz blanks 16.dzi': (s) => s(WHITE).toColourspace('rgb16').tile({ skipBlanks: 3 }),
  'dz basename.dzi': (s) => s(JPG).resize(300).tile({ basename: 'other' }),
  'dz icc.dzi': (s) => s(JPG).resize(300).withIccProfile('p3').tile(),
  'dz name': (s) => s(JPG).resize(300).tile(),
  'dz progressive.dzi': (s) => s(JPG).resize(500).jpeg({ quality: 50, progressive: true, chromaSubsampling: '4:4:4' }).tile(),
  'zoomify.dzi': (s) => s(JPG).tile({ layout: 'zoomify', size: 64 }),
  'zoomify overlap.dzi': (s) => s(JPG).resize(600).tile({ layout: 'zoomify', overlap: 20 }),
  'google.dzi': (s) => s(JPG).resize(701).tile({ layout: 'google' }),
  'google overlap.dzi': (s) => s(JPG).resize(701).tile({ layout: 'google', size: 128, overlap: 9 }),
  'google centre.dzi': (s) => s(JPG).resize(701).tile({ layout: 'google', centre: true, background: 'red' }),
  'google alpha.dzi': (s) => s(RGBA).png().tile({ layout: 'google', background: { r: 1, g: 2, b: 3, alpha: 0.5 } }),
  'google grey.dzi': (s) => s(JPG).resize(500).toColourspace('b-w').tile({ layout: 'google' }),
  'google blanks.dzi': (s) => s(WHITE).tile({ layout: 'google' }),
  'google onepixel.dzi': (s) => s(JPG).resize(701).tile({ layout: 'google', depth: 'onepixel' }),
  'iiif.dzi': (s) => s(JPG).resize(701).tile({ layout: 'iiif' }),
  'iiif id.dzi': (s) => s(JPG).resize(701).tile({ layout: 'iiif', id: 'https://a.example/b' }),
  'iiif3.dzi': (s) => s(JPG).resize(701, 200).tile({ layout: 'iiif3', size: 100 }),
  'zip.zip': (s) => s(JPG).resize(701).tile(),
  'zip option.zip': (s) => s(JPG).resize(701).tile({ container: 'zip', layout: 'zoomify' }),
  'zip in dzi.dzi': (s) => s(JPG).resize(701).tile({ container: 'zip' }),
  'too much overlap.dzi': (s) => s(JPG).resize(701).tile({ layout: 'google', size: 10, overlap: 10 }),
  'buffer': (s) => s(JPG).resize(701).tile({ basename: 'x.dz' }),
  'buffer untitled': (s) => s(JPG).resize(701).tile({ layout: 'iiif3' })
};

// The files of a ZIP container. Ours are stored whole; `size` comes from the list at the end.
const unzip = (zip) => {
  const files = {};
  let end = zip.length - 22;
  while (end > 0 && zip.readUInt32LE(end) !== 0x06054b50) end--;
  let p = zip.readUInt32LE(end + 16);
  for (let n = zip.readUInt16LE(end + 10); n > 0; n--) {
    const [size, name, extra, note] = [zip.readUInt32LE(p + 20), zip.readUInt16LE(p + 28), zip.readUInt16LE(p + 30), zip.readUInt16LE(p + 32)];
    const from = zip.readUInt32LE(p + 42);
    const start = from + 30 + zip.readUInt16LE(from + 26) + zip.readUInt16LE(from + 28);
    files[zip.toString('utf8', p + 46, p + 46 + name)] = zip.subarray(start, start + size);
    p += 46 + name + extra + note;
  }
  return files;
};

const isZip = (b) => b.length > 4 && b.readUInt32LE(0) === 0x04034b50;
const tree = (dir) => {
  const files = {};
  for (const one of readdirSync(dir, { recursive: true, withFileTypes: true })) {
    if (one.isDirectory()) continue;
    const full = path.join(one.parentPath, one.name);
    const data = readFileSync(full);
    const name = path.relative(dir, full);
    if (isZip(data)) for (const [inner, bytes] of Object.entries(unzip(data))) files[`${name}!${inner}`] = bytes;
    else files[name] = data;
  }
  return files;
};

const run = async (s, name, make) => {
  const dir = mkdtempSync(path.join(tmpdir(), 'ti-tiles-'));
  try {
    if (!name.startsWith('buffer')) {
      const info = await make(s).toFile(path.join(dir, 'new folder', '..', name));
      return { info, files: tree(dir) };
    }
    const { data, info } = await make(s).toBuffer({ resolveWithObject: true });
    return { info, files: unzip(data) };
  } catch (err) {
    return { error: err.message.split('\n')[0] };
  } finally {
    if (existsSync(dir)) rmSync(dir, { recursive: true });
  }
};

const words = process.argv.slice(2);
let bad = 0;
for (const [name, make] of Object.entries(cases)) {
  if (words.length && !words.some((w) => name.includes(w))) continue;
  const [a, b] = [await run(ours, name, make), await run(real, name, make)];
  const wrong = [];
  if (a.error || b.error) {
    if (!a.error || !b.error) wrong.push(`ours: ${a.error ?? 'works'}, real: ${b.error ?? 'works'}`);
    console.log(`${name.padEnd(24)} ${wrong[0] ?? `both refuse: ${a.error} | ${b.error}`}`);
    bad += wrong.length;
    continue;
  }
  for (const key of new Set([...Object.keys(a.info), ...Object.keys(b.info)])) {
    if (key !== 'size' ? a.info[key] !== b.info[key] : typeof a.info.size !== typeof b.info.size) wrong.push(`info.${key} ${a.info[key]} want ${b.info[key]}`);
  }
  for (const file in b.files) if (!(file in a.files)) wrong.push(`missing ${file}`);
  let most = 0; let same = 0; let tiles = 0;
  for (const file in a.files) {
    if (!(file in b.files)) { wrong.push(`extra ${file}`); continue; }
    if (file.endsWith('vips-properties.xml')) continue;
    if (/\.(xml|json|dzi)$/.test(file)) {
      if (!a.files[file].equals(b.files[file])) wrong.push(`text of ${file}`);
      continue;
    }
    tiles++;
    if (a.files[file].equals(b.files[file])) { same++; continue; }
    const [x, y] = await Promise.all([a, b].map((r) => real(r.files[file]).raw().toBuffer({ resolveWithObject: true })));
    if (x.data.length !== y.data.length) { wrong.push(`shape of ${file}`); continue; }
    for (let i = 0; i < x.data.length; i++) most = Math.max(most, Math.abs(x.data[i] - y.data[i]));
  }
  // Our lossy WebP encoder makes its own choices, so only its files' names and shapes are compared.
  if (most > 0 && name !== 'dz webp.dzi') wrong.push(`pixels up to ${most} apart`);
  if (wrong.length) bad++;
  console.log(`${name.padEnd(24)} ${wrong.length ? wrong.slice(0, 4).join('; ') : 'same'} (${tiles} tiles, ${same} the same file)`);
}
console.log(bad ? `\n${bad} differ` : '\nall the same');
process.exitCode = bad ? 1 : 0;
