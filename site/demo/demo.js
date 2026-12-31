import {prepareSnapshot, rankSnapshot} from "./search.mjs";

const byId = (id) => document.getElementById(id);
const make = (tag, text, className) => {
  const element = document.createElement(tag);
  if (text !== undefined) element.textContent = text;
  if (className) element.className = className;
  return element;
};

function options(id, values) {
  const select = byId(id);
  select.replaceChildren(...values.map((value) => new Option(value, value)));
  return select;
}

function citation(item, title, open = false) {
  const ref = item.reference;
  const details = make("details");
  details.open = open;
  details.append(make("summary", title), make("pre", item.quote));

  const identity = make("dl", undefined, "identity");
  const values = {
    "Replay status": item.verification,
    "Version": `${ref.package} ${ref.version}`,
    "Commit": ref.commit,
    "Source": `${ref.source_path}:${ref.start_line}–${ref.end_line}`,
    "Byte range": `[${ref.start_byte}, ${ref.end_byte})`,
    "Evidence ID": ref.reference_id,
    "Source SHA-256": ref.source_sha256,
  };
  for (const [label, value] of Object.entries(values)) {
    identity.append(make("dt", label), make("dd", value));
  }
  const source = make("a", "Open exact source on GitHub →");
  const path = ref.source_path.split("/").map(encodeURIComponent).join("/");
  source.href = `https://github.com/${ref.repository}/blob/${ref.commit}/${path}#L${ref.start_line}-L${ref.end_line}`;
  details.append(identity, source);
  return details;
}

function setupSearch(corpus) {
  const libraries = options("doc-package", corpus.libraries.map(({package: name}) => name));
  const version = byId("doc-version");
  const query = byId("question");
  const output = byId("search-output");
  const indexes = new WeakMap();
  const library = () => corpus.libraries.find(({package: name}) => name === libraries.value);

  function renderSearch() {
    output.replaceChildren();
    const selected = library();
    const pin = version.value.trim();
    const snapshot = selected.versions.find((row) => row.version === pin);
    if (!snapshot) {
      output.append(make("p", `Version unavailable for ${selected.package}. Try ${selected.versions.map((row) => row.version).join(" or ")}.`, "status"));
      return;
    }
    if (!query.value.trim()) {
      output.append(make("p", "Enter a term or question to search this snapshot.", "status"));
      return;
    }
    if (!indexes.has(snapshot)) indexes.set(snapshot, prepareSnapshot(snapshot));
    const started = performance.now();
    const hits = rankSnapshot(indexes.get(snapshot), query.value);
    output.append(make("p", `${selected.package} ${pin} · ${hits.length} ranked ${hits.length === 1 ? "passage" : "passages"}`, "status"));
    const elapsed = performance.now() - started;
    output.append(make("p", `Browser ranking in ${elapsed.toFixed(2)} ms · Commit ${snapshot.commit}`, "mono identity"));
    if (!hits.length) output.append(make("p", "No matching passages in this snapshot."));
    hits.forEach(({file, passage, score}, index) => {
      const item = {
        quote: passage.quote,
        verification: "Verified against the local index at build time",
        reference: {
          package: selected.package,
          version: pin,
          repository: selected.repository,
          commit: snapshot.commit,
          source_path: file.path,
          source_sha256: file.source_sha256,
          start_byte: passage.bytes[0],
          end_byte: passage.bytes[1],
          start_line: passage.lines[0],
          end_line: passage.lines[1],
          reference_id: passage.id,
        },
      };
      const heading = passage.heading || file.path;
      output.append(citation(item, `#${index + 1} · ${heading} · score ${score.toFixed(2)}`, index === 0));
    });
  }

  function selectLibrary() {
    const selected = library();
    byId("available-versions").replaceChildren(...selected.versions.map((row) => new Option(row.version, row.version)));
    version.value = selected.versions.at(-1).version;
    query.value = selected.package === "httpx" ? "request timeout" : "application context";
    renderSearch();
  }
  libraries.addEventListener("change", selectLibrary);
  version.addEventListener("change", renderSearch);
  byId("search-form").addEventListener("submit", (event) => {
    event.preventDefault();
    renderSearch();
  });
  selectLibrary();
  byId("search-engine").hidden = false;
}

function setupRecordings(record) {
  const versions = Object.keys(record.commits);
  const from = options("from-version", versions);
  const to = options("to-version", versions);
  to.value = versions.at(-1);
  const upgrade = () => record.upgrades[`${from.value}:${to.value}`];
  const symbol = options("symbol", upgrade().comparisons.map((row) => row.symbol));
  const call = options("call", Object.keys(upgrade().calls));

  function renderUpgrade() {
    const output = byId("upgrade-output");
    const callOutput = byId("call-output");
    output.replaceChildren();
    callOutput.replaceChildren();
    const row = upgrade();
    symbol.disabled = call.disabled = !row;
    if (!row) {
      output.append(make("p", "Select two distinct versions to compare.", "status"));
      return;
    }
    const comparison = row.comparisons.find((item) => item.symbol === symbol.value);
    const changes = make("ul", undefined, "change-list");
    for (const change of comparison.changes) {
      const entry = make("li");
      entry.append(make("code", `${change.label} · ${change.subject}`),
                   make("strong", change.impact.replaceAll("_", " ").toLowerCase()));
      changes.append(entry);
    }
    const declarations = make("div", undefined, "declarations");
    declarations.append(...comparison.declarations.map((item, i) =>
      citation(item, `${i === 0 ? "Before" : "After"} · ${item.reference.version}`)));
    output.append(changes, declarations);

    const sample = row.calls[call.value];
    callOutput.append(make("pre", sample.code), make("p", sample.verdict, "status"));
    for (const finding of sample.findings) {
      callOutput.append(make("p", `Line ${finding.call.line}: ${finding.before} → ${finding.after}. ${finding.reason}`));
    }
  }

  for (const element of [from, to, symbol, call]) element.addEventListener("change", renderUpgrade);

  const abstention = byId("abstention-output");
  abstention.append(make("p", record.abstention.unsupported[0]),
                    make("p", record.abstention.verdict.replaceAll("_", " ").toLowerCase(), "status"),
                    make("p", "No claims or citations were returned."));
  renderUpgrade();
  byId("recording").hidden = false;
  byId("load-status").hidden = true;
}

async function load(asset, setup, status) {
  try {
    const response = await fetch(asset);
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    setup(await response.json());
    const hash = window.location.hash.slice(1);
    if (hash) byId(hash)?.scrollIntoView();
  } catch {
    byId(status).hidden = false;
    byId(status).textContent = "Unable to load this demo asset. Try refreshing.";
  }
}

load("../corpus.json", (corpus) => {
  setupSearch(corpus);
  byId("search-status").hidden = true;
}, "search-status");
load("../recordings.json", setupRecordings, "load-status");
