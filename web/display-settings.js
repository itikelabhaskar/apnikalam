import { ui, localize } from "./language.js";
// Display preferences only; never read or rewrite classroom content.
const key = "apni-display-v1";
const sizes = ["standard", "large", "extra-large"];
let settings = { size: "standard", contrast: false };
try {
  const saved = JSON.parse(localStorage.getItem(key));
  if (sizes.includes(saved?.size)) settings.size = saved.size;
  settings.contrast = saved?.contrast === true;
} catch {}
const bar = document.createElement("div");
bar.className = "display-settings";
bar.setAttribute("role", "group");
bar.setAttribute("aria-label", "Display preferences");
const size = document.createElement("button");
const contrast = document.createElement("button");
size.type = contrast.type = "button";
function apply() {
  document.documentElement.dataset.textSize = settings.size;
  document.documentElement.dataset.contrast = settings.contrast
    ? "high"
    : "standard";
  size.textContent =
    "Text size: " +
    { standard: "Standard", large: "Large", "extra-large": "Extra large" }[
      settings.size
    ];
  contrast.textContent = "High contrast: " + (settings.contrast ? "On" : "Off");
  contrast.setAttribute("aria-pressed", String(settings.contrast));
  size.textContent = ui(size.textContent);
  contrast.textContent = ui(contrast.textContent);
  try {
    localStorage.setItem(key, JSON.stringify(settings));
  } catch {}
}
size.onclick = () => {
  settings.size = sizes[(sizes.indexOf(settings.size) + 1) % sizes.length];
  apply();
};
contrast.onclick = () => {
  settings.contrast = !settings.contrast;
  apply();
};
bar.append(size, contrast);
const host = document.getElementById("display-settings-host");
if (host) host.append(bar);
else
  (
    document.querySelector(".top") || document.querySelector(".paper nav")
  ).after(bar);
apply();
