// Our JPEG files against the real sharp's, byte for byte, over every small size and the options that
// change the layout of blocks: both must make the same choices at the right and bottom edges.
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
const photo = path.join(process.env.SHARP_SRC || path.join(homedir(), 'ti/sharp-src'), 'test/fixtures/2569067123_aca715a2ee_o.jpg');

const kinds = {
  plain: { channels: 3 },
  'full chroma': { channels: 3, chromaSubsampling: '4:4:4' },
  progressive: { channels: 3, progressive: true },
  'fixed tables': { channels: 3, optimiseCoding: false, quality: 95 },
  grey: { channels: 1, quality: 40 }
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
process.exitCode = bad ? 1 : 0;
