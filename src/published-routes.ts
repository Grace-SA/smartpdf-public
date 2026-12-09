import {
  catalogTools,
  enabledTools,
  toolFromPath as catalogPath,
} from "./routes";
export {
  toolCatalog,
  toolGroups,
  toolPaths,
  shortcutTools,
  absoluteUrl,
} from "./routes";
export type { DiscoveryTool, PublicTool } from "./routes";

// Development and CI can review Protect without publishing its entry points.
const reviewProtect =
  !import.meta.env.PROD || import.meta.env.VITE_ENABLE_PROTECT === "true";
export const publicTools = enabledTools(
  reviewProtect,
  !import.meta.env.PROD || import.meta.env.VITE_ENABLE_EXCEL === "true",
  !import.meta.env.PROD || import.meta.env.VITE_ENABLE_PDF_EXCEL === "true",
  !import.meta.env.PROD || import.meta.env.VITE_ENABLE_PDF_WORD !== "false",
);
export const toolFromPath = (pathname: string) =>
  catalogPath(pathname, publicTools);

export const discoveryTools = catalogTools.filter(
  (id) => id === "pdfPpt" || publicTools.includes(id),
);
