"use strict";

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
  source.href = `https://github.com/encode/httpx/blob/${ref.commit}/${path}#L${ref.start_line}-L${ref.end_line}`;
  details.append(identity, source);
  return details;
}

function setup(record) {
  const versions = Object.keys(record.commits);
  const docs = options("doc-version", [...versions, "99.0"]);
  const question = options("question", record.questions);
  docs.value = versions.at(-1);
  const from = options("from-version", versions);
  const to = options("to-version", versions);
  to.value = versions.at(-1);
  const upgrade = () => record.upgrades[`${from.value}:${to.value}`];
  const symbol = options("symbol", upgrade().comparisons.map((row) => row.symbol));
  const call = options("call", Object.keys(upgrade().calls));

  function renderSearch() {
    const row = record.queries[docs.value][question.selectedIndex];
    const output = byId("search-output");
    output.replaceChildren();
    if (row.verdict === "VERSION_UNAVAILABLE") {
      output.append(make("p", "Version unavailable. No evidence was returned.", "status"));
      return;
    }
    output.append(make("p", `Commit ${record.commits[docs.value]}`, "mono identity"));
    if (!row.passages.length) {
      output.append(make("p", "No matching passages."));
      return;
    }
    output.append(...row.passages.map((item) =>
      citation(item, `#${item.rank} · ${item.reference.source_path}`, item.rank === 1)));
  }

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

  for (const element of [docs, question]) element.addEventListener("change", renderSearch);
  for (const element of [from, to, symbol, call]) element.addEventListener("change", renderUpgrade);

  const abstention = byId("abstention-output");
  abstention.append(make("p", record.abstention.unsupported[0]),
                    make("p", record.abstention.verdict.replaceAll("_", " ").toLowerCase(), "status"),
                    make("p", "No claims or citations were returned."));
  renderSearch();
  renderUpgrade();
  byId("recording").hidden = false;
  byId("load-status").hidden = true;
  const hash = window.location.hash.slice(1);
  if (hash) byId(hash)?.scrollIntoView();
}

fetch("../recordings.json")
  .then((response) => {
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    return response.json();
  })
  .then(setup)
  .catch(() => {
    byId("load-status").textContent = "The recorded results could not be loaded. Try refreshing.";
  });
