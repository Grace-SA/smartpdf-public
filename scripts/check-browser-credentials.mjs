import { readFile, readdir } from "node:fs/promises";
import { join } from "node:path";
import { brotliDecompressSync, gunzipSync } from "node:zlib";
import { hasOpenAIKey } from "./openai-key-check.mjs";

const directory = process.argv[2] || "dist";
let checked = 0;
let flagged = 0;
async function inspect(directory) {
  for (const entry of await readdir(directory, { withFileTypes: true })) {
    const path = join(directory, entry.name);
    if (entry.isDirectory()) await inspect(path);
    else if (entry.isFile()) {
      const raw = await readFile(path);
      const bytes = path.endsWith(".br")
        ? brotliDecompressSync(raw)
        : path.endsWith(".gz")
          ? gunzipSync(raw)
          : raw;
      checked++;
      if (hasOpenAIKey(path) || hasOpenAIKey(bytes.toString("latin1")))
        flagged++;
    } else throw new Error("Unexpected browser artifact entry type");
  }
}
await inspect(directory);
console.log(
  `Browser artifact credential check: ${checked} files, ${flagged} flagged.`,
);
if (!checked || flagged) process.exitCode = 1;
