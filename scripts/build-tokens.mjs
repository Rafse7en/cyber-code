import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const root = path.resolve(__dirname, '..');
const srcPath = path.join(root, 'tokens', 'cyber-tokens.json');
const outPath = path.join(root, 'public', 'styles', 'tokens.css');

const data = JSON.parse(fs.readFileSync(srcPath, 'utf8'));

function resolveRef(val) {
  if (typeof val !== 'string' || !val.startsWith('{') || !val.endsWith('}')) return val;
  const parts = val.slice(1, -1).split('.');
  let cur = data;
  for (const p of parts) {
    cur = cur?.[p];
  }
  return cur?.$value ?? val;
}

const lines = [
  '/* Auto-generated from tokens/cyber-tokens.json via scripts/build-tokens.mjs */',
  ':root {',
];

// Typography
for (const [k, v] of Object.entries(data.primitive.fontFamily)) {
  const fonts = v.$value.map((f) => (f.includes(' ') ? `"${f}"` : f)).join(', ');
  lines.push(`  --font-${k}: ${fonts};`);
}
for (const [k, v] of Object.entries(data.primitive.fontSize)) {
  lines.push(`  --text-${k}: ${v.$value};`);
}
for (const [k, v] of Object.entries(data.primitive.space)) {
  lines.push(`  --space-${k}: ${v.$value};`);
}
for (const [k, v] of Object.entries(data.primitive.radius)) {
  lines.push(`  --radius-${k}: ${v.$value};`);
}
for (const [k, v] of Object.entries(data.primitive.duration)) {
  lines.push(`  --duration-${k}: ${v.$value};`);
}
lines.push('  --ease-out: cubic-bezier(0.16, 1, 0.3, 1);');
lines.push('  --leading-tight: 1.15;');
lines.push('  --leading-normal: 1.55;');
lines.push('  --touch-min: 40px;');

// Dark semantic defaults
for (const [k, v] of Object.entries(data.semantic.dark)) {
  lines.push(`  --${k}: ${resolveRef(v)};`);
}
lines.push('  --shadow-focus: 0 0 0 2px var(--surface-page), 0 0 0 4px var(--action-primary);');
lines.push('  --shadow-panel: 0 8px 24px rgba(2, 10, 20, 0.42);');
lines.push('}');
lines.push('');
lines.push('[data-theme="light"] {');
for (const [k, v] of Object.entries(data.semantic.light)) {
  lines.push(`  --${k}: ${resolveRef(v)};`);
}
lines.push('  --shadow-panel: 0 6px 20px rgba(15, 35, 52, 0.10);');
lines.push('}');
lines.push('');

fs.mkdirSync(path.dirname(outPath), { recursive: true });
fs.writeFileSync(outPath, lines.join('\n'), 'utf8');
console.log(`Generated ${outPath}`);
