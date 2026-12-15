// Date filters apply to all three topics, including dynamically loaded months.
(() => {
  const grid = document.querySelector(".daily-news-columns");
  if (!grid) return;
  const columns = Array.from(grid.querySelectorAll(".daily-news-column"));
  const compact = matchMedia("(max-width: 1023px)");
  const bar = document.createElement("div");
  bar.className = "news-switch";
  bar.setAttribute("role", "group");
  bar.setAttribute("aria-label", document.querySelector(".page__title").textContent.trim());
  const language = document.querySelector("a.language-toggle__option");
  const buttons = columns.map(column => {
    const button = document.createElement("button");
    button.type = "button";
    button.textContent = column.dataset.tab;
    button.setAttribute("aria-controls", column.id);
    button.addEventListener("click", () => {
      history.replaceState(null, "", "#" + column.id);
      render();
    });
    bar.append(button);
    return button;
  });
  function render() {
    const selected = columns.find(c => "#" + c.id === location.hash) || columns[0];
    columns.forEach((column, i) => {
      column.hidden = compact.matches && column !== selected;
      buttons[i].setAttribute("aria-pressed", String(column === selected));
    });
    if (language) language.hash = location.hash ? selected.id : "";
  }
  grid.before(bar);
  compact.addEventListener("change", render);
  window.addEventListener("hashchange", render);
  render();
})();
