const views = document.querySelectorAll("[data-view]");
const image = document.querySelector("#session");
for (const button of views) {
  button.addEventListener("click", () => {
    const view = button.dataset.view;
    for (const tab of views) tab.setAttribute("aria-pressed", String(tab === button));
    document.querySelector("#slim").srcset = view + "-44.png";
    image.src = view + "-90.png";
    document.querySelector("#full").href = image.src;
    image.alt = view === "tour"
      ? "The upgrade audit identifies proxies as a removed HTTPX Client parameter and flags unpacked arguments for review."
      : "HTTPX 0.27.2 returns the resource limits guide and original line numbers.";
  });
}
document.querySelector("#copy").addEventListener("click", async () => {
  const command = document.querySelector("#install-line");
  const status = document.querySelector("#notice");
  try {
    await navigator.clipboard.writeText(command.textContent);
    status.textContent = "Copied to clipboard";
  } catch {
    const selection = window.getSelection();
    selection.selectAllChildren(command);
    status.textContent = "Command selected. Copy using your keyboard.";
  }
});
