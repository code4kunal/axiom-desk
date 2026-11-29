/** Palette order: exact match, then prefix, then earliest substring, then shortest; ties keep input order. */
export function rankSymbols(symbols: string[], term: string, cap = 8): string[] {
  if (!term) return symbols.slice(0, cap);
  return symbols
    .map((s) => ({ s, at: s.indexOf(term) }))
    .filter((x) => x.at >= 0)
    .sort((a, b) => Number(b.s === term) - Number(a.s === term) || a.at - b.at || a.s.length - b.s.length)
    .slice(0, cap)
    .map((x) => x.s);
}
