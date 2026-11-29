// Only marked interface copy is translated. Answer, question and teacher literals are excluded.
let selected = "en";
let catalogues = {};
const originals = new WeakMap();
const attributes = new WeakMap();
export async function loadLanguages() {
  const response = await fetch("/api/languages");
  if (!response.ok)
    throw new Error("Language settings could not load. Reload to retry.");
  catalogues = await response.json();
}
export function ui(text) {
  return catalogues[selected]?.[text] || text;
}
export function setLanguage(value) {
  selected = ["en", "hi", "hi-Latn"].includes(value) ? value : "en";
  document.documentElement.dataset.writingLanguage = selected;
  // English remains the document fallback; translated blocks declare their own language.
}
export function interfaceLanguage() {
  return selected;
}
export function localize(root = document.body) {
  const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
  const nodes = [];
  while (walker.nextNode()) nodes.push(walker.currentNode);
  for (const text of nodes) {
    const parent = text.parentElement;
    if (
      !parent ||
      parent.closest(
        "script,style,.literal,#answers,#question-text,#assignment-title,#question-glossary,#menu-options,#review-questions,#announcement,#notice,#help,#feedback-list,#receipt,#question-list,textarea,option",
      )
    )
      continue;
    const current = text.textContent.trim().replace(/\s+/g, " ");
    if (!originals.has(text) && catalogues.hi?.[current])
      originals.set(text, current);
    const original = originals.get(text);
    if (!original) continue;
    // A dynamic controller may have replaced this text since it was translated.
    if (
      ![
        original,
        catalogues.hi?.[original],
        catalogues["hi-Latn"]?.[original],
      ].includes(current)
    )
      continue;
    text.textContent = ui(original);
    parent.lang = selected === "en" ? "en" : selected;
  }
  for (const element of root.querySelectorAll("[aria-label],[placeholder]")) {
    if (element.closest(".literal,#answers,#question-text,#question-list"))
      continue;
    const saved = attributes.get(element) || {};
    for (const name of ["aria-label", "placeholder"]) {
      const value = element.getAttribute(name);
      if (!value) continue;
      if (!saved[name] && catalogues.hi?.[value]) saved[name] = value;
      if (saved[name]) element.setAttribute(name, ui(saved[name]));
    }
    attributes.set(element, saved);
  }
}
