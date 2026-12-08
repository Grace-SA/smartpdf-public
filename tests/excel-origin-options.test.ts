import { readFileSync } from "node:fs";
import { expect, it } from "vitest";

it("forwards Excel conversion options on the uncached Excel API route", () => {
  const template = readFileSync("infra/site/template.yaml", "utf8");
  const lines = template.match(
    /^  ReverseOriginRequestPolicy:\n([\s\S]*?)(?=^  \w)/m,
  )?.[1];
  expect(lines).toContain("QueryStringBehavior: whitelist");
  const options = lines?.match(/QueryStrings: \[([^\]]+)\]/)?.[1]?.split(", ");
  expect(options?.sort()).toEqual([
    "cloud",
    "layout",
    "numbers",
    "ocr",
    "pages",
  ]);
  const route = template
    .split("PathPattern: api/pdf-to-excel/*")[1]
    ?.split("- !Ref AWS::NoValue")[0];
  expect(route).toContain(
    "OriginRequestPolicyId: !Ref ReverseOriginRequestPolicy",
  );
  expect(route).toContain("CachePolicyId: !Ref NoCachePolicy");
});
