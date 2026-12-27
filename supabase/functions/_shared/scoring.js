// Движок подсчёта очков ЕБЛ по регламенту четвёртого чемпионата (2026).
// Вход — «входящий остаток» из таблицы Комиссии (всё до cutoverWeek) и журнал подтверждённых походов.
// Выход — итоговая таблица и разбивка очков по каждому походу.

export const PLACE_PTS = [15, 12, 10, 8, 6, 4, 2, 1];

// Date, у которой UTC-поля показывают московское время
export const msk = (d) => new Date(new Date(d).getTime() + 3 * 3600e3);
export const dayKey = (m) => m.toISOString().slice(0, 10);

// Границы зачёта в МСК. Неделю закрываем в воскресенье в 23:00 или в полночь 1 января.
const DAY = 864e5;
const jan = (year) => Date.UTC(year, 0, 1);
const secondWeek = (year) => jan(year) + (7 - (new Date(jan(year)).getUTCDay() + 6) % 7) * DAY;
export const lastWeek = (year) => 1 + Math.ceil((jan(year + 1) - secondWeek(year)) / (7 * DAY));

export function weekDates(year, w) {
  const monday = secondWeek(year);
  const start = w === 1 ? jan(year) : monday + (w - 2) * 7 * DAY;
  const end = Math.min(jan(year + 1), monday + (w - 1) * 7 * DAY);
  return [new Date(start), new Date(end - DAY)];
}

export function weekOf(date, season) {
  const m = msk(date);
  const w = 2 + Math.floor((m.getTime() + 3600e3 - secondWeek(season)) / (7 * DAY));
  // Год — по заходу. Запоздалый пост не уводит декабрьский поход в январскую неделю.
  return Math.max(1, Math.min(lastWeek(season), w));
}

export function closedWeeks(now) {
  const m = msk(now), year = m.getUTCFullYear(), dow = m.getUTCDay(), w = weekOf(now, year);
  const due = [];
  // Предыдущий сезон ждёт решения по декабрьским заявкам и после закрытия W1.
  if (year > 2026 && m.getTime() < jan(year) + 7 * DAY) due.push([year - 1, lastWeek(year - 1)]);
  if (w > 1 && (dow === 0 ? m.getUTCHours() >= 23 : dow <= 3)) due.push([year, w - 1]);
  return due;
}

// Очки за места с делёжкой (п. 7): rows — [[ник, число бань]] по убыванию, только с банями > 0
export function placePoints(rows) {
  const out = {};
  for (let i = 0; i < rows.length;) {
    let j = i;
    while (j + 1 < rows.length && rows[j + 1][1] === rows[i][1]) j++;
    const pts = rows.slice(i, j + 1).map((_, k) => PLACE_PTS[i + k] ?? 0);
    const avg = Math.round((pts.reduce((a, x) => a + x, 0) / pts.length) * 10) / 10;
    for (let k = i; k <= j; k++) out[rows[k][0]] = avg;
    i = j + 1;
  }
  return out;
}

// ждёт ли долгая подтверждения Комиссии: поход запощен в срок из настройки long_confirm
export function longGated(gate, postedAt) {
  if (!gate?.from || !gate?.to) return false;
  const t = new Date(postedAt).getTime();
  return t >= new Date(gate.from).getTime() && t < new Date(gate.to).getTime();
}

const companyPts = (n) => (n >= 9 ? 3 : n >= 6 ? 2 : n >= 3 ? 1 : 0);

// Ключ страны/региона для сравнения (п. 14): в таблице встречается и «Московская обл», и «Московская обл.»,
// а OpenStreetMap пишет «Кировская область», «Республика Татарстан» — это один и тот же регион
export function regionKey(s) {
  return ` ${String(s ?? "").toLowerCase().replace(/ё/g, "е").replace(/[.,«»"()]/g, " ")} `
    .replace(/ область /g, " обл ").replace(/ (республика|респ|город|г) /g, " ")
    .replace(/ автономный округ /g, " ао ").replace(/\s+/g, " ").trim();
}

/**
 * @param {object} p
 * @param {number} p.season
 * @param {number} p.cutoverWeek   первая неделя, которую считает портал
 * @param {Date}   p.now
 * @param {Map<number,{type,country,region}>} p.baths
 * @param {{bath_id,year,nick,n}[]} p.legacyVisits
 * @param {{nick,total,baths,u,uu,long,k,pub,reg,week_pts,week_baths}[]} p.legacyStandings
 * @param {{id,bath_id,entered_at,posted_at,duration_min,players:{nick,duration_min?}[]}[]} p.visits  только status = ok;
 *   у участника может быть своя длительность (18.10: «я и Фил — долгую, Диман — экспресс»), пусто — как у похода
 * @param {{from,to}|null} [p.longGate]  на время кубка (22.11) долгая у походов, запощенных в этот срок, идёт в зачёт
 *   только с отметкой Комиссии long_ok (две отметки в чате)
 */
export function computeStandings({ season, cutoverWeek, now, baths, legacyVisits, legacyStandings, visits, longGate = null }) {
  const S = new Map();
  const row = (nick) => {
    if (!S.has(nick)) S.set(nick, { nick, total: 0, baths: 0, u: 0, uu: 0, long: 0, k: 0, pub: 0, reg: 0, week_pts: {}, week_baths: {}, week_gain: 0 });
    return S.get(nick);
  };
  for (const l of season === 2026 ? legacyStandings : []) {
    Object.assign(row(l.nick), {
      total: +l.total, baths: l.baths, u: l.u, uu: l.uu, long: l.long, k: l.k, pub: l.pub, reg: l.reg,
      week_pts: { ...l.week_pts }, week_baths: { ...l.week_baths }, week_gain: 0,
    });
  }

  // что у участника уже есть в сезоне (для уникальных, регионов, стран) и где лига вообще была (для ультрауникальных)
  const seen = new Map(), regions = new Map(), countries = new Map(), everVisited = new Set();
  const setOf = (m, nick) => (m.has(nick) ? m.get(nick) : m.set(nick, new Set()).get(nick));
  const remember = (nick, bathId) => {
    const b = baths.get(bathId);
    setOf(seen, nick).add(bathId);
    if (b?.region && b?.country) setOf(regions, nick).add(regionKey(b.country) + "/" + regionKey(b.region));
    if (b?.country) setOf(countries, nick).add(regionKey(b.country));
  };
  for (const lv of legacyVisits) {
    if (lv.year <= season) everVisited.add(lv.bath_id);
    if (lv.year === season) remember(lv.nick, lv.bath_id);
  }

  // История УУ не сбрасывается в январе, личные уникальные, регионы и страны — сбрасываются.
  for (const v of visits) {
    if (msk(v.entered_at).getUTCFullYear() < season && v.duration_min >= 60) everVisited.add(v.bath_id);
  }
  // журнал: только походы этого сезона начиная с cutoverWeek. Повтор бани в те же сутки (п. 5) движок сам не срезает:
  // бани часто кидают за прошлый день, и «те же сутки» по дате захода бывают мнимыми — Комиссия видит предупреждение
  // и решает сама; засчитала — очки идут (решение лиги 27.09.2026)
  const entries = [];
  const sorted = visits
    .map((v) => ({ ...v, week: weekOf(v.posted_at, season), day: dayKey(msk(v.entered_at)) }))
    .filter((v) => v.week >= cutoverWeek && msk(v.entered_at).getUTCFullYear() === season && v.duration_min >= 60)
    .sort((a, b) => new Date(a.entered_at) - new Date(b.entered_at) || a.id - b.id);
  for (const v of sorted) {
    for (const p of v.players) entries.push({ v, nick: p.nick, dur: p.duration_min ?? v.duration_min });
  }
  // компания — все участники в этой бане в эти сутки (п. 11)
  const company = new Map();
  for (const e of entries) {
    const key = e.v.bath_id + "|" + e.v.day;
    setOf(company, key).add(e.nick);
  }
  // ультрауникальная — первый день, когда кто-то из лиги дошёл до бани, где с 2023 года никого не было (п. 13)
  const ultraDay = new Map();
  for (const e of entries) {
    if (!everVisited.has(e.v.bath_id) && !ultraDay.has(e.v.bath_id)) ultraDay.set(e.v.bath_id, e.v.day);
  }

  const current = msk(now).getUTCFullYear() > season ? lastWeek(season) + 1 : weekOf(now, season);
  const breakdown = {};
  for (const e of entries) {
    const r = row(e.nick), b = baths.get(e.v.bath_id) || {}, lines = [];
    lines.push(["visit", 1]);
    if (b.type === "public") { lines.push(["public", 1]); r.pub += 1; }
    const kp = companyPts(company.get(e.v.bath_id + "|" + e.v.day).size);
    if (kp) { lines.push(["company", kp]); r.k += kp; }
    if (!setOf(seen, e.nick).has(e.v.bath_id)) { lines.push(["unique", 1]); r.u += 1; }
    if (ultraDay.get(e.v.bath_id) === e.v.day) { lines.push(["ultra", 1]); r.uu += 1; }
    if (b.region && b.country && !setOf(regions, e.nick).has(regionKey(b.country) + "/" + regionKey(b.region))) { lines.push(["region", 1]); r.reg += 1; }
    if (b.country && !setOf(countries, e.nick).has(regionKey(b.country))) { lines.push(["country", 1]); r.reg += 1; }
    // долгий — по своей длительности каждого (п. 15); на время кубка — после подтверждения Комиссии
    if (e.dur > 150 && (e.v.long_ok || !longGated(longGate, e.v.posted_at))) { lines.push(["long", 1]); r.long += 1; }
    remember(e.nick, e.v.bath_id);
    const pts = lines.reduce((a, l) => a + l[1], 0);
    r.total += pts;
    r.baths += 1;
    r.week_baths[e.v.week] = (r.week_baths[e.v.week] || 0) + 1;
    if (e.v.week === current) r.week_gain += pts;   // движение ▲▼ в таблице: набрано с прошлого воскресенья
    (breakdown[e.v.id] ||= {})[e.nick] = { total: pts, lines };
  }
  for (const b of ultraDay.keys()) everVisited.add(b);

  // очки за места — только за закрытые недели (п. 7, 8)
  for (let w = cutoverWeek; w < current; w++) {
    const rows = [...S.values()].map((r) => [r.nick, r.week_baths[w] || 0]).filter((x) => x[1] > 0).sort((a, b) => b[1] - a[1]);
    if (!rows.length) continue;
    const pts = placePoints(rows);
    for (const [nick, p] of Object.entries(pts)) {
      const r = row(nick);
      r.week_pts[w] = p;
      r.total += p;
      if (w === current - 1) r.week_gain += p;
    }
  }
  for (const r of S.values()) { r.total = Math.round(r.total * 100) / 100; r.week_gain = Math.round(r.week_gain * 100) / 100; }
  return { standings: [...S.values()], breakdown, currentWeek: current };
}

// Декабрьскую заявку могут засчитать в январе. Считаем и закрытые сезоны портала
// из тех же походов, чтобы сохранить их разбивки в ленте и очки Кубка.
export function computeSeasons(input) {
  const season = msk(input.now).getUTCFullYear();
  const archives = [], breakdown = {};
  for (let year = 2026; year <= season; year++) {
    const result = computeStandings({ ...input, season: year, cutoverWeek: year === 2026 ? input.cutoverWeek : 1 });
    Object.assign(breakdown, result.breakdown);
    if (year === season) return { ...result, season, archives, breakdown };
    archives.push({ season: year, standings: result.standings });
  }
  throw new Error("Сезон портала ещё не начался");
}
