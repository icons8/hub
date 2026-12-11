// The check of the hubs' palette (shell/hubcolor.mjs): every colour keeps 3:1 (WCAG 1.4.11, graphics) against the
// surfaces of the app in both themes and against the white mark drawn on it, and any two stay apart for the eye, also
// for the three common kinds of colour blindness. `node tools/hubcolors.mjs` prints the table and exits 1 when it fails;
// test/hubcolor.test.mjs runs the same check.
import path from "node:path";
import { fileURLToPath } from "node:url";

import { PALETTE } from "../shell/hubcolor.mjs";

// the app's surfaces: the page behind the rows and the rows' own plate, light and dark (shell/index.html, iOS and Android)
export const SURFACES = { "light bg": "#f1f1f3", "light card": "#ffffff", "dark bg": "#121214", "dark card": "#1c1c1f" };
export const MIN_CONTRAST = 3;
export const MIN_APART = 25;      // CIE76 distance between two colours seen normally
export const MIN_APART_CVD = 5;   // and as seen with protanopia, deuteranopia or tritanopia: never the same colour (ten colours
                                  // cannot all be far apart there — the name stays beside the colour)

const rgb = (hex) => [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16));
const lin = (c) => { c /= 255; return c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4; };
const luminance = (hex) => { const [r, g, b] = rgb(hex).map(lin); return 0.2126 * r + 0.7152 * g + 0.0722 * b; };

export function contrast(a, b) {
  const x = luminance(a), y = luminance(b);
  return (Math.max(x, y) + 0.05) / (Math.min(x, y) + 0.05);
}

// Machado et al. 2009, severity 1, on linear RGB
const CVD = {
  protan: [[0.152286, 1.052583, -0.204868], [0.114503, 0.786281, 0.099216], [-0.003882, -0.048116, 1.051998]],
  deutan: [[0.367322, 0.860646, -0.227968], [0.280085, 0.672501, 0.047413], [-0.011820, 0.042940, 0.968881]],
  tritan: [[1.255528, -0.076749, -0.178779], [-0.078411, 0.930809, 0.147602], [0.004733, 0.691367, 0.303900]],
};

function lab(linear) {
  const [r, g, b] = linear;
  const X = (0.4124 * r + 0.3576 * g + 0.1805 * b) / 0.95047, Y = 0.2126 * r + 0.7152 * g + 0.0722 * b;
  const Z = (0.0193 * r + 0.1192 * g + 0.9505 * b) / 1.08883;
  const f = (t) => (t > 0.008856 ? Math.cbrt(t) : 7.787 * t + 16 / 116);
  return [116 * f(Y) - 16, 500 * (f(X) - f(Y)), 200 * (f(Y) - f(Z))];
}

export function apart(a, b, kind) {
  const see = (hex) => {
    const c = rgb(hex).map(lin);
    return lab(kind ? CVD[kind].map((row) => Math.min(1, Math.max(0, row[0] * c[0] + row[1] * c[1] + row[2] * c[2]))) : c);
  };
  const p = see(a), q = see(b);
  return Math.hypot(p[0] - q[0], p[1] - q[1], p[2] - q[2]);
}

// the failures, as words; none — the palette holds
export function check(palette = PALETTE) {
  const bad = [];
  for (const c of palette) {
    for (const [name, surface] of Object.entries({ ...SURFACES, "white mark": "#ffffff" })) {
      const r = contrast(c, surface);
      if (r < MIN_CONTRAST) bad.push(`${c} on ${name}: ${r.toFixed(2)} < ${MIN_CONTRAST}`);
    }
  }
  for (let i = 0; i < palette.length; i++) {
    for (let j = i + 1; j < palette.length; j++) {
      for (const kind of [undefined, "protan", "deutan", "tritan"]) {
        const d = apart(palette[i], palette[j], kind), min = kind ? MIN_APART_CVD : MIN_APART;
        if (d < min) bad.push(`${palette[i]} and ${palette[j]}${kind ? ` (${kind})` : ""}: ${d.toFixed(1)} < ${min}`);
      }
    }
  }
  return bad;
}

if (process.argv[1] && fileURLToPath(import.meta.url) === path.resolve(process.argv[1])) {
  for (const c of PALETTE) {
    console.log(c, Object.entries({ ...SURFACES, "white mark": "#ffffff" }).map(([n, s]) => `${n} ${contrast(c, s).toFixed(2)}`).join("  "));
  }
  const bad = check();
  console.log(bad.length ? "FAIL\n" + bad.join("\n") : `ok: ${PALETTE.length} colours`);
  process.exit(bad.length ? 1 : 0);
}
