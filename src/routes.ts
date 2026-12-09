export const toolGroups = [
  "Organize PDF",
  "Convert PDF",
  "Optimize PDF",
  "Sign & mark",
  "PDF security",
] as const;

// All public tool discovery surfaces share this catalogue.
export const toolCatalog = {
  pdfword: {
    path: "/pdf-to-word/",
    title: "PDF to Word",
    label: "PDF to Word",
    summary:
      "Convert selectable text and tables to Word, with optional AI recognition for difficult pages.",
    group: "Convert PDF",
  },
  pdfExcel: {
    path: "/pdf-to-excel/",
    title: "PDF to Excel",
    label: "PDF to Excel",
    summary: "Extract PDF tables into Excel with self-hosted processing.",
    group: "Convert PDF",
  },
  pdfPpt: {
    path: "/pdf-to-powerpoint/",
    title: "PDF to PowerPoint",
    label: "PDF to PowerPoint",
    summary: "Convert PDF pages to editable PowerPoint slides.",
    group: "Convert PDF",
  },
  ppt: {
    path: "/powerpoint-to-pdf/",
    title: "PowerPoint to PDF",
    label: "PowerPoint to PDF",
    summary:
      "Convert a PPTX with cloud processing. Keep the original slide size.",
    group: "Convert PDF",
  },
  excel: {
    path: "/excel-to-pdf/",
    title: "Excel to PDF",
    label: "Excel to PDF",
    summary: "Choose worksheets and convert an XLSX with cloud processing.",
    group: "Convert PDF",
  },
  word: {
    path: "/word-to-pdf/",
    title: "Word to PDF",
    label: "Word to PDF",
    summary: "Convert a DOCX with cloud processing. Preview before sharing.",
    group: "Convert PDF",
  },
  combine: {
    path: "/merge-pdf/",
    title: "Merge PDF",
    label: "Combine PDFs",
    summary: "Combine PDFs in the order you choose.",
    group: "Organize PDF",
  },
  split: {
    path: "/split-pdf/",
    title: "Split PDF",
    label: "Split a PDF",
    summary: "Separate pages into the files you need.",
    group: "Organize PDF",
  },
  organize: {
    path: "/organize-pdf/",
    title: "Organize PDF",
    label: "Organize pages",
    summary: "Reorder, rotate and remove PDF pages.",
    group: "Organize PDF",
  },
  photos: {
    path: "/images-to-pdf/",
    title: "Images to PDF",
    label: "Turn Photos into PDF",
    summary: "Turn up to 20 photos into one PDF.",
    group: "Convert PDF",
  },
  sign: {
    path: "/sign-pdf/",
    title: "Sign PDF",
    label: "Sign PDF",
    summary: "Draw, type or add an image signature.",
    group: "Sign & mark",
  },
  compress: {
    path: "/compress-pdf/",
    title: "Compress PDF",
    label: "Compress PDF",
    summary: "Reduce file size while preserving common structure.",
    group: "Optimize PDF",
  },
  rotate: {
    path: "/rotate-pdf/",
    title: "Rotate PDF",
    label: "Rotate PDF",
    summary: "Turn one page or your whole PDF the right way.",
    group: "Organize PDF",
  },
  raster: {
    path: "/pdf-to-jpg/",
    title: "PDF to JPG / PNG",
    label: "PDF to JPG / PNG",
    summary: "Save PDF pages as JPG or PNG images.",
    group: "Convert PDF",
  },
  watermark: {
    path: "/watermark-pdf/",
    title: "Watermark PDF",
    label: "Watermark PDF",
    summary: "Add a text or image watermark privately.",
    group: "Sign & mark",
  },
  numbers: {
    path: "/add-page-numbers/",
    title: "Page Numbers",
    label: "Add page numbers",
    summary: "Number PDF pages, with an optional cover page.",
    group: "Sign & mark",
  },
  unlock: {
    path: "/unlock-pdf/",
    title: "Unlock PDF",
    label: "Unlock PDF",
    summary: "Remove a known password on your device.",
    group: "PDF security",
  },
  protect: {
    path: "/protect-pdf/",
    title: "Protect PDF",
    label: "Protect PDF",
    summary: "Add an opening password on your device.",
    group: "PDF security",
  },
} as const;

export type DiscoveryTool = keyof typeof toolCatalog;
// The PowerPoint converter serves its own document at the same-origin URL.
export type PublicTool = Exclude<DiscoveryTool, "pdfPpt">;
export const catalogTools = Object.keys(toolCatalog) as DiscoveryTool[];
export const publicTools = catalogTools.filter(
  (id): id is PublicTool => id !== "pdfPpt",
);
// Protect source remains reviewable while its separate release acceptance is pending.
export const enabledTools = (
  includeProtect = false,
  includeExcel = false,
  includePdfExcel = false,
  includePdfWord = true,
): PublicTool[] =>
  publicTools.filter(
    (tool) =>
      (includeProtect || tool !== "protect") &&
      (includeExcel || tool !== "excel") &&
      (includePdfExcel || tool !== "pdfExcel") &&
      (includePdfWord || tool !== "pdfword"),
  );
export const shortcutTools: PublicTool[] = ["combine", "split", "compress"];
export const toolPaths = Object.fromEntries(
  catalogTools.map((id) => [id, toolCatalog[id].path]),
) as Record<DiscoveryTool, string>;

export function toolFromPath(pathname: string): DiscoveryTool | null;
export function toolFromPath<T extends DiscoveryTool>(
  pathname: string,
  tools: readonly T[],
): T | null;
export function toolFromPath(
  pathname: string,
  tools: readonly DiscoveryTool[] = catalogTools,
): DiscoveryTool | null {
  const normalized = pathname.endsWith("/") ? pathname : pathname + "/";
  return tools.find((id) => toolPaths[id] === normalized) ?? null;
}
export const absoluteUrl = (path = "/") => `https://smartpdf.com.au${path}`;
