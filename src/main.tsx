import { createRoot } from "react-dom/client";
import { App } from "./App";
import { WordBoundary } from "./word/WordBoundary";
import { lazy, Suspense } from "react";
const PdfExcelPage = lazy(() =>
  import("./pdf-to-excel/PdfExcelPage").then((module) => ({
    default: module.PdfExcelPage,
  })),
);
const PptPage = lazy(() =>
  import("./ppt/PptPage").then((module) => ({ default: module.PptPage })),
);
const PdfWordPage = lazy(() =>
  import("./pdfword/PdfWordPage").then((module) => ({
    default: module.PdfWordPage,
  })),
);
import { WordEntry } from "./word/WordEntry";
import { ExcelEntry } from "./excel/ExcelEntry";
import "./style.css";
import "./product.css";
import "./interaction.css";

if (["smartpdf.com.au", "www.smartpdf.com.au"].includes(location.hostname)) {
  const beacon = document.createElement("script");
  beacon.defer = true;
  beacon.src = "https://static.cloudflareinsights.com/beacon.min.js";
  beacon.dataset.cfBeacon = JSON.stringify({
    token: "38a576658b4646609d93f5681182fd88",
  });
  document.head.append(beacon);
}

createRoot(document.getElementById("root")!).render(
  (!import.meta.env.PROD || import.meta.env.VITE_ENABLE_PDF_WORD !== "false") &&
    /^\/pdf-to-word\/?$/.test(location.pathname) ? (
    <WordBoundary title="PDF to Word">
      <Suspense fallback={<main>Opening PDF to Word...</main>}>
        <PdfWordPage />
      </Suspense>
    </WordBoundary>
  ) : (!import.meta.env.PROD ||
      import.meta.env.VITE_ENABLE_PDF_EXCEL === "true") &&
    /^\/pdf-to-excel\/?$/.test(location.pathname) ? (
    <WordBoundary title="PDF to Excel">
      <Suspense fallback={<main>Opening PDF to Excel…</main>}>
        <PdfExcelPage />
      </Suspense>
    </WordBoundary>
  ) : /^\/powerpoint-to-pdf\/?$/.test(location.pathname) ? (
    <WordBoundary title="PowerPoint to PDF">
      <Suspense fallback={<main>Opening PowerPoint to PDF...</main>}>
        <PptPage />
      </Suspense>
    </WordBoundary>
  ) : (!import.meta.env.PROD || import.meta.env.VITE_ENABLE_EXCEL === "true") &&
    /^\/excel-to-pdf\/?$/.test(location.pathname) ? (
    <WordBoundary title="Excel to PDF">
      <ExcelEntry />
    </WordBoundary>
  ) : /^\/word-to-pdf\/?$/.test(location.pathname) ? (
    <WordBoundary>
      <WordEntry />
    </WordBoundary>
  ) : (
    <App />
  ),
);
