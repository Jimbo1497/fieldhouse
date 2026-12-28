/** Odds pages of a saved copy: the filters and sorts the server offers (backend/app/odds/api.py), on the lines saved with it. */
type Row = any;
export type SavedOdds = { props: Row[]; moves: Row[]; byBook: Record<string, Record<string, any>>; held: Record<string, string> };
const dec = (a: number) => (a > 0 ? 1 + a / 100 : 1 + 100 / -a);
const sides = (s?: string) => (s ? [s] : ["over", "under"]);
const cmp = (a: any, b: any) => (a < b ? -1 : a > b ? 1 : 0);
const med = (v: number[]) => { const s = [...v].sort((a, b) => a - b), m = s.length >> 1; return s.length % 2 ? s[m] : (s[m - 1] + s[m]) / 2; };

function filters(a: Record<string, string>) {
  const w = (a.player ?? "").toLowerCase().split(/\s+/).filter(Boolean), t = (a.team ?? "").toLowerCase(), books = new Set((a.books ?? "").split(",").filter(Boolean));
  const lim = (v?: string) => (v && Math.abs(+v) >= 100 ? dec(+v) : null), lo = lim(a.min_odds), hi = lim(a.max_odds);
  const scope = (x: Row) => (!a.league || x.league === a.league) && (!a.sport || x.sport === a.sport);
  const price = (p: number | null) => p != null && (lo === null || dec(p) >= lo) && (hi === null || dec(p) <= hi);
  const keep = (x: Row) => scope(x) && (!a.market || x.market === a.market) && (!a.game || x.matchup + x.date === a.game || x.game_id === a.game) && (!a.date || x.date === a.date) && (!a.player_id || x.player.id === a.player_id)
    && w.every((z) => x.player.name.toLowerCase().includes(z)) && (!t || (x.team ? `${x.team.name} ${x.team.abbr}` : [x.home, x.away, x.matchup].join(" ")).toLowerCase().includes(t));
  return { books, scope, price, keep, limited: lo !== null || hi !== null };
}

/** Which sportsbooks offer the best number, among those chosen. Mirrors value._compare on the server. */
function compare(x: Row) {
  const live = x.quotes.filter((q: any) => q.state === "live"), of = (...k: string[]) => live.filter((q: any) => k.includes(q.kind));
  const c: any = { books: live.length, low: null, high: null, common: null, line_gap: 0, price_gap: null, meaningful: false, best_over: null, best_under: null, line_over: null, line_under: null };
  if (!live.length) return c;
  const some = (...g: any[][]) => g.find((v) => v.length)!;
  const core = some(of("sportsbook"), of("pickem"), live).map((q) => q.line) as number[], mid = med(core), n = (v: number) => core.filter((z) => z === v).length;
  c.common = [...new Set(core)].sort((u, v) => n(v) - n(u) || Math.abs(u - mid) - Math.abs(v - mid) || u - v)[0];
  const lines = some(of("sportsbook", "pickem"), live).map((q) => q.line);
  c.low = Math.min(...lines); c.high = Math.max(...lines); c.line_gap = +(c.high - c.low).toFixed(2);
  const same = live.filter((q: any) => q.line === c.common && q.kind !== "pickem");
  const gaps = ["over", "under"].map((s) => same.filter((q: any) => q[s]).map((q: any) => q[s + "_implied"])).filter((v) => v.length > 1).map((v) => Math.max(...v) - Math.min(...v));
  c.price_gap = gaps.length ? Math.max(...gaps) : null;
  c.meaningful = (c.line_gap >= Math.max(0.5, 0.03 * c.common) && live.length > 1) || (c.price_gap ?? 0) >= 0.03;
  for (const s of ["over", "under"]) {
    if (live.length > 1 && c.line_gap) {
      const at = s === "over" ? c.low : c.high;
      c["line_" + s] = { line: at, books: live.filter((q: any) => q.line === at && q.kind !== "exchange").map((q: any) => ({ book: q.book, book_name: q.book_name, price: q[s] })) };
    }
    const have = live.filter((q: any) => q[s] && q.kind !== "pickem");
    if (have.length < 2) continue;
    const est = have.filter((q: any) => q.p_over != null), worth = (q: any) => q["p_" + s] * dec(q[s]) + q.p_push - 1;
    const pool = est.length ? est : have.filter((q: any) => q.line === c.common);
    if (!est.length && pool.length < 2) continue;
    const b = pool.reduce((m: any, q: any) => ((est.length ? worth(q) > worth(m) : dec(q[s]) > dec(m[s])) ? q : m));
    c["best_" + s] = { book: b.book, book_name: b.book_name, line: b.line, price: b[s], basis: est.length ? "estimate" : "price" };
  }
  return c;
}

export function savedOdds(o: SavedOdds, p: string, a: Record<string, string>, at: string): any {
  const F = filters(a), off = +(a.offset ?? 0), page = (r: Row[], n: number) => r.slice(off, off + +(a.limit ?? n));
  const uniq = (r: Row[], f: (x: Row) => [string, any]) => [...new Map(r.map(f)).values()], mine = o.props.filter(F.scope);
  const facets = {
    leagues: uniq(o.props, (x) => [x.league, [x.league, x.league_name]]).sort((x, y) => cmp(x[0], y[0])), sports: [...new Set(o.props.map((x) => x.sport))].sort(), markets: uniq(mine, (x) => [x.market, [x.market, x.market_label]]).sort((x, y) => cmp(x[1], y[1])),
    games: uniq(mine, (x) => [x.matchup + x.date, { id: x.matchup + x.date, label: x.matchup, start: x.start, league: x.league }]).sort((x, y) => cmp(x.start, y.start)), dates: [...new Set(mine.map((x) => x.date))].sort(),
    books: uniq(mine.flatMap((x) => x.quotes), (q) => [q.book, [q.book, q.book_name]]).sort((x, y) => cmp(x[1], y[1])),
  };
  if (p === "/odds/moves") {
    const by = new Map(o.props.map((x) => [x.id, x])), since = +(a.hours ?? 0) ? new Date(+new Date(at) - +a.hours * 36e5).toISOString() : "";
    const r = o.moves.filter((m) => { const x = by.get(m.prop_id); return x && F.keep(x) && (!F.books.size || F.books.has(m.book)) && (!a.kind || a.kind === "all" || m.kind === a.kind) && m.changed_at >= since && ((!a.side && !F.limited) || sides(a.side).some((s) => F.price(m[s]))); });
    const n = new Map<string, number>();
    r.forEach((m) => n.set(m.book_name, (n.get(m.book_name) ?? 0) + 1));
    return { total: r.length, line: r.filter((m) => m.kind === "line").length, price: r.filter((m) => m.kind === "price").length, by_book: [...n].sort((x, y) => y[1] - x[1]), rows: page(r, 60), facets, watched: mine.reduce((t, x) => t + x.quotes.length, 0) };
  }
  let rows = o.props.filter(F.keep);
  if (F.books.size) rows = rows.map((x) => {
    const quotes = x.quotes.filter((q: any) => F.books.has(q.book)), y = { ...x, quotes };
    // The server judged each sportsbook on its own when the copy was made; of those chosen, the best one counts.
    const v = [...F.books].map((b) => o.byBook[b]?.[x.id]).filter(Boolean).sort((m, n) => n.ev_cautious - m.ev_cautious)[0];
    return { ...y, compare: compare(y), value: v ?? (x.value && F.books.has(x.value.book) ? x.value : null) };
  }).filter((x) => x.quotes.length);
  if (p === "/odds/opportunities") {
    const held = new Map<string, number>(), add = (k: string) => held.set(k, (held.get(k) ?? 0) + 1), all = rows.length;
    rows = rows.filter((x) => {
      const v = x.value;
      if (!v) { add(!x.estimate ? "no_estimate" : F.books.size ? "no_gap" : "stale"); return false; }
      if (!v.qualifies) { add(v.held); return false; }
      const ok = (!a.side || v.side === a.side) && (!F.limited || F.price(v.price)) && v.score >= +(a.min_score ?? 0);
      if (!ok) add("filtered");
      return ok;
    });
    const K: Record<string, (x: Row, y: Row) => number> = { score: (x, y) => y.value.score - x.value.score, ev: (x, y) => y.value.ev - x.value.ev, gap: (x, y) => y.value.gap - x.value.gap, probability: (x, y) => y.value.p_model - x.value.p_model, start: (x, y) => cmp(x.start, y.start) };
    rows.sort(K[a.sort ?? "score"]);
    return { total: rows.length, examined: all, held: [...held].sort((x, y) => y[1] - x[1]).map(([id, n]) => ({ id, n, why: o.held[id] })), rows: page(rows, 40), facets };
  }
  if (F.limited || (p === "/odds/board" && a.side)) rows = rows.filter((x) => x.quotes.some((q: any) => q.state === "live" && sides(a.side).some((s) => F.price(q[s]))));
  const moved = (x: Row) => x.quotes.some((q: any) => q.line_moves || q.price_moves);
  const only: Record<string, (x: Row) => boolean> = { all: () => true, live: (x) => x.compare.books > 0, differences: (x) => x.compare.meaningful, compared: (x) => x.compare.books > 1, moved };
  const counts = Object.fromEntries(Object.entries(only).map(([k, f]) => [k, rows.filter(f).length]));
  rows = rows.filter(only[a.only ?? "all"]);
  const rate = (x: Row, k: string) => { const t = x.analysis?.[k]; return t ? Math.max(...sides(a.side).map((s) => t[s] / t.n)) : -1; };
  if (+(a.min_rate ?? 0)) rows = rows.filter((x) => rate(x, a.window ?? "l10") * 100 >= +a.min_rate);
  const last = (x: Row, f: (q: any) => any) => x.quotes.map(f).reduce((m: string, v: string) => (v > m ? v : m), ""), gap = (x: Row) => x.compare.line_gap / Math.max(1, x.compare.common || 1) + (x.compare.price_gap ?? 0), line = (x: Row) => x.analysis?.line ?? x.quotes[0].line;
  const K: Record<string, (x: Row, y: Row) => number> = {
    start: (x, y) => cmp(x.start, y.start) || cmp(x.matchup, y.matchup) || cmp(x.player.name, y.player.name), player: (x, y) => cmp(x.player.name, y.player.name) || cmp(x.market_label, y.market_label), books: (x, y) => y.compare.books - x.compare.books, gap: (x, y) => gap(y) - gap(x),
    line: (x, y) => line(y) - line(x), updated: (x, y) => cmp(last(y, (q) => q.seen_at), last(x, (q) => q.seen_at)), moved: (x, y) => cmp(last(y, (q) => (q.line_moves || q.price_moves ? q.changed_at : "")), last(x, (q) => (q.line_moves || q.price_moves ? q.changed_at : ""))),
    edge: (x, y) => (y.value?.gap ?? -9) - (x.value?.gap ?? -9), ...Object.fromEntries(["l5", "l10", "l20", "season", "opponent"].map((k) => [k, (x: Row, y: Row) => rate(y, k) - rate(x, k)])),
  };
  rows = [...rows].sort(K[a.sort ?? "start"] ?? K.start);
  const wins = new Map<string, number>();
  rows.forEach((x) => [x.compare.best_over, x.compare.best_under].forEach((b) => b && wins.set(b.book_name, (wins.get(b.book_name) ?? 0) + 1)));
  return { total: rows.length, counts, live: counts.live, differences: counts.differences, leaders: [...wins].sort((x, y) => y[1] - x[1]).slice(0, 8), books: new Set(rows.flatMap((x) => x.quotes.filter((q: any) => q.state === "live").map((q: any) => q.book))).size,
    players: new Set(rows.map((x) => x.player.id ?? x.player.name)).size, rows: page(rows, 40), facets, now: at };
}
