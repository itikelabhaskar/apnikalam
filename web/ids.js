// getRandomValues also works on plain HTTP, where randomUUID is unavailable.
// Microphone capture still correctly requires a secure context.
export function newId() {
  if (globalThis.crypto?.randomUUID) return crypto.randomUUID();
  if (!globalThis.crypto?.getRandomValues)
    throw new Error(
      "इस ब्राउज़र में स्थानीय क्रिया ID नहीं बन सकी। नया ब्राउज़र खोलें।",
    );
  return Array.from(crypto.getRandomValues(new Uint8Array(16)), (b) =>
    b.toString(16).padStart(2, "0"),
  ).join("");
}
