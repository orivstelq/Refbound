const words = (value) => value.toLowerCase().match(/[\p{L}\p{N}_]+/gu) ?? [];

export function prepareSnapshot(snapshot) {
  const frequency = new Map();
  const rows = snapshot.files.flatMap((file) => file.passages.map((passage) => {
    const text = words(passage.quote);
    const title = words(`${passage.heading} ${file.path}`);
    const terms = new Map();
    for (const word of text) terms.set(word, (terms.get(word) ?? 0) + 1);
    for (const word of new Set(title)) terms.set(word, (terms.get(word) ?? 0) + 2);
    for (const word of terms.keys()) frequency.set(word, (frequency.get(word) ?? 0) + 1);
    return {file, passage, terms, length: text.length + 2 * new Set(title).size};
  }));
  const meanLength = rows.reduce((total, row) => total + row.length, 0) / (rows.length || 1);
  return {rows, frequency, meanLength: meanLength || 1};
}

export function rankSnapshot(index, query) {
  const terms = [...new Set(words(query.slice(0, 200)))].slice(0, 16);
  const matches = [];
  for (const row of index.rows) {
    let score = 0;
    for (const term of terms) {
      const count = row.terms.get(term);
      if (!count) continue;
      const df = index.frequency.get(term);
      const idf = Math.log1p((index.rows.length - df + 0.5) / (df + 0.5));
      score += idf * (count * 2.2) / (count + 1.2 * (0.25 + 0.75 * row.length / index.meanLength));
    }
    if (score > 0) matches.push({row, score});
  }
  // Modern JavaScript sorts stably. Equal scores retain the immutable corpus order.
  matches.sort((first, second) => second.score - first.score);
  return matches.slice(0, 10).map(({row, score}) => ({...row, score}));
}
