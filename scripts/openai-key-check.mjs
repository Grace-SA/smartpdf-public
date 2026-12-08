// Detect common server-side OpenAI key shapes without returning matched bytes.
const pattern =
  /sk-(?:(?:proj|svcacct|admin)-[A-Za-z0-9_-]{20,}|[A-Za-z0-9]{32,})/;
export function hasOpenAIKey(bytes) {
  return pattern.test(bytes);
}
