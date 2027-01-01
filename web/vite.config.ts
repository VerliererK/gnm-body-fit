import { createHash } from 'node:crypto';
import fs from 'node:fs';
import path from 'node:path';
import { defineConfig, type Plugin } from 'vite';
import react from '@vitejs/plugin-react';
import tailwindcss from '@tailwindcss/vite';

const STRICT_CSP =
  "default-src 'none'; script-src 'self' 'wasm-unsafe-eval'; worker-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' blob: data:; media-src 'self' blob: data:; connect-src 'self'; manifest-src 'self'; base-uri 'none'; form-action 'none'; object-src 'none'";

function productionCspPlugin(): Plugin {
  return {
    name: 'gnm-production-csp',
    apply: 'build',
    transformIndexHtml(html) {
      return html.replace(
        '<meta charset="UTF-8" />',
        `<meta charset="UTF-8" />\n    <meta http-equiv="Content-Security-Policy" content="${STRICT_CSP}" />`,
      );
    },
  };
}

function collectShellFiles(distDir: string): { files: string[]; totalBytes: number; revision: string } {
  const files: string[] = [];
  const walk = (dir: string) => {
    for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
      const full = path.join(dir, entry.name);
      if (entry.isDirectory()) {
        walk(full);
        continue;
      }
      const rel = path.relative(distDir, full).split(path.sep).join('/');
      // Skip SW itself, shell-manifest (added separately), license/notice docs, and large model binaries owned by resources.mjs
      if (rel === 'sw.js' || rel === 'shell-manifest.json') continue;
      if (/\.(bin|onnx|wasm|txt|md)$/i.test(rel)) continue;
      files.push(`./${rel}`);
    }
  };
  walk(distDir);
  files.sort();

  const hash = createHash('sha256');
  let totalBytes = 0;
  for (const rel of files) {
    const full = path.join(distDir, rel.slice(2));
    const buf = fs.readFileSync(full);
    totalBytes += buf.byteLength;
    hash.update(rel);
    hash.update('\0');
    hash.update(buf);
  }
  const revision = hash.digest('hex').slice(0, 16);
  return { files, totalBytes, revision };
}

function pwaShellManifestPlugin(): Plugin {
  let outDir = 'dist';
  return {
    name: 'gnm-pwa-shell-manifest',
    apply: 'build',
    configResolved(cfg) {
      outDir = path.resolve(cfg.root, cfg.build.outDir);
    },
    closeBundle() {
      const { files, totalBytes, revision } = collectShellFiles(outDir);
      const manifest = { revision, totalBytes, files };
      fs.writeFileSync(path.join(outDir, 'shell-manifest.json'), JSON.stringify(manifest, null, 2));

      const swPath = path.join(outDir, 'sw.js');
      if (fs.existsSync(swPath)) {
        const src = fs.readFileSync(swPath, 'utf-8');
        const header =
          `// Auto-generated shell manifest by Vite build\n` +
          `const BUILD_REVISION = ${JSON.stringify(revision)};\n` +
          `const BUILD_SHELL_FILES = ${JSON.stringify(files)};\n`;
        fs.writeFileSync(swPath, `${header}\n${src}`);
      }
    },
  };
}

export default defineConfig({
  base: './',
  plugins: [react(), tailwindcss(), productionCspPlugin(), pwaShellManifestPlugin()],
  server: {
    host: '127.0.0.1',
    port: 5173,
  },
  build: {
    outDir: 'dist',
    sourcemap: false,
    target: 'es2022',
  },
  test: {
    environment: 'jsdom',
    include: ['src/**/*.test.ts', 'src/**/*.test.tsx'],
  },
});
