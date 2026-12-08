import type { createWordService } from "../word/service.mjs";
export function createPdfWordService(
  options?: NonNullable<Parameters<typeof createWordService>[0]> & {
    cloudRecognition?: boolean;
  },
): ReturnType<typeof createWordService>;
