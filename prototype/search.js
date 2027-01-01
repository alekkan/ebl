// Поиск по уже загруженным данным. У запроса и у каждой записи — одни и те же правила.
window.EBLSearch = (() => {
  const clean = (s) => String(s ?? "").normalize("NFKD").toLowerCase().replace(/и\u0306/g, "й")
    .replace(/[\u0300-\u036f]/gu, "").replace(/([^\d\s])(\d)/gu, "$1 $2").replace(/(\d)([^\d\s])/gu, "$1 $2")
    .replace(/[^\p{L}\d]+/gu, " ").trim();
  const letters = "a b v g d e zh z i y k l m n o p r s t u f kh ts ch sh shch - y - e yu ya".split(" ");
  const latin = Object.fromEntries([..."абвгдежзийклмнопрстуфхцчшщъыьэюя"].map((c, i) => [c, letters[i]]));
  const translit = (s) => s.replace(/[а-я]/g, (c) => latin[c] === "-" ? "" : latin[c])
    .replace(/kh/g, "h").replace(/iy\b/g, "i").replace(/y/g, "i").replace(/j/g, "i");
  const en = "qwertyuiop[]asdfghjkl;'zxcvbnm,.", ru = "йцукенгшщзхъфывапролджэячсмитьбю";
  const swap = (s, a, b) => [...s].map((c) => b[a.indexOf(c)] ?? c).join("");
  const aliases = { мск: "москва", спб: "санкт петербург", питер: "петербург" };
  const short = (s) => s.replace(/высш[а-я]* разряд[а-я]*/gu, "вр")
    .replace(/(\d+) (?:разряд[а-я]*|р)(?!\p{L})/gu, "$1 р");

  function index(name, extra = [], id) {
    const title = clean(name), text = clean([name, ...extra].join(" "));
    const alias = short(text);
    const full = alias === text ? text : text + " " + alias;
    return { title, full, latinTitle: translit(title), latin: translit(full), id: id == null ? "" : String(id) };
  }

  // Одна вставка, потерянная буква, замена или перестановка соседних букв.
  // Не исправляем цифры (разряды, корпуса) и короткие ники.
  function near(q, w) {
    if (q.length < 4 || /\d/.test(q) || Math.abs(q.length - w.length) > 1 || q.length > 48) return false;
    let i = 0;
    while (i < q.length && q[i] === w[i]) i++;
    if (q.length !== w.length) return q.slice(i + (q.length > w.length)) === w.slice(i + (q.length < w.length));
    return q.slice(i + 1) === w.slice(i + 1) ||
      (q[i] === w[i + 1] && q[i + 1] === w[i] && q.slice(i + 2) === w.slice(i + 2));
  }
  function variants(raw) {
    const s = raw.toLowerCase(), list = [s];
    if (/[a-z]/.test(s)) list.push(swap(s, en, ru));
    if (/[а-я]/.test(s)) list.push(swap(s, ru, en));
    return [...new Set(list.map(clean).filter(Boolean))].map((query, i) => {
      const phrase = short(query).split(" ").map((word) => Object.hasOwn(aliases, word) ? aliases[word] : word).join(" ");
      const words = phrase.split(" ");
      return { phrase, latin: translit(phrase), cost: i ? 12 : 0, words: words.map((w) => [w, translit(w)]) };
    });
  }
  function score(doc, v, fuzzy) {
    if (doc.title === v.phrase) return v.cost;
    if (v.latin.length >= 2 && doc.latinTitle === v.latin) return v.cost + 2;
    let points = doc.title.startsWith(v.phrase) ? 1 : 3;
    for (const [w, tr] of v.words) {
      if (/^\d+$/.test(w)) {
        if (!(" " + doc.full + " ").includes(" " + w + " ")) return Infinity;
      } else if (doc.title.startsWith(w)) continue;
      else if (doc.title.includes(" " + w)) points += 1;
      else if (doc.title.includes(w)) points += 3;
      else if (doc.full.includes(w)) points += 6;
      else if (tr.length >= 2 && doc.latin.includes(tr)) points += 9;
      else if (fuzzy && w.length >= 4 && (doc.full.split(" ").some((x) => near(w, x)) ||
        (/[a-z]/.test(w) && doc.latin.split(" ").some((x) => near(tr, x))))) points += 30;
      else return Infinity;
    }
    return points + v.cost;
  }
  // При равном качестве сохраняем исходный порядок: близость, популярность или дату.
  function find(rows, input, describe, { fuzzy = true, keepOrder = false } = {}) {
    const raw = input.trim().slice(0, 120);
    if (!raw) return rows;
    const id = raw.match(/^(?:(?:https?:\/\/)?(?:www\.)?ebl\.su\/)?(?:#(?:bath=)?|№\s*)(\d+)$/i)?.[1];
    if (id) return rows.filter((r) => describe(r).id === id);
    const qs = variants(raw);
    if (!qs.length) return [];
    const indexed = rows.map((r) => [r, describe(r)]);
    // Уточнение «бани» опускаем только при пустой выдаче и наличии названия.
    const relaxed = qs.filter((v) => !v.cost && v.words.some(([w]) => /^бан[ияь]$/.test(w)))
      .map((v) => ({ ...v, words: v.words.filter(([w]) => !/^бан[ияь]$/.test(w)) }))
      .filter((v) => v.words.some(([w]) => w.length >= 3 && !/^(москва|россия|петербург|\d+)$/.test(w)));
    for (const [queries, approx] of [[qs, false], [relaxed, false], [qs, true], [relaxed, true]]) {
      if (!queries.length || (queries === relaxed && !fuzzy)) continue;
      if (approx && (!fuzzy || raw.length < 4)) break;
      const hits = [];
      for (const [r, doc] of indexed) {
        let rank = doc.id === raw ? -1 : Infinity;
        for (const v of queries) rank = Math.min(rank, score(doc, v, approx));
        if (rank < Infinity) hits.push({ r, rank });
      }
      if (hits.length) return (keepOrder ? hits : hits.sort((a, b) => a.rank - b.rank)).map(({ r }) => r);
    }
    return [];
  }
  return { index, find };
})();
