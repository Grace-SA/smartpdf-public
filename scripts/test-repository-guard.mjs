// Synthetic index-only probes; no personal files are created or opened.
import { spawnSync } from "node:child_process";
const rootCheck = spawnSync(
  process.execPath,
  ["scripts/check-repository.mjs"],
  {
    encoding: "utf8",
  },
);
if (rootCheck.status !== 0)
  throw new Error(
    "Repository guard must accept a clean repository/worktree root.",
  );
const nestedCheck = spawnSync(process.execPath, ["check-repository.mjs"], {
  cwd: "scripts",
  encoding: "utf8",
});
if (
  nestedCheck.status === 0 ||
  !nestedCheck.stderr.includes("Run from the Smart PDF repository root")
)
  throw new Error("Repository guard must reject a nested working directory.");
const git = (args, input) => {
  const result = spawnSync("git", args, { encoding: "utf8", input });
  if (result.status !== 0) throw new Error("Git index probe operation failed.");
  return result.stdout.trim();
};
const probes = [
  { path: ".env.repository-check-probe", body: "synthetic repository check" },
  {
    path: "tests/repository-check-probe.txt",
    body: "example=" + "AK" + "IA" + "A".repeat(16),
  },
  {
    path: "tests/fixtures/repository-check-probe.pdf",
    body: "%PDF-1.7 synthetic unapproved test asset",
  },
  ...["proj-", "svcacct-", "admin-", ""].map((scope) => ({
    path: "tests/repository-check-probe.txt",
    body: ["sk", "-", scope, "Z".repeat(48)].join(""),
    redacted: true,
  })),
];
for (const probe of probes) {
  if (git(["ls-files", "--", probe.path]))
    throw new Error("A probe path is already in use.");
  try {
    const oid = git(["hash-object", "-w", "--stdin"], probe.body);
    git([
      "update-index",
      "--add",
      "--cacheinfo",
      `100644,${oid},${probe.path}`,
    ]);
    const result = spawnSync(
      process.execPath,
      ["scripts/check-repository.mjs"],
      { encoding: "utf8" },
    );
    const expected = probe.redacted ? "Possible OpenAI credential" : probe.path;
    if (
      result.status !== 1 ||
      !result.stderr.includes(expected) ||
      (probe.redacted && (result.stderr + result.stdout).includes(probe.body))
    )
      throw new Error("Repository guard did not reject a synthetic probe.");
  } finally {
    git(["update-index", "--force-remove", probe.path]);
  }
}
console.log(
  `All ${probes.length} synthetic repository guard probes were rejected correctly.`,
);

const { mkdtempSync, writeFileSync, rmSync } = await import("node:fs");
const { tmpdir } = await import("node:os");
const { join } = await import("node:path");
const { brotliCompressSync, gzipSync } = await import("node:zlib");
const dir = mkdtempSync(join(tmpdir(), "smartpdf-public-bundle-"));
try {
  const fake = ["sk", "-proj-", "X".repeat(40)].join("");
  const check = () =>
    spawnSync(
      process.execPath,
      ["scripts/check-browser-credentials.mjs", dir],
      { encoding: "utf8" },
    );
  for (const [name, pack] of [
    ["app.js", (b) => b],
    ["app.js.br", brotliCompressSync],
    ["app.js.gz", gzipSync],
  ]) {
    const path = join(dir, name);
    writeFileSync(path, pack(Buffer.from(fake)));
    const result = check();
    if (
      result.status !== 1 ||
      !result.stdout.includes("1 flagged") ||
      (result.stdout + result.stderr).includes(fake)
    )
      throw new Error("Synthetic browser credential probe failed.");
    rmSync(path);
  }
  writeFileSync(
    join(dir, "app.js"),
    "const message = 'API key is configured on the server';",
  );
  if (check().status !== 0)
    throw new Error("Clean browser artifact was blocked.");
} finally {
  rmSync(dir, { recursive: true, force: true });
}
