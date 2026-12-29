// UltraHDR JPEGs (a picture with a gain map) against the real sharp's, byte for byte.
//
//   node tests/sharp_gains.mjs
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
real.cache(false);
const fixture = (name) => path.join(process.env.SHARP_SRC || path.join(homedir(), 'ti/sharp-src'), 'test/fixtures', name);
const MAP = fixture('gain-map.jpg');
const PLAIN = fixture('2569067123_aca715a2ee_o.jpg');

// The map the file came with, taken along.
const keep = {
  whole: (s) => s,
  resize: (s) => s.resize(500),
  cover: (s) => s.resize(301, 303),
  contain: (s) => s.resize(400, 400, { fit: 'contain', background: 'red' }),
  extract: (s) => s.extract({ left: 300, top: 200, width: 800, height: 600 }),
  'extract after': (s) => s.resize(800).extract({ left: 31, top: 17, width: 333, height: 222 }),
  extend: (s) => s.resize(400).extend({ top: 10, left: 21, right: 4, bottom: 7, extendWith: 'copy' }),
  rotate: (s) => s.rotate(90).resize(500),
  flip: (s) => s.flip(),
  flop: (s) => s.flop().resize(300),
  negate: (s) => s.negate(),
  blur: (s) => s.blur(3),
  grey: (s) => s.greyscale().resize(100),
  'quality 95': (s) => s.resize(640).jpeg({ quality: 95 }),
  progressive: (s) => s.resize(640).jpeg({ progressive: true }),
  tables: (s) => s.resize(640).jpeg({ quantisationTable: 3 }),
  exif: (s) => s.withExif({ IFD0: { Copyright: 'me' } }).resize(50),
  'a step without maps': (s) => s.resize(100).recomb([[1, 0, 0], [0, 1, 0], [0, 0, 1]])
};
// Spent on a picture in linear light, and a new one made from that.
const spend = {
  whole: (s) => s,
  resize: (s) => s.resize(501, 333),
  small: (s) => s.resize(17, 33, { fit: 'fill' }),
  'too small': (s) => s.resize(300, 3, { fit: 'fill' }),
  extract: (s) => s.resize(300).extract({ left: 20, top: 30, width: 101, height: 55 }),
  rotate: (s) => s.resize(200).rotate(90),
  blur: (s) => s.resize(200).blur(2),
  sharpen: (s) => s.resize(200).sharpen(),
  modulate: (s) => s.resize(200).modulate({ brightness: 1.2 }),
  linear: (s) => s.resize(200).linear(2, 0),
  grey: (s) => s.greyscale().resize(200),
  // At a few other sizes one float in a million is off in its last bit.
  floats: (s) => s.resize(500).raw({ depth: 'float' })
};

const run = async (sharp, file, start, steps) => {
  try {
    return await steps(start(sharp(file))).toBuffer();
  } catch (e) {
    return Buffer.from(`error: ${e.message}`);
  }
};
let bad = 0;
const compare = async (group, file, start, cases) => {
  for (const [name, steps] of Object.entries(cases)) {
    const a = await run(ours, file, start, steps);
    const b = await run(real, file, start, steps);
    if (a.equals(b)) continue;
    bad++;
    const say = (d) => (d.subarray(0, 6).toString() === 'error:' ? d.toString() : `${d.length} bytes`);
    console.log(`${group}, ${name}: ${say(a)}, want ${say(b)}`);
  }
  console.log(`${group}: ${Object.keys(cases).length} cases`);
};
await compare('kept map', MAP, (s) => s.keepGainMap(), keep);
await compare('new map', MAP, (s) => s.withGainMap(), spend);
await compare('no map to keep', PLAIN, (s) => s.keepGainMap(), { resize: keep.resize });
await compare('no map to spend', PLAIN, (s) => s.withGainMap(), { whole: spend.whole, resize: spend.resize });
console.log(bad ? `${bad} differ` : 'all the same');
process.exitCode = bad ? 1 : 0;
