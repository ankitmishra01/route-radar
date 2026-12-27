// Accessible airport picker (ARIA 1.2 combobox with a listbox popup): type a code, city,
// airport or country; arrow keys move, Enter or a click picks, Escape closes.
import { esc } from "./util.js";
import { label, search } from "./search.js";

let uid = 0;

export function bindCombo(input, getIndex, { onPick } = {}) {
  const id = `combo-${++uid}`;
  const wrap = document.createElement("div");
  wrap.className = "combo";
  input.parentNode.insertBefore(wrap, input);
  wrap.appendChild(input);
  const list = document.createElement("ul");
  list.id = id;
  list.className = "combo-list";
  list.setAttribute("role", "listbox");
  list.setAttribute("aria-label", `${input.labels?.[0]?.textContent || "Airport"} suggestions`);
  list.hidden = true;
  wrap.appendChild(list);
  Object.entries({ role: "combobox", "aria-autocomplete": "list", "aria-expanded": "false", "aria-controls": id,
    autocomplete: "off", spellcheck: "false", autocapitalize: "off" }).forEach(([k, v]) => input.setAttribute(k, v));

  let items = [], active = -1;
  const close = () => {
    list.hidden = true; input.setAttribute("aria-expanded", "false");
    input.removeAttribute("aria-activedescendant"); active = -1;
  };
  const setActive = (i) => {
    active = i;
    [...list.children].forEach((li, k) => li.setAttribute("aria-selected", k === i ? "true" : "false"));
    if (i >= 0) { input.setAttribute("aria-activedescendant", `${id}-${i}`); list.children[i].scrollIntoView({ block: "nearest" }); }
    else input.removeAttribute("aria-activedescendant");
  };
  const pick = (i) => {
    const e = items[i];
    if (!e) return;
    input.value = label(e).value;
    input.dataset.code = e.code;
    close();
    onPick?.(e.a);
  };
  const render = () => {
    const idx = getIndex();
    items = idx ? search(idx, input.value, 8) : [];
    if (!items.length) {
      list.innerHTML = input.value.trim().length >= 2 && idx
        ? `<li class="combo-empty" role="option" aria-disabled="true">No airport matches “${esc(input.value.trim())}”. Try a three-letter code or a city.</li>` : "";
      list.hidden = !list.innerHTML;
      input.setAttribute("aria-expanded", String(!list.hidden));
      return;
    }
    list.innerHTML = items.map((e, i) => {
      const l = label(e);
      return `<li id="${id}-${i}" role="option" aria-selected="false" data-i="${i}"><b>${esc(e.code)}</b><span class="combo-place">${esc(l.place)}</span><span class="combo-name">${esc(l.name)}</span></li>`;
    }).join("");
    list.hidden = false;
    input.setAttribute("aria-expanded", "true");
    setActive(-1);
  };
  input.addEventListener("input", () => { delete input.dataset.code; render(); });
  input.addEventListener("focus", () => { if (input.value && !input.dataset.code) render(); });
  input.addEventListener("keydown", (ev) => {
    if (ev.key === "ArrowDown") { if (list.hidden) render(); setActive(Math.min(active + 1, items.length - 1)); ev.preventDefault(); }
    else if (ev.key === "ArrowUp") { setActive(Math.max(active - 1, 0)); ev.preventDefault(); }
    // Enter on a highlighted row picks it; Enter with none highlighted takes the top match and
    // lets the form submit
    else if (ev.key === "Enter" && !list.hidden && active >= 0) { pick(active); ev.preventDefault(); }
    else if (ev.key === "Enter" && !list.hidden && items.length && !input.dataset.code) { pick(0); }
    else if (ev.key === "Enter") { close(); }
    else if (ev.key === "Escape") { if (!list.hidden) { close(); ev.preventDefault(); } }
    else if (ev.key === "Tab" && !list.hidden && items.length && !input.dataset.code) { pick(active >= 0 ? active : 0); }
  });
  // mousedown, not click: picking must happen before the input loses focus
  list.addEventListener("mousedown", (ev) => {
    const li = ev.target.closest("li[data-i]");
    if (li) { ev.preventDefault(); pick(+li.dataset.i); }
  });
  input.addEventListener("blur", () => setTimeout(close, 120));
  return { close };
}
