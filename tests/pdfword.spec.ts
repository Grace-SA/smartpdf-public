import { expect, test } from "@playwright/test";

const input = Buffer.from("%PDF-1.7\nSynthetic local signature check");
const id = "11111111-1111-4111-8111-111111111111";
const selection = {
  name: "synthetic-text.pdf",
  mimeType: "application/pdf",
  buffer: input,
};

for (const width of [320, 390, 1280]) {
  test(`PDF to Word ${width}: review scope remains visible through a successful task`, async ({
    page,
  }) => {
    await page.setViewportSize({ width, height: 900 });
    await page.route("**/api/pdfword/**", async (route) => {
      const request = route.request();
      const path = new URL(request.url()).pathname;
      if (path.endsWith("/result"))
        return route.fulfill({
          contentType:
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
          body: Buffer.from("PKsynthetic-validated-by-service"),
        });
      if (path.endsWith("/session"))
        return route.fulfill({
          json: {
            available: true,
            region: "Local synthetic test service",
            retentionMinutes: 60,
            mode: "local",
            capabilities: {
              reconstruction: true,
              reviewCandidate: true,
              ocr: true,
            },
          },
        });
      return route.fulfill({
        status:
          request.method() === "POST"
            ? 201
            : request.method() === "PUT"
              ? 202
              : 200,
        json: {
          id,
          state:
            request.method() === "POST"
              ? "created"
              : request.method() === "DELETE"
                ? "cancelled"
                : "succeeded",
          pages: 1,
          warnings: [
            "Page 1: text was recognized with OCR; check names and numbers.",
            "Page 2: text was recognized with OCR; check names and numbers.",
            "Page 2: independently verified native text restored in 3 OCR regions.",
            "Page 2: table may be incomplete.",
          ],
        },
      });
    });
    await page.goto("/pdf-to-word/");
    const scope = page.getByRole("complementary", {
      name: "Review candidate scope",
    });
    await expect(scope).toContainText(
      "outside this candidate's supported scope",
    );
    await expect(
      page.getByText("Local synthetic test service", { exact: true }),
    ).not.toBeVisible();
    await page.getByText("Privacy and processing", { exact: true }).click();
    await expect(
      page.getByText("Local synthetic test service", { exact: true }),
    ).toBeVisible();
    await expect(
      page.getByText(
        "Temporary files expire within 60 minutes; you can delete them sooner.",
        { exact: true },
      ),
    ).toBeVisible();
    await page.getByText("Privacy and processing", { exact: true }).click();
    await page.locator('input[type="file"]').setInputFiles(selection);
    await page
      .getByRole("button", { name: "Upload and convert", exact: true })
      .click();
    await expect(
      page.getByRole("heading", {
        name: "Conversion complete",
        exact: true,
      }),
    ).toBeFocused();
    await expect(scope).toBeVisible();
    await expect(
      page.getByText("Scanned text recognized. Check names and numbers.", {
        exact: true,
      }),
    ).toHaveCount(1);
    await expect(
      page.getByText("Page 2: table may be incomplete.", { exact: true }),
    ).not.toBeVisible();
    await page.getByText("Review details (1)", { exact: true }).click();
    await expect(
      page.getByText("Page 2: table may be incomplete.", { exact: true }),
    ).toBeVisible();
    await expect(
      page.getByText(/independently verified native text restored/),
    ).toHaveCount(0);
    await expect(
      page.getByRole("link", { name: "Download Word", exact: true }),
    ).toBeVisible();
    expect(
      await page.evaluate(
        () => document.documentElement.scrollWidth <= innerWidth,
      ),
    ).toBe(true);
    await page
      .getByRole("button", {
        name: "Convert another file",
        exact: true,
      })
      .click();
    await expect(
      page.getByRole("heading", { name: "Drop your PDF here" }),
    ).toBeVisible();
    await expect(scope).toBeVisible();
  });
}

for (const width of [320, 390, 1280]) {
  test(`PDF to Word ${width}: explicit upload, correct result download and a clean next task`, async ({
    page,
  }) => {
    await page.setViewportSize({ width, height: 900 });
    const bytes = Buffer.from("PKsynthetic-validated-by-service");
    let creates = 0,
      uploads = 0,
      deleted = false;
    await page.route("**/api/pdfword/**", async (route) => {
      const request = route.request(),
        path = new URL(request.url()).pathname;
      const job = {
        id,
        state: deleted ? "cancelled" : "succeeded",
        pages: 1,
        warnings: [],
        cleanupPending: false,
      };
      if (path.endsWith("/session"))
        return route.fulfill({
          json: {
            available: true,
            region: "Local synthetic test service",
            retentionMinutes: 60,
            mode: "local",
          },
        });
      if (request.method() === "POST") {
        creates++;
        return route.fulfill({
          status: 201,
          json: { ...job, state: "created" },
        });
      }
      if (request.method() === "PUT") {
        uploads++;
        expect(request.headers()["content-type"]).toBe(selection.mimeType);
        // WebKit does not expose File-backed XHR bytes in intercepted requests.
        const posted = request.postDataBuffer();
        if (posted) expect(posted.equals(input)).toBe(true);
        return route.fulfill({
          status: 202,
          json: { ...job, state: "queued" },
        });
      }
      if (request.method() === "DELETE") {
        deleted = true;
        return route.fulfill({ json: { ...job, state: "cancelled" } });
      }
      if (path.endsWith("/result"))
        return route.fulfill({
          contentType:
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
          body: bytes,
        });
      return route.fulfill({ json: job });
    });
    await page.goto("/pdf-to-word/");
    await expect(
      page.getByRole("heading", { name: "PDF to Word", exact: true }),
    ).toBeVisible();
    await expect(
      page.getByRole("button", { name: "Upload and convert", exact: true }),
    ).toHaveCount(0);
    await page.locator('input[type="file"]').setInputFiles(selection);
    const convert = page.getByRole("button", {
      name: "Upload and convert",
      exact: true,
    });
    await expect(convert).toBeEnabled();
    const selectionBox = await page
      .locator(".word-selected .word-selection-copy")
      .boundingBox();
    expect(selectionBox!.width).toBeGreaterThan(140);
    expect(selectionBox!.height).toBeLessThan(130);
    expect(creates).toBe(0);
    expect(uploads).toBe(0);
    await page.screenshot({
      path: `.research/pdfword/ui-selected-${width}-${test.info().project.name}.png`,
    });
    await convert.click();
    await expect(
      page.getByRole("heading", { name: "Conversion complete" }),
    ).toBeFocused();
    expect(creates).toBe(1);
    expect(uploads).toBe(1);
    const downloadPromise = page.waitForEvent("download");
    await page
      .getByRole("link", { name: "Download Word", exact: true })
      .click();
    const download = await downloadPromise;
    expect(download.suggestedFilename()).toBe("synthetic-text.docx");
    await page
      .getByRole("button", {
        name: "Convert another file",
        exact: true,
      })
      .click();
    await expect(
      page.getByRole("heading", {
        name: "Drop your PDF here",
      }),
    ).toBeVisible();
    expect(deleted).toBe(true);
    await expect(
      page.getByRole("link", { name: "Download Word", exact: true }),
    ).toHaveCount(0);
    expect(
      await page.evaluate(
        () => document.documentElement.scrollWidth <= innerWidth,
      ),
    ).toBe(true);
  });
}

test("PDF to Word: invalid input recovery and cancellation suppress late results", async ({
  page,
}) => {
  let uploads = 0,
    cancelled = false;
  await page.route("**/api/pdfword/**", async (route) => {
    const req = route.request();
    if (req.url().endsWith("/session"))
      return route.fulfill({
        json: { available: true, region: "Synthetic", retentionMinutes: 60 },
      });
    if (req.method() === "POST")
      return route.fulfill({
        status: 201,
        json: { id, state: "created", warnings: [] },
      });
    if (req.method() === "PUT") {
      uploads++;
      return route.fulfill({
        status: 202,
        json: { id, state: "queued", warnings: [] },
      });
    }
    if (req.method() === "DELETE") cancelled = true;
    return route.fulfill({
      json: {
        id,
        state: cancelled ? "cancelled" : "converting",
        cleanupPending: false,
        warnings: [],
      },
    });
  });
  await page.goto("/pdf-to-word/");
  await page.locator('input[type="file"]').setInputFiles({
    name: "broken.pdf",
    mimeType: selection.mimeType,
    buffer: Buffer.from("not a presentation"),
  });
  await expect(page.getByRole("alert")).toContainText("valid");
  expect(uploads).toBe(0);
  await page.locator('input[type="file"]').setInputFiles(selection);
  await page
    .getByRole("button", { name: "Upload and convert", exact: true })
    .click();
  await expect(
    page.getByText("Creating editable Word text…", { exact: true }),
  ).toBeVisible();
  await page
    .getByRole("button", { name: "Cancel conversion", exact: true })
    .click();
  await expect(
    page.getByRole("heading", {
      name: "Drop your PDF here",
    }),
  ).toBeVisible();
  expect(cancelled).toBe(true);
  await expect(
    page.getByRole("link", { name: "Download Word", exact: true }),
  ).toHaveCount(0);
});

test("cancelling during job creation waits for its ID and deletes it without uploading", async ({
  page,
}) => {
  let release!: () => void;
  const gate = new Promise<void>((resolve) => {
    release = resolve;
  });
  let creating = false,
    deleted = false,
    uploads = 0;
  await page.route("**/api/pdfword/**", async (route) => {
    const req = route.request();
    if (req.url().endsWith("/session"))
      return route.fulfill({
        json: {
          available: true,
          region: "Synthetic local",
          retentionMinutes: 60,
        },
      });
    if (req.method() === "POST") {
      creating = true;
      await gate;
      return route.fulfill({
        status: 201,
        json: { id, state: "created", warnings: [] },
      });
    }
    if (req.method() === "PUT") uploads++;
    if (req.method() === "DELETE") deleted = true;
    return route.fulfill({
      json: {
        id,
        state: deleted ? "cancelled" : "created",
        cleanupPending: false,
        warnings: [],
      },
    });
  });
  await page.goto("/pdf-to-word/");
  await page.locator('input[type="file"]').setInputFiles(selection);
  await page
    .getByRole("button", { name: "Upload and convert", exact: true })
    .click();
  await expect.poll(() => creating).toBe(true);
  await page
    .getByRole("button", { name: "Cancel conversion", exact: true })
    .click();
  await expect(
    page.getByText("Deleting temporary files…", { exact: true }),
  ).toBeVisible();
  release();
  await expect(
    page.getByRole("heading", { name: "Drop your PDF here" }),
  ).toBeVisible();
  expect(deleted).toBe(true);
  expect(uploads).toBe(0);
});

test("Word discard leaves an expired job after opting out of default AI", async ({
  page,
}) => {
  await page.route("**/api/pdfword/**", async (route) => {
    const req = route.request();
    if (req.url().endsWith("/session"))
      return route.fulfill({
        json: {
          available: true,
          retentionMinutes: 60,
          capabilities: { cloudRecognition: true },
        },
      });
    if (req.method() === "POST") {
      expect(req.postData()).toBeFalsy();
      return route.fulfill({ status: 201, json: { id, state: "created" } });
    }
    if (req.method() === "DELETE")
      return route.fulfill({ status: 410, json: { error: "Expired" } });
    if (req.method() === "PUT")
      return route.fulfill({ status: 202, json: { id, state: "queued" } });
    if (req.url().endsWith("/result"))
      return route.fulfill({ body: Buffer.from("PKsynthetic-word-result") });
    return route.fulfill({ json: { id, state: "succeeded", warnings: [] } });
  });
  await page.goto("/pdf-to-word/");
  await page.locator("input[type=file]").setInputFiles(selection);
  const ai = page.getByRole("checkbox", { name: /OpenAI/ });
  await expect(ai).toBeChecked();
  await ai.uncheck();
  await page
    .getByRole("button", { name: "Upload and convert", exact: true })
    .click();
  await expect(
    page.getByRole("link", { name: "Download Word", exact: true }),
  ).toBeVisible();
  await page
    .getByRole("link", { name: /All tools/ })
    .first()
    .click();
  await page.getByRole("button", { name: "Discard task and leave" }).click();
  await expect(page).toHaveURL(/\/$/);
  expect(new URL(page.url()).pathname).toBe("/");
});
