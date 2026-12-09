// Bundle the same navigation and styles used by the Office tools for the independent PPT origin.
import { build } from "vite";
import { copyFile } from "node:fs/promises";
import { fileURLToPath } from "node:url";
const here = (name) => fileURLToPath(new URL(name, import.meta.url));
await build({
  configFile: false,
  root: here("web/"),
  base: "./",
  publicDir: false,
  define: {
    "import.meta.env.VITE_ENABLE_EXCEL": '"true"',
    "import.meta.env.VITE_ENABLE_PDF_EXCEL": '"true"',
  },
  esbuild: { jsx: "automatic" },
  build: { outDir: here("dist/web/"), emptyOutDir: true },
});
await copyFile(here("web/app.js"), here("dist/web/app.js"));
