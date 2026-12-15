// Both lists stay in the DOM so date filters and history work across topics.
(() => {
  const grid = document.querySelector(".daily-news-columns");
  if (!grid) return;
  const columns = Array.from(grid.querySelectorAll(".daily-news-column"));
  const compact = matchMedia("(max-width: 1023px)");
  const bar = document.createElement("div");
  bar.className = "news-switch";
  bar.setAttribute("role", "group");
  bar.setAttribute("aria-label", document.querySelector(".page__title").textContent.trim());
  let selected = 0;
  const buttons = columns.map((column, i) => {
    column.id = "news-column-" + i;
    // A month can contain world headlines without any space reports.
    const empty = document.querySelector(".archive-date-filter__empty");
    if (empty && !column.querySelector(".daily-news-empty")) {
      const note = document.createElement("p");
      note.className = "daily-news-empty";
      note.textContent = empty.textContent;
      column.append(note);
    }
    const button = document.createElement("button");
    button.type = "button";
    button.textContent = column.querySelector("h2").textContent;
    button.setAttribute("aria-controls", column.id);
    button.addEventListener("click", () => { selected = i; render(); });
    bar.append(button);
    return button;
  });
  function render() {
    columns.forEach((column, i) => {
      column.hidden = compact.matches && selected !== i;
      buttons[i].setAttribute("aria-pressed", String(i === selected));
    });
  }
  grid.before(bar);
  compact.addEventListener("change", render);
  render();
})();
