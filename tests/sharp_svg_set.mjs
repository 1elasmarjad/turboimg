// The drawings tests/sharp_svgs.mjs compares, and seeds for fuzz/fuzz_svg.mjs.

const open = 'xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink"';
const svg = (body, w = 120, h = 100, more = '') => `<svg ${open} width="${w}" height="${h}" ${more}>${body}</svg>`;
const drawings = [];
const add = (name, text, more = {}) => drawings.push({ name, svg: text.startsWith('<svg') || text.startsWith('<?') ? text : svg(text), ...more });

// Letters are placed and hinted by other code there: looser.
const letters = [2.5, 0.03];

// --- shapes
add('shape-rect', '<rect x="10" y="10" width="60" height="40" fill="red"/><rect x="20.5" y="30.25" width="60.3" height="40.7" fill="#00f8"/>');
add('shape-round', '<rect x="10" y="10" width="90" height="70" rx="20" ry="9" fill="teal"/><rect x="30" y="30" width="30" height="30" rx="99" fill="#fff"/>');
add('shape-circle', '<circle cx="50" cy="50" r="40.3" fill="green"/><ellipse cx="80" cy="40" rx="30" ry="12.5" fill="orange" opacity=".5"/>');
add('shape-lines', '<line x1="5" y1="5" x2="110" y2="80" stroke="black"/><polyline points="10,90 30,20 50,90 70,20" fill="none" stroke="purple" stroke-width="3"/><polygon points="80,20 110,20 95,60" fill="gold" stroke="navy" stroke-width="2"/>');
add('path-curves', '<path d="M10 80 C 40 10, 65 10, 95 80 S 110 90 115 20" fill="none" stroke="#333" stroke-width="4"/><path d="M10 50 Q 30 10 50 50 T 90 50" stroke="red" fill="none"/>');
add('path-arcs', '<path d="M10 50 A 30 20 30 1 1 60 70 z" fill="#8cf" stroke="#036"/><path d="M70 50a20 20 0 0 1 40 0" fill="tomato"/>');
add('path-holes', '<path d="M10 10h80v80h-80z M30 30h40v40h-40z" fill-rule="evenodd" fill="#456"/><path d="M95 10h20v40h-20z M100 20v20h10v-20z" fill="#d33"/>');
add('path-star', '<path d="M50 5 L80 95 L5 35 L95 35 L20 95z" fill="crimson" fill-rule="nonzero"/>');
add('path-hairs', Array.from({ length: 40 }, (_, i) => `<path d="M${i * 3} 0 L${120 - i * 2} 100" stroke="#000" stroke-width=".3"/>`).join(''));
add('path-tiny', Array.from({ length: 300 }, (_, i) => `<circle cx="${(i * 37) % 120}" cy="${(i * 53) % 100}" r="${0.3 + (i % 7) / 4}" fill="hsl(${i * 9} 80% 40%)"/>`).join(''));

// --- strokes
for (const join of ['miter', 'round', 'bevel']) {
  add(`stroke-join-${join}`, `<path d="M15 80 L40 20 L65 80 L75 20 L80 80" fill="none" stroke="#246" stroke-width="12" stroke-linejoin="${join}"/>`);
}
for (const cap of ['butt', 'round', 'square']) {
  add(`stroke-cap-${cap}`, `<path d="M20 20H90M20 50h0M20 80 L90 60" fill="none" stroke="#624" stroke-width="13" stroke-linecap="${cap}"/>`);
}
add('stroke-dash', '<path d="M10 20H110" stroke="#000" stroke-width="6" stroke-dasharray="12 5"/><circle cx="60" cy="60" r="28" fill="none" stroke="red" stroke-width="5" stroke-dasharray="9 4 2" stroke-dashoffset="5"/>');
add('stroke-dash-round', '<rect x="15" y="15" width="90" height="70" fill="none" stroke="#080" stroke-width="7" stroke-dasharray="0 12" stroke-linecap="round"/>');
add('stroke-clear', '<path d="M10 50 C 40 -30 80 130 110 50 L 60 10" fill="none" stroke="#f00" stroke-opacity=".4" stroke-width="16"/>');
add('stroke-scaled', '<g transform="scale(3 1)"><circle cx="20" cy="50" r="14" fill="none" stroke="#00f" stroke-width="4"/></g>');
add('stroke-fixed', '<g transform="scale(3 1)"><circle cx="20" cy="50" r="14" fill="none" stroke="#00f" stroke-width="4" vector-effect="non-scaling-stroke"/></g>');
add('stroke-order', '<circle cx="60" cy="50" r="30" fill="gold" stroke="#000" stroke-width="14" paint-order="stroke"/>');
add('stroke-limit', '<path d="M20 90 L50 20 L80 90" fill="none" stroke="#000" stroke-width="9" stroke-miterlimit="2"/>');

// --- transforms and views
add('move-many', '<g transform="translate(60 50) rotate(30) skewX(10)"><rect x="-30" y="-20" width="60" height="40" fill="#39c"/><rect x="-10" y="-30" width="20" height="60" fill="#c93" transform="rotate(45, 0 0) scale(.5)"/></g>');
add('move-matrix', '<rect width="40" height="40" transform="matrix(1 .5 -.5 1 40 10)" fill="olive"/>');
add('view-fit', `<svg ${open} width="120" height="80" viewBox="0 0 10 10"><rect width="10" height="10" fill="#ccc"/><circle cx="5" cy="5" r="5" fill="red"/></svg>`);
add('view-slice', `<svg ${open} width="120" height="80" viewBox="0 0 10 10" preserveAspectRatio="xMinYMax slice"><rect width="10" height="10" fill="#ccc"/><circle cx="5" cy="5" r="5" fill="red"/></svg>`);
add('view-none', `<svg ${open} width="120" height="80" viewBox="2 2 10 20" preserveAspectRatio="none"><circle cx="7" cy="12" r="5" fill="red"/></svg>`);
add('view-only', `<svg ${open} viewBox="0 0 87 53"><rect width="80%" height="50%" fill="blue"/></svg>`);
add('view-density', `<svg ${open} viewBox="0 0 24 24" width="24" height="24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"/><path d="m9 12 2 2 4-4"/></svg>`, { density: 300 });
add('view-units', `<svg ${open} width="1.5in" height="3cm"><rect x="5mm" y="1pc" width="20pt" height="50%" fill="green"/></svg>`);
add('view-inner', '<svg x="10" y="10" width="50" height="60" viewBox="0 0 100 100"><rect width="200" height="100" fill="pink"/><circle cx="50" cy="50" r="60" fill="purple"/></svg>');
add('view-none-given', `<svg ${open}><rect x="10" y="10" width="50.5" height="20" fill="red"/><circle cx="80" cy="30" r="12.3"/></svg>`);

// --- colours and styles
add('colour-names', ['red', 'rebeccapurple', '#1234', '#abc', 'rgb(10%,20%,90%)', 'rgba(0,128,0,.5)', 'hsl(200 50% 50%)', 'hsla(20,100%,40%,0.3)', 'transparent', 'nonsense', 'RED', 'rgb(300,-20,5)'].map((c, i) => `<rect x="${(i % 4) * 30}" y="${Math.floor(i / 4) * 30}" width="28" height="28" fill="${c}"/>`).join(''));
add('style-sheet', '<style>rect{fill:red} .a{fill:blue} #b{fill:green;stroke:#000} g > .c{fill:orange} rect.d.e{fill:cyan} g rect:first-child{opacity:.5}</style><rect width="20" height="20"/><rect class="a" x="25" width="20" height="20"/><rect id="b" class="a" x="50" width="20" height="20"/><g><rect class="c" x="75" width="20" height="20"/><rect class="d e" y="30" width="20" height="20"/><rect class="d" x="30" y="30" width="20" height="20" style="fill:gray"/></g>');
add('style-more', '<style><![CDATA[ @media print { rect{fill:red} } rect[width="20"]{fill:lime} circle, ellipse { fill: brown !important } /* no */ * { stroke: navy } a:hover rect{fill:red}]]></style><rect width="20" height="20"/><circle cx="50" cy="20" r="15" style="fill:red"/><ellipse cx="90" cy="20" rx="20" ry="9" fill="red"/>');
add('style-given', '<rect class="q" width="60" height="60" fill="red"/><circle cx="70" cy="70" r="20"/>', { stylesheet: '.q { fill: teal } circle { fill: rgb(200 100 0 / 50%); stroke: black; stroke-width: 3px }' });
add('style-inherit', '<g fill="red" stroke="blue" stroke-width="4" color="green"><rect x="10" y="10" width="30" height="30"/><rect x="50" y="10" width="30" height="30" fill="currentColor" stroke="none"/><rect x="10" y="50" width="30" height="30" fill="inherit" stroke="currentColor"/></g>');
add('style-hidden', '<rect width="30" height="30" display="none"/><g visibility="hidden"><rect x="40" width="30" height="30"/><rect x="80" width="30" height="30" visibility="visible" fill="red"/></g>');
add('opacity-group', '<g opacity=".5"><rect x="10" y="10" width="50" height="50" fill="red"/><rect x="35" y="35" width="50" height="50" fill="blue"/></g><rect x="70" y="5" width="40" height="40" fill="green" fill-opacity=".33" stroke="#000" stroke-opacity=".66" stroke-width="6"/>');

// --- gradients and patterns
const stops = '<stop offset="0" stop-color="red"/><stop offset=".4" stop-color="#ff0" stop-opacity=".6"/><stop offset="1" stop-color="blue"/>';
add('gradient-line', `<linearGradient id="g">${stops}</linearGradient><rect x="10" y="10" width="100" height="80" fill="url(#g)"/>`);
add('gradient-turned', `<linearGradient id="g" x1="0" y1="0" x2="1" y2="1" gradientTransform="rotate(20)">${stops}</linearGradient><rect x="10" y="10" width="100" height="50" fill="url(#g)"/>`);
for (const how of ['reflect', 'repeat']) {
  add(`gradient-${how}`, `<linearGradient id="g" x1="20" x2="45" y1="0" y2="10" gradientUnits="userSpaceOnUse" spreadMethod="${how}">${stops}</linearGradient><rect width="120" height="100" fill="url(#g)"/>`, { allowed: [1.5, 0.05] });
}
add('gradient-round', `<radialGradient id="g">${stops}</radialGradient><rect x="10" y="10" width="100" height="80" fill="url(#g)"/>`);
add('gradient-focus', `<radialGradient id="g" cx=".5" cy=".5" r=".5" fx=".25" fy=".3" fr=".05">${stops}</radialGradient><circle cx="60" cy="50" r="45" fill="url(#g)"/>`);
add('gradient-round-repeat', `<radialGradient id="g" cx="60" cy="50" r="20" gradientUnits="userSpaceOnUse" spreadMethod="reflect">${stops}</radialGradient><rect width="120" height="100" fill="url(#g)"/>`, { allowed: [1.5, 0.05] });
add('gradient-linked', `<linearGradient id="a">${stops}</linearGradient><radialGradient id="b" xlink:href="#a" r=".7"/><linearGradient id="c" href="#a" y2="1" x2="0"/><rect width="55" height="80" fill="url(#b)"/><rect x="60" width="55" height="80" fill="url(#c)" stroke="url(#b)" stroke-width="8"/>`);
add('gradient-missing', '<rect width="50" height="50" fill="url(#no)"/><rect x="55" width="50" height="50" fill="url(#no) green"/><linearGradient id="e"/><rect y="55" width="50" height="40" fill="url(#e)" stroke="red"/>');
add('pattern-plain', '<pattern id="p" width="20" height="20" patternUnits="userSpaceOnUse"><rect width="10" height="10" fill="red"/><circle cx="15" cy="15" r="5" fill="blue"/></pattern><rect x="5" y="5" width="110" height="90" fill="url(#p)"/>');
add('pattern-turned', '<pattern id="p" width=".2" height=".25" patternTransform="rotate(30)" ><rect width="9" height="9" fill="green"/></pattern><circle cx="60" cy="50" r="45" fill="url(#p)" stroke="#000"/>', { allowed: [4, 0.05] });
add('pattern-moved', '<pattern id="p" x="7" y="3" width="20" height="20" patternUnits="userSpaceOnUse"><rect width="9" height="9" fill="green"/></pattern><pattern id="q" x=".1" y=".1" width=".3" height=".3" patternContentUnits="objectBoundingBox"><circle cx=".1" cy=".1" r=".1"/></pattern><rect x="5" y="5" width="110" height="40" fill="url(#p)"/><rect x="5" y="50" width="110" height="45" fill="url(#q)"/>', { allowed: [3, 0.02] });
add('pattern-view', '<pattern id="p" width="16" height="16" patternUnits="userSpaceOnUse" viewBox="0 0 4 4"><path d="M0 0L4 4" stroke="#000"/></pattern><rect width="120" height="100" fill="url(#p)"/>', { allowed: [3, 0.03] });

// --- clip, mask, use, markers
add('clip-shape', '<clipPath id="c"><circle cx="50" cy="50" r="40"/></clipPath><rect width="100" height="60" fill="red" clip-path="url(#c)"/>');
add('clip-box', '<clipPath id="c" clipPathUnits="objectBoundingBox"><path d="M.5 0L1 1H0z"/></clipPath><g clip-path="url(#c)"><rect x="10" y="10" width="80" height="80" fill="red"/><rect x="40" y="40" width="60" height="30" fill="blue"/></g>');
add('clip-clip', '<clipPath id="a"><rect x="30" y="0" width="40" height="100"/></clipPath><clipPath id="c" clip-path="url(#a)"><circle cx="50" cy="50" r="40"/><rect x="60" y="60" width="50" height="50"/></clipPath><rect width="120" height="100" fill="teal" clip-path="url(#c)"/>');
add('clip-rule', '<clipPath id="c"><path clip-rule="evenodd" d="M50 5 L80 95 L5 35 L95 35 L20 95z"/></clipPath><rect width="120" height="100" fill="teal" clip-path="url(#c)"/><rect width="20" height="20" fill="red" clip-path="url(#none)"/>');
add('clip-css', '<rect width="120" height="100" fill="teal" style="clip-path: circle(30px at 50px 50px)"/>');
add('mask-light', '<mask id="m"><rect width="120" height="100" fill="#888"/><circle cx="60" cy="50" r="30" fill="#fff"/><circle cx="60" cy="50" r="10" fill="red"/></mask><rect x="10" y="10" width="100" height="80" fill="blue" mask="url(#m)"/>');
add('mask-fade', `<linearGradient id="g"><stop stop-color="#fff"/><stop offset="1"/></linearGradient><mask id="m" maskContentUnits="objectBoundingBox"><rect width="1" height="1" fill="url(#g)"/></mask><rect x="10" y="10" width="100" height="80" fill="blue" mask="url(#m)"/>`);
add('mask-alpha', '<mask id="m" mask-type="alpha"><circle cx="60" cy="50" r="30" fill="#0008"/></mask><rect width="120" height="100" fill="blue" mask="url(#m)"/>');
add('use-many', '<defs><g id="s"><rect width="20" height="20" fill="inherit"/><circle cx="20" cy="20" r="5" fill="red"/></g><symbol id="y" viewBox="0 0 10 10"><circle cx="5" cy="5" r="7"/></symbol></defs><use xlink:href="#s" x="5" y="5" fill="green"/><use href="#s" transform="translate(50 10) rotate(20)" fill="blue"/><use href="#y" x="70" y="40" width="30" height="50" fill="purple"/>');
add('marker-line', '<marker id="a" markerWidth="8" markerHeight="8" refX="4" refY="4" orient="auto"><path d="M0 0L8 4L0 8z" fill="red"/></marker><marker id="b" viewBox="0 0 10 10" refX="5" refY="5" markerWidth="4" markerHeight="4"><circle cx="5" cy="5" r="5" fill="blue"/></marker><path d="M15 80 L40 20 L70 70 L105 25" fill="none" stroke="#000" stroke-width="2" marker-start="url(#b)" marker-mid="url(#b)" marker-end="url(#a)"/>');
add('marker-reverse', '<marker id="a" markerWidth="8" markerHeight="8" refX="0" refY="4" orient="auto-start-reverse" markerUnits="userSpaceOnUse"><path d="M0 0L8 4L0 8z" fill="red"/></marker><path d="M25 80 C 40 20 70 70 95 25" fill="none" stroke="#000" stroke-width="2" marker-start="url(#a)" marker-end="url(#a)"/>');

// --- filters and blending
add('filter-blur', '<filter id="f"><feGaussianBlur stdDeviation="4"/></filter><rect x="30" y="25" width="60" height="50" fill="red" filter="url(#f)"/>', { allowed: [1, 0.002] });
add('filter-blur-uneven', '<filter id="f" x="-50%" y="-50%" width="200%" height="200%"><feGaussianBlur stdDeviation="9 1"/></filter><circle cx="60" cy="50" r="20" fill="green" filter="url(#f)"/>', { allowed: [1, 0.002] });
add('filter-shadow', '<filter id="f"><feDropShadow dx="4" dy="5" stdDeviation="3" flood-color="#000" flood-opacity=".6"/></filter><rect x="25" y="20" width="60" height="50" rx="8" fill="gold" filter="url(#f)"/>', { allowed: [1, 0.002] });
add('filter-shadow-old', '<filter id="f" height="130%"><feGaussianBlur in="SourceAlpha" stdDeviation="3"/><feOffset dx="2" dy="4" result="o"/><feComponentTransfer><feFuncA type="linear" slope=".5"/></feComponentTransfer><feMerge><feMergeNode/><feMergeNode in="SourceGraphic"/></feMerge></filter><circle cx="60" cy="45" r="28" fill="teal" filter="url(#f)"/>', { allowed: [1, 0.002] });
add('filter-colours', '<filter id="a"><feColorMatrix type="saturate" values=".2"/></filter><filter id="b"><feColorMatrix type="hueRotate" values="120"/></filter><filter id="c" color-interpolation-filters="sRGB"><feColorMatrix values="0 1 0 0 0 1 0 0 0 0 0 0 1 0 .3 0 0 0 .8 0"/></filter><rect width="35" height="80" fill="#d42" filter="url(#a)"/><rect x="40" width="35" height="80" fill="#d42" filter="url(#b)"/><rect x="80" width="35" height="80" fill="#d42" filter="url(#c)"/>', { allowed: [1, 0.002] });
add('filter-blend', '<filter id="f" x="0" y="0" width="1" height="1"><feFlood flood-color="#4af" result="b"/><feBlend in="SourceGraphic" in2="b" mode="multiply"/><feComposite operator="in" in2="SourceAlpha"/></filter><circle cx="60" cy="50" r="40" fill="#fa4" filter="url(#f)"/>', { allowed: [1, 0.002] });
add('filter-morph', '<filter id="a"><feMorphology radius="3"/></filter><filter id="b"><feMorphology operator="dilate" radius="3 1"/></filter><path d="M10 10h40v40h-10v-30h-30z" filter="url(#a)"/><path d="M70 10h30v40h-10v-30h-20z" filter="url(#b)"/>', { allowed: [1, 0.002] });
add('filter-css', '<rect x="20" y="20" width="60" height="50" fill="tomato" style="filter: blur(2px) grayscale(50%)"/><circle cx="90" cy="70" r="15" fill="blue" filter="drop-shadow(3px 3px 2px red)"/>', { allowed: [1, 0.002] });
add('filter-noise', '<filter id="f" x="0" y="0" width="1" height="1"><feTurbulence baseFrequency=".05" numOctaves="3" seed="2"/></filter><rect width="100" height="80" filter="url(#f)"/>', { allowed: [2, 0.02] });
add('filter-displace', '<filter id="f" x="0" y="0" width="1" height="1"><feTurbulence type="fractalNoise" baseFrequency=".04"/><feDisplacementMap in="SourceGraphic" scale="20" xChannelSelector="R" yChannelSelector="G"/></filter><circle cx="60" cy="50" r="35" fill="red" filter="url(#f)"/>', { allowed: [3, 0.02] });
add('filter-convolve', '<filter id="f"><feConvolveMatrix order="3" kernelMatrix="0 -1 0 -1 5 -1 0 -1 0"/></filter><circle cx="60" cy="50" r="35" fill="#a63" filter="url(#f)"/>', { allowed: [1, 0.005] });
add('filter-missing', '<rect width="50" height="50" fill="red" filter="url(#no)"/><filter id="e"/><rect x="60" width="50" height="50" fill="blue" filter="url(#e)"/>');
for (const mode of ['multiply', 'screen', 'overlay', 'darken', 'color-dodge', 'color-burn', 'hard-light', 'soft-light', 'difference', 'exclusion', 'hue', 'saturation', 'color', 'luminosity']) {
  add(`blend-${mode}`, `<rect width="80" height="70" fill="#d84"/><circle cx="70" cy="60" r="35" fill="#48c" fill-opacity=".8" style="mix-blend-mode:${mode}"/>`, { allowed: [0.6, 0.002] });
}

// --- pictures
const dot = 'data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAQAAAAECAYAAACp8Z5+AAAANElEQVR42hWLQQ0AQAzCkLj3lCAHiTjY9R4NpAFJ3pEvULo0voGMt6QURLwhmy/KpSyg9AcNySKTFFi0aAAAAABJRU5ErkJggg==';
add('image-png', `<image x="10" y="10" width="64" height="64" href="${dot}"/>`, { allowed: [1, 0.01] });
add('image-fit', `<image x="10" y="10" width="90" height="40" href="${dot}"/><image x="10" y="55" width="90" height="40" preserveAspectRatio="xMaxYMin slice" href="${dot}"/><image x="100" y="80" href="${dot}"/>`, { allowed: [1, 0.01] });
add('image-outside', '<image width="50" height="50" href="file:///etc/passwd"/><image width="50" height="50" href="http://127.0.0.1/a.png"/><rect x="60" width="20" height="20"/>');
const insides = {
  plain: '<svg xmlns="http://www.w3.org/2000/svg" width="40" height="40"><circle cx="20" cy="20" r="20" fill="red"/></svg>',
  box: '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 40 20"><rect width="40" height="20" fill="red"/><circle cx="20" cy="10" r="9" fill="blue"/></svg>',
  both: '<svg xmlns="http://www.w3.org/2000/svg" width="40" height="40" viewBox="0 0 80 80"><circle cx="40" cy="40" r="38" fill="green"/></svg>',
  none: '<svg xmlns="http://www.w3.org/2000/svg"><circle cx="20" cy="20" r="20" fill="red"/></svg>'
};
for (const [name, text] of Object.entries(insides)) {
  const href = `href="data:image/svg+xml;base64,${Buffer.from(text).toString('base64')}"`;
  add(`image-svg-${name}`, `<image x="5" y="5" width="60" height="35" ${href}/><image x="5" y="50" height="45" ${href}/><image x="70" y="5" width="45" height="90" preserveAspectRatio="none" ${href}/>`);
}

// --- text
const text = (name, body, more = {}) => add(`text-${name}`, svg(body, 260, 70), { allowed: letters, ...more });
text('plain', '<text x="10" y="40" font-size="24">Hello, world</text>');
text('sans', '<text x="10" y="40" font-size="24" font-family="Arial, sans-serif">Hamburgefonts 123</text>');
text('dejavu', '<text x="10" y="40" font-size="22" font-family="DejaVu Sans">Typography AVAT</text>');
text('bold', '<text x="10" y="40" font-size="24" font-family="sans-serif" font-weight="bold">Bold text &amp; more</text>');
text('italic', '<text x="10" y="40" font-size="24" font-family="serif" font-style="italic">Slanted words</text>');
text('mono', '<text x="10" y="40" font-size="20" font-family="monospace">let x = 12;</text>');
text('middle', '<text x="130" y="35" font-size="26" text-anchor="middle" dominant-baseline="middle" fill="#c00">Centred</text><path d="M130 0V70M0 35H260" stroke="#0004"/>');
text('end', '<text x="250" y="40" font-size="26" text-anchor="end" font-family="Lato">right <tspan fill="blue" font-weight="700">side</tspan></text>');
text('spans', '<text x="10" y="20" font-size="16">first<tspan x="10" dy="1.4em">second line</tspan><tspan x="10" dy="20" font-size="10">third</tspan></text>');
text('outline', '<text x="10" y="50" font-size="48" font-family="Roboto" font-weight="900" fill="gold" stroke="#000" stroke-width="2">Outline</text>');
text('lines', '<text x="10" y="40" font-size="24" text-decoration="underline line-through" letter-spacing="3">decorated</text>');
text('spaces', '<text x="10" y="30" font-size="18">  a   b\n  c <tspan> d </tspan> e</text><text x="10" y="60" font-size="18" xml:space="preserve">  a   b  c</text>');
text('hebrew', '<text x="10" y="40" font-size="24" font-family="DejaVu Sans">abc \u05e9\u05dc\u05d5\u05dd 12</text>');
text('greek', '<text x="10" y="40" font-size="24">\u0395\u03bb\u03bb\u03b7\u03bd\u03b9\u03ba\u03ac \u0416\u0443\u043a</text>');
text('turned', '<text transform="translate(20 60) rotate(-12)" font-size="24" font-family="Helvetica" fill="url(#g)">Turned about</text><linearGradient id="g"><stop stop-color="red"/><stop offset="1" stop-color="blue"/></linearGradient>');
text('small', '<text x="10" y="20" font-size="9" font-family="Verdana">The quick brown fox jumps over the lazy dog</text><text x="10" y="40" font-size="12">The quick brown fox jumps over the lazy dog</text>', { allowed: [3.5, 0.06] });
text('clip', '<clipPath id="c"><text x="10" y="50" font-size="50" font-weight="bold">CLIP</text></clipPath><rect width="260" height="70" fill="purple" clip-path="url(#c)"/>');
text('fine-print', '<text x="10" y="40" font-size="24" font-family="DejaVu Serif">office &#64257; ffl</text>');

// --- how the file is written
add('file-entities', `<?xml version="1.0"?><!DOCTYPE svg [<!ENTITY c "red"><!ENTITY s "<rect width='30' height='30' fill='&c;'/>">]>${svg('&s;<circle cx="60" cy="60" r="20" fill="&c;"/>')}`);
add('file-namespaces', '<rect width="20" height="20"/><x:rect xmlns:x="http://example.org/x" x="30" width="20" height="20"/><foreignObject width="50" height="50"><div xmlns="http://www.w3.org/1999/xhtml">no</div></foreignObject><sodipodi:namedview xmlns:sodipodi="urn:s"/><unknown><rect x="60" width="20" height="20" fill="red"/></unknown>');
add('file-switch', '<switch><rect width="20" height="20" systemLanguage="fr"/><rect x="30" width="20" height="20" fill="green" systemLanguage="en"/><rect x="60" width="20" height="20"/></switch><a href="x"><rect y="30" width="20" height="20"/></a>');
add('file-bad-values', '<rect width="abc" height="20"/><rect width="20" height="-5"/><circle r="-3"/><rect x="30" width="30" height="30" fill="red" stroke-width="-4" stroke="blue"/><path d="M10 50 L30 50 L30 70 X 99 Q" fill="green"/><polygon points="50,50 70,50 70" fill="blue"/>');
for (const [name, text] of [['cut', '<svg xmlns="http://www.w3.org/2000/svg" width="9" height="9"><rect'], ['mismatch', '<svg xmlns="http://www.w3.org/2000/svg" width="9" height="9"><g></svg>'], ['empty', svg('', 0, 0)], ['entity', svg('&no;')], ['none', `<svg ${open}></svg>`]]) add(`bad-${name}`, text);

export { drawings };
