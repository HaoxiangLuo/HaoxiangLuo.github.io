(() => {
  "use strict";
  const root = document.querySelector("#notebook");
  if (!root) return;
  const all = (selector, node = root) => Array.from(node.querySelectorAll(selector));
  const zh = document.documentElement.lang.startsWith("zh");
  const search = root.querySelector("input");
  const modes = all("[data-kind]");
  const toggle = root.querySelector(".fn-toggle");
  const empty = root.querySelector(".fn-empty");
  const toc = root.querySelector(".fn-toc");
  const normalize = text => text.toLowerCase().replace(/\s+/g, " ").trim();
  const entry = el => ({
    el,
    text: normalize([el.textContent, ...all("a", el).map(a => a.href),
      ...all("img", el).map(img => img.alt)].join(" "))
  });
  const chapters = all(".fn-chapter").map(el => ({
    el,
    topic: normalize(el.dataset.topic),
    link: toc.querySelector('a[href="#' + el.id + '"]'),
    notes: all(".fn-note", el).map(entry),
    group: el.querySelector(".fn-resources"),
    refs: all(".fn-resources li", el).map(entry)
  }));
  let mode = "all";
  const compact = window.matchMedia("(max-width: 1023px)");
  const fit = () => { toc.open = !compact.matches; };
  fit();
  compact.addEventListener("change", fit);

  // Highlight text nodes only. Source links, diagrams and markup stay intact.
  function highlight(words) {
    for (const mark of all("mark")) {
      const parent = mark.parentNode;
      mark.replaceWith(document.createTextNode(mark.textContent));
      parent.normalize();
    }
    if (!words.length) return;
    const parts = words.map(s => s.replace(/[.*+?^$()|[\]{}\\]/g, "\\$&"));
    const pattern = new RegExp(parts.sort((a,b) => b.length - a.length).join("|"), "gi");
    for (const item of all(".fn-note:not([hidden]), .fn-resources li:not([hidden])")) {
      const walker = document.createTreeWalker(item, NodeFilter.SHOW_TEXT);
      const nodes = [];
      while (walker.nextNode()) nodes.push(walker.currentNode);
      for (const node of nodes) {
        const matches = Array.from(node.data.matchAll(pattern));
        if (!matches.length) continue;
        const result = document.createDocumentFragment();
        let end = 0;
        for (const match of matches) {
          const mark = document.createElement("mark");
          mark.textContent = match[0];
          result.append(node.data.slice(end, match.index), mark);
          end = match.index + match[0].length;
        }
        result.append(node.data.slice(end));
        node.replaceWith(result);
      }
    }
  }

  const visible = () => all(".fn-chapter details:not([hidden])");
  function updateToggle() {
    const items = visible();
    toggle.hidden = !items.length;
    toggle.textContent = items.every(d => d.open)
      ? (zh ? "全部收起" : "Collapse all") : (zh ? "全部展开" : "Expand all");
  }

  function filter() {
    const terms = normalize(search.value).split(" ").filter(Boolean);
    let notes = 0, refs = 0;
    for (const c of chapters) {
      const matches = item => terms.every(term => c.topic.includes(term) || item.text.includes(term));
      let n = 0, r = 0;
      for (const item of c.notes) {
        item.el.hidden = mode === "resource" || !matches(item);
        item.el.open = !item.el.hidden && terms.length > 0;
        if (!item.el.hidden) n++;
      }
      for (const item of c.refs) {
        item.el.hidden = mode === "note" || !matches(item);
        if (!item.el.hidden) r++;
      }
      c.group.hidden = !r;
      c.group.open = !!r && (mode === "resource" || terms.length > 0);
      c.group.querySelector(".fn-total").textContent = r;
      c.el.hidden = c.link.hidden = !(n + r);
      notes += n;
      refs += r;
    }
    for (const b of modes) b.setAttribute("aria-pressed", String(b.dataset.kind === mode));
    root.querySelector('[role="status"]').textContent = zh
      ? notes + " 篇笔记 · " + refs + " 条资源"
      : notes + " notes · " + refs + " resources";
    empty.hidden = !!(notes + refs);
    toc.hidden = !empty.hidden;
    updateToggle();
    highlight(terms);
  }

  function refresh() {
    filter();
    if (root.getBoundingClientRect().top < 0) root.scrollIntoView();
    if (location.hash) history.replaceState(null, "", location.href.split("#")[0]);
    syncLocation();
  }

  function syncLocation() {
    const target = document.getElementById(location.hash.slice(1));
    const chapter = root.contains(target) && target.closest(".fn-chapter");
    for (const c of chapters) {
      if (c.el === chapter) c.link.setAttribute("aria-current", "location");
      else c.link.removeAttribute("aria-current");
    }
    const language = document.querySelector("a.language-toggle__option");
    if (language) language.hash = chapter ? target.id : "";
    if (!chapter) return;
    if (target.closest("[hidden]")) {
      search.value = "";
      mode = "all";
      filter();
    }
    const details = target.closest("details");
    if (details) details.open = true;
    requestAnimationFrame(() => target.scrollIntoView());
  }

  toggle.addEventListener("click", () => {
    const items = visible();
    const expand = items.some(item => !item.open);
    for (const item of items) item.open = expand;
    updateToggle();
    if (root.getBoundingClientRect().top < 0) root.scrollIntoView();
  });
  root.addEventListener("toggle", updateToggle, true);
  for (const b of modes) b.addEventListener("click", () => { mode = b.dataset.kind; refresh(); });
  search.addEventListener("input", refresh);
  search.addEventListener("keydown", e => {
    if (e.key === "Enter" && !e.isComposing) {
      search.blur();
      root.querySelector(".fieldnotes__stream").scrollIntoView();
    }
  });
  empty.querySelector("button").addEventListener("click", () => {
    search.value = "";
    mode = "all";
    refresh();
    search.focus();
  });
  toc.addEventListener("click", event => {
    if (compact.matches && event.target.closest("a")) toc.open = false;
  });
  let saved = [];
  window.addEventListener("beforeprint", () => {
    saved = visible().filter(item => !item.open);
    for (const item of saved) item.open = true;
  });
  window.addEventListener("afterprint", () => { for (const item of saved) item.open = false; });
  window.addEventListener("hashchange", syncLocation);
  root.querySelector(".fn-controls").hidden = false;
  filter();
  syncLocation();
})();
