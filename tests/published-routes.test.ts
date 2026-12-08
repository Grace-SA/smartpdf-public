import { expect, it } from "vitest";
import { enabledTools, publicTools, toolFromPath } from "../src/routes";

it("publishes Word and Unlock while Protect remains in review", () => {
  const published = enabledTools();
  expect(published).toContain("word");
  expect(published).toContain("unlock");
  expect(published).not.toContain("protect");
  expect(toolFromPath("/protect-pdf/", published)).toBeNull();
  expect(published).not.toContain("excel");
  expect(toolFromPath("/excel-to-pdf/", published)).toBeNull();
  expect(published).not.toContain("pdfExcel");
  expect(toolFromPath("/pdf-to-excel/", published)).toBeNull();
  expect(enabledTools(true, true, true)).toEqual(publicTools);
});

it("reverse tools can be published independently of forward conversion", () => {
  const tools = enabledTools(false, true, true, false);
  expect(tools).toContain("pdfExcel");
  expect(tools).not.toContain("pdfword");
  expect(tools).toEqual(expect.arrayContaining(["word", "excel", "ppt"]));
});
