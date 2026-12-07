export function bindInspector({ trigger, panel, onVisibilityChange }) {
  const close = panel.querySelector("#inspector-close");
  const tabs = [...panel.querySelectorAll("[data-inspector-tab]")];
  const pages = [...panel.querySelectorAll("[data-inspector-panel]")];

  function setOpen(open) {
    panel.hidden = !open;
    trigger.setAttribute("aria-expanded", String(open));
    trigger.textContent = open ? "收起开发参数" : "开发参数";
    onVisibilityChange(open);
    if (open) tabs.find((tab) => tab.getAttribute("aria-pressed") === "true")?.focus();
    else trigger.focus();
  }

  trigger.addEventListener("click", () => setOpen(panel.hidden));
  close.addEventListener("click", () => setOpen(false));
  function escape(event) {
    if (event.key === "Escape" && !panel.hidden && !event.defaultPrevented) {
      event.preventDefault();
      setOpen(false);
    }
  }
  panel.addEventListener("keydown", escape);
  trigger.addEventListener("keydown", escape);

  for (const button of tabs) {
    button.addEventListener("click", () => {
      const selected = button.dataset.inspectorTab;
      for (const tab of tabs) tab.setAttribute("aria-pressed", String(tab === button));
      for (const page of pages) page.hidden = page.dataset.inspectorPanel !== selected;
    });
  }

  return { isOpen: () => !panel.hidden };
}
