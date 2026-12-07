import assert from "node:assert/strict";
import test from "node:test";
import { bindInspector } from "../../web/avatar-preview/inspector.mjs";

function control(properties = {}) {
  const attributes = new Map();
  const node = Object.assign(new EventTarget(), properties, {
    setAttribute: (key, value) => attributes.set(key, value),
    getAttribute: (key) => attributes.get(key),
    focus() { this.focused = true; },
    click() { this.dispatchEvent(new Event("click")); },
  });
  return node;
}

test("检查窗收起后保留分类选择，Escape 将焦点还给开关", () => {
  const trigger = control();
  const close = control();
  const vision = control({ dataset: { inspectorTab: "vision" } });
  const voice = control({ dataset: { inspectorTab: "voice" } });
  const visionPage = { hidden: false, dataset: { inspectorPanel: "vision" } };
  const voicePage = { hidden: true, dataset: { inspectorPanel: "voice" } };
  const panel = control({
    hidden: true,
    querySelector: () => close,
    querySelectorAll: (selector) => selector === "[data-inspector-tab]" ? [vision, voice] : [visionPage, voicePage],
  });
  vision.setAttribute("aria-pressed", "true");
  const visibility = [];
  const inspector = bindInspector({ trigger, panel, onVisibilityChange: (open) => visibility.push(open) });
  assert.equal(inspector.isOpen(), false);
  trigger.click();
  assert.equal(inspector.isOpen(), true);
  assert.equal(trigger.getAttribute("aria-expanded"), "true");
  assert.equal(vision.focused, true);

  voice.click();
  assert.equal(visionPage.hidden, true);
  assert.equal(voicePage.hidden, false);
  const escape = Object.assign(new Event("keydown", { cancelable: true }), { key: "Escape" });
  panel.dispatchEvent(escape);
  assert.equal(escape.defaultPrevented, true);
  assert.equal(inspector.isOpen(), false);
  assert.equal(trigger.focused, true);

  trigger.click();
  assert.equal(voicePage.hidden, false);
  assert.equal(voice.focused, true);
  close.click();
  assert.equal(trigger.getAttribute("aria-expanded"), "false");
  assert.deepEqual(visibility, [true, false, true, false]);
});
