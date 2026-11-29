// Panels change presentation and focus only, never classroom state or audio.
const help = document.getElementById("help-panel");
const settings = document.getElementById("settings-panel");
const helpButton = document.getElementById("help-toggle");
const settingsButton = document.getElementById("settings-toggle");
let settingsOrigin = null;
let helpOrigin = null;
function outside(event, element) {
  const r = element.getBoundingClientRect();
  return (
    event.clientX < r.left ||
    event.clientX > r.right ||
    event.clientY < r.top ||
    event.clientY > r.bottom
  );
}
export function closeHelp(restoreFocus = false) {
  if (!help?.matches(":popover-open")) return;
  help.hidePopover();
  if (restoreFocus)
    (helpOrigin?.isConnected ? helpOrigin : helpButton)?.focus();
}
export function toggleHelp() {
  if (!help || settings?.open) return;
  if (help.matches(":popover-open")) closeHelp(true);
  else {
    helpOrigin = document.activeElement;
    help.showPopover();
    document.getElementById("help-close")?.focus();
  }
}
export function openSettings() {
  if (!settings || settings.open) return;
  closeHelp();
  settingsOrigin = document.activeElement;
  settings.showModal();
}
export function closeSettings(focusTarget = null) {
  if (!settings?.open) return;
  if (focusTarget instanceof HTMLElement) settingsOrigin = focusTarget;
  settings.close();
}
export function closePanels() {
  const wasOpen = Boolean(settings?.open || help?.matches(":popover-open"));
  closeHelp(true);
  closeSettings();
  return wasOpen;
}
help?.addEventListener("beforetoggle", ({ newState }) => {
  if (
    newState === "open" &&
    (document.activeElement === helpButton || !helpOrigin?.isConnected)
  )
    helpOrigin = helpButton;
});
help?.addEventListener("toggle", ({ newState }) => {
  helpButton?.setAttribute("aria-expanded", String(newState === "open"));
  if (newState === "open" && helpButton) {
    const top = Math.max(
      8,
      Math.min(
        helpButton.getBoundingClientRect().bottom + 8,
        innerHeight - 160,
      ),
    );
    help.style.top = top + "px";
    help.style.maxHeight = Math.max(120, innerHeight - top - 12) + "px";
  }
});
document
  .getElementById("help-close")
  ?.addEventListener("click", () => closeHelp(true));
settingsButton?.addEventListener("click", openSettings);
document
  .getElementById("settings-close")
  ?.addEventListener("click", closeSettings);
let backdropDown = false;
settings?.addEventListener("pointerdown", (event) => {
  backdropDown = event.target === settings && outside(event, settings);
});
settings?.addEventListener("click", (event) => {
  if (backdropDown && event.target === settings && outside(event, settings))
    closeSettings();
  backdropDown = false;
});
settings?.addEventListener("close", () => {
  const target = settingsOrigin?.isConnected ? settingsOrigin : settingsButton;
  target?.focus();
});
