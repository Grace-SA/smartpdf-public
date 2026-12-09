import { test, expect } from "@playwright/test";
import { openTools } from "./navigation";
import {
  catalogTools,
  publicTools,
  toolPaths,
  toolCatalog,
  toolGroups,
} from "../src/routes";

test("open tools support forward and reverse Tab without trapping focus", async ({
  page,
}) => {
  await page.goto("/split-pdf/");
  const toggle = page.locator(".tools-toggle");
  const close = page.getByRole("button", { name: "Close tools", exact: true });
  const links = page.locator(".tool-nav a");
  await toggle.focus();
  await page.keyboard.press("Enter");
  await page.keyboard.press("Tab");
  await expect(close).toBeFocused();
  await page.keyboard.press("Tab");
  await expect(links.first()).toBeFocused();
  await page.keyboard.press("Tab");
  await expect(links.nth(1)).toBeFocused();
  await page.keyboard.press("Shift+Tab");
  await expect(links.first()).toBeFocused();
  await page.keyboard.press("Shift+Tab");
  await expect(close).toBeFocused();
  await page.keyboard.press("Shift+Tab");
  await expect(toggle).toBeFocused();
  await links.last().focus();
  await page.keyboard.press("Tab");
  await expect(page.locator(".tool-nav")).toBeHidden();
  await expect(toggle).toHaveAttribute("aria-expanded", "false");
});

for (const width of [320, 390, 844, 1099, 1100, 1440, 1920]) {
  test(`${width}: grouped menu is bounded, stationary and fully reachable`, async ({
    page,
  }, info) => {
    await page.setViewportSize({ width, height: width === 844 ? 390 : 844 });
    await page.goto("/pdf-to-jpg/");
    const header = page.locator("header");
    await expect(page.locator(".tools-toggle")).toBeVisible();
    await expect(page.locator(".tool-nav")).toBeHidden();
    const heading = page.getByRole("heading", {
      name: "PDF to JPG / PNG",
      exact: true,
      level: 1,
    });
    const before = await heading.boundingBox();
    const headerBefore = await header.boundingBox();
    await openTools(page);
    await expect(page.locator(".tool-nav a:visible")).toHaveCount(
      catalogTools.length,
    );
    await expect(page.locator(".tool-menu-group")).toHaveCount(
      toolGroups.length,
    );
    await expect(page.locator(".tool-menu-group h2")).toHaveText([
      ...toolGroups,
    ]);
    await expect(page.locator(".tool-nav a.active")).toHaveAttribute(
      "href",
      toolPaths.raster,
    );
    expect((await heading.boundingBox())!.y).toBe(before!.y);
    expect((await header.boundingBox())!.height).toBe(headerBefore!.height);
    await expect(page.locator(".tool-shortcuts")).toBeVisible({
      visible: width >= 1100,
    });
    expect(
      await page.evaluate(
        () => document.documentElement.scrollWidth <= innerWidth,
      ),
    ).toBe(true);
    const menu = (await page.locator(".tool-nav").boundingBox())!;
    expect(menu.x).toBeGreaterThanOrEqual(0);
    expect(menu.x + menu.width).toBeLessThanOrEqual(width);
    expect(menu.y + menu.height).toBeLessThanOrEqual(width === 844 ? 390 : 844);
    await page.screenshot({ path: info.outputPath(`grouped-${width}.png`) });
    await page.locator('.tool-nav a[href="/watermark-pdf/"]').click();
    await expect(page).toHaveURL(/\/watermark-pdf\/$/);
    await expect(page.locator(".tools-toggle")).toHaveAttribute(
      "aria-expanded",
      "false",
    );
    await expect(page.locator(".tool-nav")).toBeHidden();
    const chooser = page.waitForEvent("filechooser");
    await page.locator("#pdf-file").click();
    await (await chooser).setFiles([]);
    await openTools(page);
    const last = publicTools.at(-1)!;
    await page.locator(`.tool-nav a[href="${toolPaths[last]}"]`).click();
    await expect(page).toHaveURL(new RegExp(`${toolPaths[last]}$`));
    const lastPicker = page.waitForEvent("filechooser");
    await page
      .locator(
        last === "photos"
          ? "#photo-files"
          : last === "combine"
            ? "#combine-files"
            : "#pdf-file",
      )
      .click();
    await (await lastPicker).setFiles([]);
  });
}

test("every upload page shows every other tool; all discovery surfaces share the catalogue", async ({
  page,
}) => {
  await page.goto("/");
  const expected = catalogTools.map((id) => toolPaths[id]).sort();
  await expect(page.locator(".tool-cards a")).toHaveCount(catalogTools.length);
  expect(
    (
      await page
        .locator(".tool-cards a")
        .evaluateAll((els) => els.map((e) => e.getAttribute("href")))
    ).sort(),
  ).toEqual(expected);
  expect(
    (
      await page
        .locator(".footer-tool-links a")
        .evaluateAll((els) => els.map((e) => e.getAttribute("href")))
    ).sort(),
  ).toEqual(expected);
  await openTools(page);
  expect(
    (
      await page
        .locator(".tool-nav a")
        .evaluateAll((els) => els.map((e) => e.getAttribute("href")))
    ).sort(),
  ).toEqual(expected);
  for (const id of publicTools) {
    await page.goto(toolPaths[id]);
    await expect(page.locator(".more-tools-grid > a")).toHaveCount(
      catalogTools.length - 1,
    );
    const actual = await page
      .locator(".more-tools-grid > a")
      .evaluateAll((els) => els.map((e) => e.getAttribute("href")));
    expect(actual.sort()).toEqual(
      expected.filter((path) => path !== toolPaths[id]),
    );
    await expect(
      page.locator(`.more-tools a[href="${toolPaths[id]}"]`),
    ).toHaveCount(0);
    for (const other of catalogTools.filter((other) => other !== id))
      await expect(
        page.locator(`.more-tools a[href="${toolPaths[other]}"] h3`),
      ).toHaveText(toolCatalog[other].title);
  }
});

test("desktop shortcuts work and the grouped menu supports outside dismissal and keyboard", async ({
  page,
}) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto("/");
  await expect(page.locator(".tool-shortcuts a")).toHaveCount(3);
  for (const path of ["merge-pdf", "split-pdf", "compress-pdf"]) {
    await page.locator(`.tool-shortcuts a[href="/${path}/"]`).click();
    await expect(page).toHaveURL(new RegExp(`/${path}/$`));
    await expect(
      page.locator(`.tool-shortcuts a[href="/${path}/"]`),
    ).toHaveAttribute("aria-current", "page");
  }
  await openTools(page);
  await page.keyboard.press("Escape");
  await expect(page.locator(".tools-toggle")).toBeFocused();
  await expect(page.locator(".tool-nav")).toBeHidden();
  await page.keyboard.press("Enter");
  await expect(page.locator(".tools-toggle")).toHaveAttribute(
    "aria-expanded",
    "true",
  );
  await expect(page.locator(".tool-nav")).toBeVisible();
  await page.keyboard.press("Tab");
  await expect(
    page.getByRole("button", { name: "Close tools", exact: true }),
  ).toBeFocused();
  // Dismiss using a visible outside target, then check the actual native picker.
  await page.locator("header .version").click();
  const chooser = page.waitForEvent("filechooser");
  await page.locator("#pdf-file").click();
  await (await chooser).setFiles([]);
  await expect(page.locator(".tool-nav")).toBeHidden();
});

for (const width of [390, 1440]) {
  test(`PowerPoint is reachable from both discovery links at ${width}px`, async ({
    page,
  }) => {
    await page.setViewportSize({ width, height: 900 });
    // This path is served by the separate converter origin in production.
    await page.route("**/pdf-to-powerpoint/", (route) =>
      route.fulfill({
        contentType: "text/html",
        body: "<h1>PDF to PowerPoint</h1>",
      }),
    );
    for (const surface of [".tool-cards", ".tool-nav"]) {
      await page.goto("/");
      if (surface === ".tool-nav") await openTools(page);
      const links = page.locator(surface + " a");
      const paths = await links.evaluateAll((nodes) =>
        nodes.map((node) => node.getAttribute("href")),
      );
      const word = paths.indexOf("/pdf-to-word/");
      expect(word).toBeGreaterThanOrEqual(0);
      expect(paths.slice(word, word + 3)).toEqual([
        "/pdf-to-word/",
        "/pdf-to-excel/",
        "/pdf-to-powerpoint/",
      ]);
      await page.locator(surface + ' a[href="/pdf-to-powerpoint/"]').click();
      await expect(page).toHaveURL(/\/pdf-to-powerpoint\/$/);
      await expect(
        page.getByRole("heading", { name: "PDF to PowerPoint" }),
      ).toBeVisible();
    }
  });
}
