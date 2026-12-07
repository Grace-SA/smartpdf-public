import path from "node:path";
import { tmpdir } from "node:os";
import { fileURLToPath, pathToFileURL } from "node:url";
import { readFile } from "node:fs/promises";
import { readFileSync } from "node:fs";
import { createWordService, runStirling } from "../word/service.mjs";
import { checkDocx } from "./docx-check.mjs";

const taskPolicy = JSON.parse(
  readFileSync(new URL("./task-policy.json", import.meta.url), "utf8"),
);

const linuxWorker = process.env.PDFWORD_LINUX_WORKER === "1";
const linuxOcr =
  linuxWorker &&
  ["tesseract", "tesseract-oxr"].includes(process.env.PDFWORD_OCR_ENGINE);
const runner = fileURLToPath(
  new URL(
    linuxWorker
      ? "./linux_runner.py"
      : process.env.PDFWORD_LOCAL_V2 === "1"
        ? "./local_runner.py"
        : "./runner.py",
    import.meta.url,
  ),
);
export function createPdfWordService(options = {}) {
  const reconstruction = linuxWorker || process.env.PDFWORD_LOCAL_V2 === "1";
  return createWordService({
    ...options,
    format: "pdfword",
    processingTtlMs:
      1000 *
      (reconstruction
        ? taskPolicy.queuedTaskSeconds
        : taskPolicy.legacyQueuedTaskSeconds),
    capabilities: {
      reconstruction,
      ...(linuxOcr ? { ocrEngine: process.env.PDFWORD_OCR_ENGINE } : {}),
      nativeTables: reconstruction && Boolean(process.env.PDFWORD_TABLE_PYTHON),
      reviewCandidate:
        reconstruction && process.env.PDFWORD_REVIEW_CANDIDATE === "1",
      stirlingNative:
        process.env.PDFWORD_LOCAL_V2 === "1" &&
        process.env.PDFWORD_NATIVE_ENGINE === "stirling" &&
        Boolean(process.env.PDFWORD_STIRLING_RUNTIME),
      ocr:
        linuxOcr ||
        (process.env.PDFWORD_LOCAL_V2 === "1" &&
          Boolean(
            process.env.PDFWORD_OCR_PYTHON && process.env.PDFWORD_MODEL_ROOT,
          )),
    },
    root:
      options.root ||
      process.env.PDFWORD_DATA_DIR ||
      path.join(tmpdir(), "smartpdf-pdfword-tasks"),
    origin:
      options.origin ||
      process.env.PDFWORD_PUBLIC_ORIGIN ||
      "http://127.0.0.1:4280",
    execute:
      options.execute ||
      ((job, update) =>
        runStirling(
          job,
          update,
          runner,
          reconstruction ? taskPolicy.workerGuardSeconds * 1000 : 300000,
        )),
    validate:
      options.validate ||
      (async (file) => {
        const actual = await checkDocx(file);
        const expected = JSON.parse(
          await readFile(
            path.join(path.dirname(file), "expected.json"),
            "utf8",
          ),
        );
        if (
          !Number.isInteger(expected.pages) ||
          expected.pages < 1 ||
          expected.pages > 200
        )
          throw Error("Invalid source page count");
        if (
          expected.schema === 2 &&
          (actual.sourceMarkers !== expected.pages ||
            actual.images !== expected.images ||
            actual.tables !== expected.tables)
        )
          throw Error("Word content does not match the conversion manifest");
        return { pages: expected.pages };
      }),
  });
}
if (
  process.argv[1] &&
  pathToFileURL(path.resolve(process.argv[1])).href === import.meta.url
) {
  await runStirling({ directory: "--reap" }, () => {}, runner);
  const service = await createPdfWordService();
  service.server.listen(Number(process.env.PDFWORD_PORT || 4283), "127.0.0.1");
  for (const signal of ["SIGINT", "SIGTERM"])
    process.once(signal, () => void service.close());
}
