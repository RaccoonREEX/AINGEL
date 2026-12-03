// Builds the AINGEL browser extension into web/extension/dist (load it unpacked in Chrome or Edge).
// Usage (from web/): npm run build:extension
import { build } from "vite";
import { cpSync, mkdirSync, rmSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const here = dirname(fileURLToPath(import.meta.url));
const web = join(here, "..");
const dist = join(here, "dist");
rmSync(dist, { recursive: true, force: true });
mkdirSync(dist, { recursive: true });

for (const name of ["content", "background", "offscreen", "popup", "bridge"]) {
  await build({
    configFile: false,
    root: web,
    logLevel: "warn",
    publicDir: false,
    define: { "process.env.NODE_ENV": JSON.stringify("production") },
    build: {
      outDir: dist,
      emptyOutDir: false,
      minify: true,
      lib: { entry: join(here, "src", name + ".ts"), formats: ["iife"], name: "aingel_" + name, fileName: () => name + ".js" },
      rolldownOptions: { output: { comments: { legal: true } } },
    },
  });
}
for (const file of ["manifest.json", "managed_schema.json", "popup.html", "offscreen.html", "icon16.png", "icon48.png", "icon128.png"]) {
  cpSync(join(here, file), join(dist, file));
}
console.log("AINGEL extension built:", dist);
