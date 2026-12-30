// Compares our package with the real sharp, pixel by pixel, on raw output.
//
//   node tests/sharp_oracle.mjs [words] [--all]
//
// `sharp_lossy.mjs` does the same for formats that lose something, where only quality and size can be compared.
// Prints, for each case, the largest channel difference, the share of samples that differ by more
// than one, and the mean difference. Words filter the cases by name; --all also lists exact ones.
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

const JPG = at('2569067123_aca715a2ee_o.jpg');
const PNG = at('grey-8bit-alpha.png');
const RGBA = at('blackbug.png');
const SMALL = at('test-pattern.png');
const PNG16 = at('tbgn2c16.png');
const CMYK = at('Channel_digital_image_CMYK_color.jpg');
const NOICC = at('Channel_digital_image_CMYK_color_no_profile.jpg');
const P3 = at('p3.png');
const GIF = at('rotating-squares.gif');
const TIF = at('G31D.TIF');
const WEBP = at('4.webp');
const WEBPA = at('rotating-squares.webp');
const TREE = at('Landscape_5.jpg');
const LAND = at('Landscape_1.jpg');
const OVER = at('d.png');
const BASE = at('alpha-premultiply-1024x768-paper.png');

const cases = {};
const add = (name, make) => { cases[name] = make; };

for (const [n, f] of Object.entries({ jpg: JPG, png: PNG, rgba: RGBA, small: SMALL, png16: PNG16, cmyk: CMYK, noicc: NOICC, p3: P3, gif: GIF, tif: TIF, webp: WEBP, webpanim: WEBPA, exif5: TREE })) {
  add(`decode ${n}`, (s) => s(f));
}
for (const f of ['16-bit-grey-alpha.png', '2569067123_aca715a2ee_o.png', '2x2_fdcce6.png', '50020484-00001.png', '5_webp_a.webp', '8bit_depth.tiff', 'Crash_test.gif', 'Flag_of_the_Netherlands-16bit.png', 'Flag_of_the_Netherlands-alpha.png', 'Flag_of_the_Netherlands.png', 'G31D_MULTI.TIF', 'Landscape_9.jpg', 'alpha-layer-0-background.png', 'alpha-layer-1-fill.png', 'alpha-layer-2-ink.jpg', 'animated-loop-3.gif', 'animated-loop-3.webp', 'bandbool.png', 'bgbn4a08.png', 'bggn4a16.png', 'big-height.webp', 'bonne.geo.tif', 'booleanTest.jpg', 'centered_image.jpeg', 'cielab-dagams.tiff', 'concert.jpg', 'd.png', 'dot-and-lines.png', 'embedgravitybird.png', 'flowers.jpeg', 'full-transparent.png', 'gain-map.jpg', 'gamma_dalai_lama_gray.jpg', 'gradients-rgb8.png', 'grey-plus-alpha.gif', 'image-in-alpha.png', 'low-contrast.jpg', 'prophoto.png', 'random.jpg', 'slight-gradient-border.png', 'stripesH.png', 'stripesV.png', 'swiss.png', 'testJoinChannel.png', 'testimgl.jpg', 'thRandom.jpg', 'tifftag-photoshop.tiff', 'trim-mc.png', 'truncated.jpg', 'truncated.png', 'uncompressed_tiff.tiff', 'with-alpha.png']) {
  add(`decode ${f}`, (s) => s(at(f)));
}
for (const k of ['nearest', 'linear', 'cubic', 'mitchell', 'lanczos2', 'lanczos3', 'mks2013', 'mks2021']) {
  add(`resize ${k} down`, (s) => s(LAND).resize(133, 97, { kernel: k, fit: 'fill' }));
  add(`resize ${k} up`, (s) => s(LAND).resize(901, 733, { kernel: k, fit: 'fill' }));
  add(`resize ${k} rgba`, (s) => s(RGBA).resize(133, 97, { kernel: k, fit: 'fill' }));
}
for (const w of [2000, 1363, 1200, 720, 500, 320, 200, 100, 37]) {
  add(`thumbnail jpg ${w}`, (s) => s(JPG).resize(w));
  add(`thumbnail jpg ${w} slow`, (s) => s(JPG).resize(w, null, { fastShrinkOnLoad: false }));
  add(`thumbnail webp ${w}`, (s) => s(WEBP).resize(w));
}
add('resize png16', (s) => s(PNG16).resize(19, 23, { fit: 'fill' }));
add('resize png16 to16', (s) => s(PNG16).resize(19, 23, { fit: 'fill' }).toColourspace('rgb16').raw({ depth: 'ushort' }));
for (const fit of ['cover', 'contain', 'inside', 'outside', 'fill']) add(`fit ${fit}`, (s) => s(LAND).resize(200, 200, { fit, background: 'red' }));
for (const position of ['north', 'southeast', 'west', 'entropy', 'attention']) {
  add(`cover ${position}`, (s) => s(JPG).resize(200, 80, { position: real.strategy[position] ?? position }));
  add(`cover tall ${position}`, (s) => s(JPG).resize(80, 200, { position: real.strategy[position] ?? position }));
}
for (const a of [90, 180, 270]) add(`rotate ${a}`, (s) => s(LAND).rotate(a));
for (const a of [45, 13.7, -100]) add(`rotate ${a}`, (s) => s(LAND).rotate(a, { background: '#1287' }));
for (let i = 1; i <= 8; i++) add(`autoOrient ${i}`, (s) => s(at(`Landscape_${i}.jpg`)).autoOrient().resize(320));
add('flip flop', (s) => s(LAND).flip().flop());
for (const interpolator of ['nearest', 'bilinear', 'bicubic', 'lbb', 'nohalo', 'vsqbs']) {
  add(`affine ${interpolator}`, (s) => s(SMALL).affine([[1.2, 0.3], [-0.2, 0.8]], { interpolator, background: 'green' }));
}
for (const v of [0.3, 0.5, 1, 3.7, 10, 60]) for (const precision of ['integer', 'float', 'approximate']) {
  add(`blur ${v} ${precision}`, (s) => s(LAND).blur({ sigma: v, precision }));
}
add('blur mild', (s) => s(LAND).blur());
add('blur rgba', (s) => s(RGBA).blur(4));
add('sharpen mild', (s) => s(LAND).sharpen());
add('sharpen 1', (s) => s(LAND).sharpen({ sigma: 1 }));
add('sharpen all', (s) => s(LAND).sharpen({ sigma: 2, m1: 0.5, m2: 4, x1: 3, y2: 15, y3: 15 }));
for (const n of [3, 5, 7]) add(`median ${n}`, (s) => s(LAND).median(n));
add('gamma', (s) => s(LAND).gamma());
add('gamma resize', (s) => s(LAND).resize(200).gamma(2.2));
add('gamma 3 1.5', (s) => s(LAND).gamma(3, 1.5));
add('negate', (s) => s(RGBA).negate());
add('negate noalpha', (s) => s(RGBA).negate({ alpha: false }));
add('normalise', (s) => s(LAND).normalise());
add('normalise 5 90', (s) => s(at('low-contrast.jpg')).normalise({ lower: 5, upper: 90 }));
add('normalise grey', (s) => s(at('low-contrast.jpg')).greyscale().normalise());
add('clahe 100 0', (s) => s(LAND).clahe({ width: 100, height: 50, maxSlope: 0 }));
add('clahe 10 3', (s) => s(LAND).clahe({ width: 10, height: 10 }));
add('convolve', (s) => s(LAND).convolve({ width: 3, height: 3, kernel: [-1, 0, 1, -2, 0, 2, -1, 0, 1], offset: 100 }));
add('convolve 5', (s) => s(LAND).convolve({ width: 5, height: 5, kernel: Array.from({ length: 25 }, (_, i) => i % 7) }));
add('threshold', (s) => s(LAND).threshold());
add('threshold colour', (s) => s(LAND).threshold(90, { greyscale: false }));
add('linear', (s) => s(LAND).linear(1.3, -20));
add('linear 3', (s) => s(LAND).linear([0.25, 0.5, 0.75], [150, 100, 50]));
add('recomb', (s) => s(LAND).recomb([[0.3588, 0.7044, 0.1368], [0.299, 0.587, 0.114], [0.2392, 0.4696, 0.0912]]));
for (const [k, v] of [['brightness', 1.3], ['saturation', 0.4], ['saturation', 2], ['hue', 90], ['hue', 210], ['lightness', 20]]) add(`modulate ${k} ${v}`, (s) => s(LAND).modulate({ [k]: v }));
add('tint', (s) => s(LAND).tint({ r: 255, g: 100, b: 0 }));
add('greyscale', (s) => s(LAND).greyscale());
add('greyscale resize', (s) => s(LAND).greyscale().resize(99));
for (const c of ['b-w', 'lab', 'lch', 'xyz', 'yxy', 'hsv', 'cmyk', 'scrgb', 'rgb16', 'grey16', 'labs', 'oklab', 'oklch', 'cmc']) {
  add(`colourspace ${c}`, (s) => s(LAND).toColourspace(c));
  add(`pipeline ${c}`, (s) => s(LAND).resize(320).pipelineColourspace(c).toColourspace('srgb'));
}
for (const depth of ['char', 'ushort', 'short', 'uint', 'int', 'float', 'double']) add(`raw ${depth}`, (s) => s(LAND).resize(100).raw({ depth }));
for (const blend of ['clear', 'source', 'over', 'in', 'out', 'atop', 'dest', 'dest-over', 'dest-in', 'dest-out', 'dest-atop', 'xor', 'add', 'saturate', 'multiply', 'screen', 'overlay', 'darken', 'lighten', 'colour-dodge', 'colour-burn', 'hard-light', 'soft-light', 'difference', 'exclusion']) {
  add(`composite ${blend}`, (s) => s(BASE).composite([{ input: OVER, blend }]));
  add(`composite rgb ${blend}`, (s) => s(LAND).composite([{ input: OVER, blend, left: -30, top: 40 }]));
}
add('composite tile', (s) => s(LAND).composite([{ input: at('dot-and-lines.png'), tile: true, gravity: 'northeast' }]));
add('composite multi', (s) => s(LAND).composite([{ input: at('dot-and-lines.png'), gravity: 'southeast' }, { input: OVER, left: 0, top: 0 }]));
for (const extendWith of ['background', 'copy', 'repeat', 'mirror']) add(`extend ${extendWith}`, (s) => s(LAND).extend({ top: 10, left: 33, bottom: 51, right: 7, background: '#abc', extendWith }));
add('extend rgba', (s) => s(RGBA).extend({ top: 10, left: 33, background: '#abc8' }));
add('flatten', (s) => s(RGBA).flatten({ background: '#e87' }));
add('flatten small', (s) => s(OVER).flatten({ background: '#e87' }));
add('flatten resize', (s) => s(OVER).resize(321).flatten({ background: '#e87' }));
add('unflatten', (s) => s(LAND).unflatten());
add('joinChannel', (s) => s(LAND).joinChannel(at('stripesH.png')));
add('extractChannel', (s) => s(LAND).extractChannel('green'));
for (const o of ['and', 'or', 'eor']) { add(`boolean ${o}`, (s) => s(at('booleanTest.jpg')).boolean(at('booleanTest.jpg'), o)); add(`bandbool ${o}`, (s) => s(LAND).bandbool(o)); }
add('dilate', (s) => s(at('dot-and-lines.png')).dilate(3));
add('erode', (s) => s(at('dot-and-lines.png')).erode(3));
add('trim', (s) => s(at('image-in-alpha.png')).trim());
add('trim 2', (s) => s(at('trim-mc.png')).trim({ threshold: 20 }));
add('ensureAlpha', (s) => s(LAND).ensureAlpha(0.4));
add('removeAlpha', (s) => s(RGBA).removeAlpha());
add('extract resize extract', (s) => s(JPG).extract({ left: 300, top: 200, width: 1501, height: 903 }).resize(500).extract({ left: 11, top: 17, width: 300, height: 200 }));
add('rotate resize sharpen', (s) => s(JPG).rotate(90).resize(300).sharpen());
add('gif animated resize', (s) => s(GIF, { animated: true }).resize(41));
add('webp animated resize', (s) => s(WEBPA, { animated: true }).resize(41));
// The real sharp makes these files, so both packages read the same ones.
const webp = (from, how, options) => real(from, options).webp(how).toBuffer();
for (const w of [301, 150, 77, 20]) {
  add(`webp alpha ${w}`, (s) => s(at('5_webp_a.webp')).resize(w));
  add(`webp alpha made ${w}`, async (s) => s(await webp(RGBA, { quality: 60 })).resize(w));
  add(`webp lossless ${w}`, async (s) => s(await webp(LAND, { lossless: true })).resize(w));
  add(`webp lossless alpha ${w}`, async (s) => s(await webp(RGBA, { lossless: true })).resize(w));
  add(`webp stretched ${w}`, (s) => s(WEBP).resize(w, 700, { fit: 'fill' }));
  add(`webp stretched wide ${w}`, (s) => s(WEBP).resize(900, w, { fit: 'fill' }));
  add(`webp attention ${w}`, (s) => s(WEBP).resize(w, 200, { position: 'attention' }));
  add(`webp animated ${w}`, async (s) => s(await webp(GIF, { quality: 70 }, { animated: true }), { animated: true }).resize(w));
}
add('webp animated partial', (s) => s(at('animated-loop-3.webp'), { animated: true }));
add('webp animated partial resize', (s) => s(at('animated-loop-3.webp'), { animated: true }).resize(100));
add('webp whole', async (s) => s(await webp(RGBA, { quality: 60 })));
add('gif animated extend', (s) => s(GIF, { animated: true }).extend({ top: 5, left: 6, background: 'red' }));
add('joined', (s) => s([LAND, SMALL, OVER], { join: { across: 2, shim: 10, background: 'blue', halign: 'centre' } }));
add('p3 keep', (s) => s(P3).withIccProfile('p3'));
for (const c of ['lab', 'lch', 'xyz', 'yxy', 'scrgb', 'rgb16', 'labs']) add(`profile p3 ${c}`, (s) => s(P3).pipelineColourspace(c));
for (const c of ['rgb16', 'scrgb']) add(`profile p3 ${c} keep`, (s) => s(P3).pipelineColourspace(c).withIccProfile('p3'));
add('profile to p3', (s) => s(LAND).withIccProfile('p3'));
add('profile ignored', (s) => s(at('prophoto.png'), { ignoreIcc: true }));
add('profile kept', (s) => s(at('prophoto.png')).keepIccProfile());
add('profile 16 bit', (s) => s(at('tifftag-photoshop.tiff')).toColourspace('rgb16').raw({ depth: 'ushort' }));
for (const hue of [60, 150, 210, 240]) add(`modulate pattern ${hue}`, (s) => s(at('test-pattern.png')).resize(320).modulate({ hue }));
add('clahe concert', (s) => s(at('concert.jpg')).clahe({ width: 5, height: 5, maxSlope: 0 }));
add('composite premultiplied', (s) => s(at('input.below.composite.premultiplied.png')).composite([{ input: at('input.above.composite.premultiplied.png'), blend: 'colour-burn', top: 0, left: 0, premultiplied: true }]));
add('cmyk resize', (s) => s(CMYK).resize(320));
const XCMYK = at('XCMYK 2017.icc');
const TABLES = at('hilutite.icm');
add('ink noicc resize', (s) => s(NOICC).resize(320));
for (const [n, f] of Object.entries({ cmyk: CMYK, noicc: NOICC })) {
  for (const c of ['lab', 'xyz', 'scrgb', 'rgb16', 'b-w', 'cmyk']) add(`ink ${n} pipeline ${c}`, (s) => s(f).resize(320).pipelineColourspace(c));
  add(`ink ${n} round trip`, (s) => s(f).resize(320).pipelineColourspace('cmyk').toColourspace('cmyk'));
  add(`ink ${n} to other ink`, (s) => s(f).resize(320).pipelineColourspace('cmyk').toColourspace('cmyk').withIccProfile(XCMYK));
  add(`ink ${n} grey`, (s) => s(f).resize(320).greyscale());
  add(`ink ${n} to p3`, (s) => s(f).resize(320).withIccProfile('p3'));
}
for (const [n, f] of Object.entries({ jpg: LAND, rgba: RGBA, grey: PNG, wide: P3 })) {
  add(`tables ${n} to cmyk`, (s) => s(f).withIccProfile('cmyk'));
  add(`tables ${n} to xcmyk`, (s) => s(f).withIccProfile(XCMYK));
  add(`tables ${n} to hilutite`, (s) => s(f).withIccProfile(TABLES));
  add(`tables ${n} linear to xcmyk`, (s) => s(f).pipelineColourspace('scrgb').withIccProfile(XCMYK));
  add(`tables ${n} linear to hilutite`, (s) => s(f).pipelineColourspace('scrgb').withIccProfile(TABLES));
}
// Pictures that already carry a table profile, made by the real sharp.
for (const p of [TABLES, XCMYK]) {
  const n = path.basename(p, path.extname(p)).split(' ')[0];
  const make = () => real(LAND).withIccProfile(p).tiff({ compression: 'none' }).toBuffer();
  add(`tables from ${n}`, async (s) => s(await make()));
  add(`tables from ${n} lab`, async (s) => s(await make()).pipelineColourspace('lab'));
  add(`tables from ${n} scrgb`, async (s) => s(await make()).pipelineColourspace('scrgb'));
  add(`tables from ${n} to p3`, async (s) => s(await make()).withIccProfile('p3'));
}

// Masks leave bytes in 16-bit pictures, filters leave values below zero, and Lab files hold whole numbers.
const EDGE = { width: 3, height: 3, kernel: [-1, 0, 1, -2, 1, 2, -1, 0, 1] };
const MIX = [[0.4, 0.7, 0.2], [0.3, 0.7, 0.2], [0.3, 0.5, 0.1]];
for (const f of ['bggn4a16.png', '16-bit-grey-alpha.png', 'Flag_of_the_Netherlands-16bit.png', 'tifftag-photoshop.tiff', 'cielab-dagams.tiff']) {
  add(`erode, gamma ${f}`, (s) => s(at(f)).erode(3).gamma(2.9));
  add(`dilate, recomb ${f}`, (s) => s(at(f)).recomb(MIX).dilate(2));
  add(`gamma ${f}`, (s) => s(at(f)).gamma(1.21));
  add(`normalise ${f}`, (s) => s(at(f)).normalise({ lower: 0, upper: 97 }));
  add(`bandbool ${f}`, (s) => s(at(f)).bandbool('or'));
  add(`bandbool, negate ${f}`, (s) => s(at(f)).bandbool('eor').negate({ alpha: false }));
}
add('convolve, bandbool', (s) => s(at('Portrait_5.jpg')).convolve(EDGE).bandbool('eor'));
add('convolve, affine', (s) => s(at('2569067123_aca715a2ee_o.png')).convolve(EDGE).affine([0.616, -0.275, 0.245, 1.058], { background: { r: 226, g: 176, b: 8, alpha: 0.145 } }));
add('sharpen, rotate', (s) => s(at('d.png')).sharpen().rotate(-40.425, { background: { r: 116, g: 120, b: 168, alpha: 0.661 } }));
add('nearest, whole factor', (s) => s(at('bgbn4a08.png')).resize(null, 320, { kernel: 'nearest' }));

// What each output format makes of each kind of picture. The real sharp reads both files back.
for (const [n, f] of Object.entries({ jpg: SMALL, grey: PNG, rgba: RGBA, png16: PNG16, cmyk: NOICC, clear: at('d.png'), 'grey alpha': at('bgbn4a08.png'), 'grey alpha 16': at('bggn4a16.png'), 'alpha 16': at('16-bit-grey-alpha.png'), lab: at('cielab-dagams.tiff'), gif: at('grey-plus-alpha.gif') })) {
  for (const [kind, options] of [['jpeg'], ['png'], ['webp', { lossless: true }], ['tiff'], ['tiff', { compression: 'none' }], ['tiff', { compression: 'lzw' }], ['tiff', { compression: 'deflate', tile: true }]]) {
    add(`save ${n} as ${kind} ${options ? Object.values(options)[0] : ''}`.trim(), async (s) => real(await s(f).toFormat(kind, options).toBuffer()));
  }
}

// Raw pixels in: crops and flips that read straight from the caller's memory, and the steps that work
// on whole buffers. The same photo as a TIFF in strips goes through our own unpackers.
{
  const pixels = {};
  const raw = async (channels, width) => {
    const key = `${channels} ${width}`;
    if (pixels[key]) return pixels[key];
    const four = await real(JPG).resize(width).ensureAlpha(0.5).raw().toBuffer();
    const data = Buffer.from(four.filter((_, i) => i % 4 < channels));
    return pixels[key] = { data, info: { width, height: Math.round(2225 * width / 2725), channels } };
  };
  const steps = {
    'extract': (s, w) => s.extract({ left: 3, top: 5, width: w - 10, height: (w >> 1) + 1 }),
    'extract one column': (s, w) => s.extract({ left: w - 1, top: 0, width: 1, height: w >> 1 }),
    'extract, flip': (s, w) => s.extract({ left: 7, top: 1, width: w >> 1, height: w >> 1 }).flip(),
    'extract, resize, extract': (s, w) => s.extract({ left: 7, top: 1, width: w >> 1, height: w >> 1 }).resize(w >> 2, w >> 2).extract({ left: 1, top: 2, width: 13, height: 9 }),
    'flip': (s) => s.flip(), 'flop': (s) => s.flop(), 'flip, flop': (s) => s.flip().flop(), 'rotate 180, flip': (s) => s.rotate(180).flip(),
    'ensureAlpha': (s) => s.ensureAlpha(0.3), 'removeAlpha': (s) => s.removeAlpha(), 'extend': (s) => s.extend({ top: 3, left: 5, right: 7, bottom: 1, background: '#1234' }),
    'negate': (s) => s.negate(), 'last channel': (s) => s.extractChannel(0), 'bandbool and': (s) => s.bandbool('and'), 'bandbool eor, flop': (s) => s.bandbool('eor').flop(),
  };
  for (const channels of [1, 2, 3, 4]) {
    for (const width of [64, 1999]) {
      for (const [name, step] of Object.entries(steps)) {
        add(`raw ${width} x${channels}, ${name}`, async (s) => { const { data, info } = await raw(channels, width); return step(s(data, { raw: info }), width); });
      }
      for (const compression of ['none', 'lzw', 'deflate', 'packbits']) {
        for (const predictor of compression === 'none' || compression === 'packbits' ? ['none'] : ['none', 'horizontal']) {
          add(`strips ${width} x${channels} ${compression} ${predictor}`, async (s) => { const { data, info } = await raw(channels, width); return s(await real(data, { raw: info }).tiff({ compression, predictor }).toBuffer()); });
        }
      }
    }
  }
}

const words = process.argv.slice(2);
const all = words.includes('--all') && words.splice(words.indexOf('--all'), 1);
const views = { char: Int8Array, uchar: Uint8Array, short: Int16Array, ushort: Uint16Array, int: Int32Array, uint: Uint32Array, float: Float32Array, double: Float64Array };
const run = async (s, make) => {
  try {
    const im = await make(s);
    if (im.options.formatOut !== 'raw') im.raw();
    const { data, info } = await im.toBuffer({ resolveWithObject: true });
    return { data: new views[info.depth](new Uint8Array(data).buffer), info };
  } catch (err) {
    return { error: err.message.split('\n')[0] };
  }
};

const tally = { both: 0, exact: 0, one: 0, more: 0, broken: 0 };
for (const [name, make] of Object.entries(cases)) {
  if (words.length && !words.some((w) => name.includes(w))) continue;
  const [a, b] = await Promise.all([run(ours, make), run(real, make)]);
  if (a.error || b.error) {
    if (a.error && b.error) { tally.both++; console.log(`${name.padEnd(34)} both fail: ${a.error} | ${b.error}`); continue; }
    tally.broken++;
    console.log(`${name.padEnd(34)} ${a.error ? 'OURS FAILS: ' + a.error : 'REAL FAILS: ' + b.error}`);
    continue;
  }
  const keys = ['width', 'height', 'channels', 'depth', 'premultiplied', 'hasAlpha', 'cropOffsetLeft', 'cropOffsetTop', 'trimOffsetLeft', 'trimOffsetTop', 'attentionX', 'attentionY', 'pages', 'pageHeight'].filter((k) => a.info[k] !== b.info[k]);
  const note = keys.map((k) => `${k} ${a.info[k]} want ${b.info[k]}`).join(', ');
  if (a.data.length !== b.data.length) { tally.broken++; console.log(`${name.padEnd(34)} SHAPE: ${note}`); continue; }
  let most = 0; let over = 0; let sum = 0; let where = 0;
  for (let i = 0; i < a.data.length; i++) {
    const d = Math.abs(a.data[i] - b.data[i]);
    if (d > most) { most = d; where = i; }
    if (d > 1) over++;
    sum += d;
  }
  if (most === 0 && !note) tally.exact++; else if (most <= 1 && !note) tally.one++; else tally.more++;
  if (most > 1 || note || all) {
    const c = a.info.channels; const p = Math.floor(where / c);
    console.log(`${name.padEnd(34)} max ${String(+most.toPrecision(4)).padStart(6)}  over1 ${(100 * over / a.data.length).toFixed(3)}%  mean ${(sum / a.data.length).toFixed(4)}  at ${p % a.info.width},${Math.floor(p / a.info.width)} ch${where % c}: ${+a.data[where].toPrecision(5)} want ${+b.data[where].toPrecision(5)} ${note}`);
  }
}
console.log(`\n${tally.exact} exact, ${tally.one} within 1, ${tally.more} further apart, ${tally.broken} failed or misshapen, ${tally.both} refused by both`);
