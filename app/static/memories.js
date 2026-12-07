export function bindMemories(root, { reveal = true } = {}) {
  const list = root.querySelector("#memories");
  const draft = root.querySelector("#draft");
  const draftText = root.querySelector("#draft-text");
  const status = root.querySelector("#memory-status");
  let draftId;

  async function request(path, options) {
    const response = await fetch(path, options);
    if (!response.ok) {
      const result = await response.json();
      throw new Error(result.error?.message || "记忆操作失败，请重试。");
    }
    return response.status === 204 ? null : response.json();
  }

  async function update(path, method, body) {
    try {
      const payload = body ? {headers: {"Content-Type": "application/json"}, body: JSON.stringify(body)} : {};
      await request(path, {method, ...payload});
      await refresh();
      return true;
    } catch (error) {
      status.textContent = error.message;
      return false;
    }
  }

  function render(item) {
    const row = document.createElement("li");
    const input = document.createElement("input");
    const save = document.createElement("button");
    const remove = document.createElement("button");
    input.value = item.text;
    input.maxLength = 300;
    input.setAttribute("aria-label", "已保存的记忆");
    save.textContent = "修改";
    remove.textContent = "撤回";
    const path = "/api/memories/" + encodeURIComponent(item.memory_id);
    save.onclick = () => update(path, "PATCH", {text: input.value, revision: item.revision});
    remove.onclick = () => update(path, "DELETE");
    row.append(input, save, remove);
    return row;
  }

  async function refresh() {
    try {
      const result = await request("/api/memories");
      list.replaceChildren(...result.items.map(render));
      status.textContent = result.items.length ? "" : "暂无已保存的记忆";
    } catch (error) {
      status.textContent = error.message;
    }
  }

  function apply(event) {
    if (event.type === "memory.saved") {
      refresh();
    } else if (event.type === "memory.propose") {
      draftId = event.draft_id;
      draftText.value = event.text;
      draft.hidden = false;
    }
  }

  draft.addEventListener("submit", async (event) => {
    event.preventDefault();
    const id = draftId;
    if (await update("/api/memory-drafts/" + encodeURIComponent(id) + "/confirm", "POST",
                     {text: draftText.value}) && draftId === id) draft.hidden = true;
  });

  root.querySelector("#discard").addEventListener("click", async () => {
    const id = draftId;
    if (await update("/api/memory-drafts/" + encodeURIComponent(id), "DELETE")
        && draftId === id) draft.hidden = true;
  });

  if (reveal) root.hidden = false;
  return {refresh, apply};
}
