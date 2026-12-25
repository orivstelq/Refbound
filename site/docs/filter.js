"use strict";

const input = document.getElementById("guide-query");
const guides = [...document.querySelectorAll("#guide-list li")];
const count = document.getElementById("guide-count");
document.getElementById("guide-filter").hidden = false;

input.addEventListener("input", () => {
  const terms = input.value.trim().toLowerCase().split(/\s+/);
  let matches = 0;
  for (const guide of guides) {
    const text = guide.textContent.toLowerCase();
    const visible = terms.every((term) => text.includes(term));
    guide.hidden = !visible;
    matches += Number(visible);
  }
  count.textContent = `${matches} ${matches === 1 ? "guide" : "guides"}`;
});
