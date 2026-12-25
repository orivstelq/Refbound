"use strict";

const list = document.getElementById("library-list");
const input = document.getElementById("library-query");
const status = document.getElementById("library-status");

function element(tag, text) {
  const node = document.createElement(tag);
  if (text !== undefined) node.textContent = text;
  return node;
}

function link(text, href) {
  const node = element("a", text);
  node.href = href;
  return node;
}

function render(libraries) {
  const term = input.value.trim().toLowerCase();
  const matches = libraries.filter((library) =>
    [library.package, ...library.releases.map((entry) => entry.version)].some((value) => value.includes(term)));
  list.replaceChildren();
  status.textContent = `${matches.length} ${matches.length === 1 ? "library" : "libraries"}`;
  for (const library of matches) {
    const github = `https://github.com/${library.repository}`;
    const article = element("article");
    article.className = "panel";
    article.append(element("h2", library.package), element("p", library.exclusions));
    const capabilities = library.api_symbol
      ? `Exact documentation search and partial static API analysis (checked with ${library.api_symbol}).`
      : "Exact documentation search.";
    article.append(element("p", capabilities));
    for (const snapshot of library.releases) {
      const details = element("details");
      const paths = element("ul");
      for (const path of snapshot.paths) {
        const item = element("li");
        item.append(link(path, `${github}/${path.endsWith("/") ? "tree" : "blob"}/${snapshot.commit}/${path}`));
        paths.append(item);
      }
      details.append(
        element("summary", snapshot.version),
        element("p", `Commit ${snapshot.commit}`),
        link(library.license, `${github}/blob/${snapshot.commit}/${snapshot.license_path}`),
        paths,
      );
      article.append(details);
    }
    list.append(article);
  }
}

fetch("registry.json")
  .then((response) => {
    if (!response.ok) throw new Error("Registry unavailable");
    return response.json();
  })
  .then(({libraries}) => {
    input.addEventListener("input", () => render(libraries));
    document.getElementById("library-filter").hidden = false;
    render(libraries);
  })
  .catch(() => { status.textContent = "The registry could not be loaded. Try refreshing."; });
