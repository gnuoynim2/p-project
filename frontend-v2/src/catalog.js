import { CATEGORIES } from './categories';
import { labelContext } from './forecastLabels';
import { instruments } from './MarketTiles';

// Other names people type for an item. Add a word here when a search should find it.
export const ALIASES = {
  cabbage: ['김장배추'],
  radish: ['무우'],
  leek: ['파'],
  garlic: ['마늘'],
  pepper: ['고추', '풋고추'],
};

const CATEGORY_OF = Object.fromEntries(CATEGORIES.flatMap(category => category.itemIds.map(id => [id, category.name])));

// Every item the app can show, once. All of them open the forecast screen. Items the dashboard
// has carry its price and can go in the cart; map items it lacks (a backend that has no model for
// them yet) use the map's price, and the forecast screen says their forecast is not ready.
export function buildCatalog(dashboard) {
  const entries = new Map();
  if (dashboard) {
    const base = labelContext(dashboard.asOf).baseWord;
    for (const id of Object.keys(CATEGORY_OF)) {
      const product = dashboard.products.find(item => item.id === id);
      if (!product) continue;
      entries.set(id, {
        id,
        name: product.name,
        category: CATEGORY_OF[id],
        href: '#forecast/item/' + id,
        price: product.price,
        priceLabel: base,
        change: product.change,
        changeLabel: '전일 대비',
        cartable: Boolean(product.series?.week?.forecast?.length),
      });
    }
  }
  for (const item of instruments) {
    if (entries.has(item.id)) continue;
    entries.set(item.id, {
      id: item.id,
      name: item.name,
      category: CATEGORY_OF[item.id] ?? '농산',
      href: '#forecast/item/' + item.id,
      price: item.last.actual,
      priceLabel: labelContext(item.last.date).baseWord,
      change: item.change,
      changeLabel: '직전 관측일 대비',
      cartable: false,
    });
  }
  return [...entries.values()];
}

const INITIALS = 'ㄱㄲㄴㄷㄸㄹㅁㅂㅃㅅㅆㅇㅈㅉㅊㅋㅌㅍㅎ';
const initials = text => [...text].map(ch => {
  const code = ch.charCodeAt(0) - 0xac00;
  return code >= 0 && code < 11172 ? INITIALS[Math.floor(code / 588)] : ch;
}).join('');
const onlyInitials = text => [...text].every(ch => INITIALS.includes(ch));

// Matches the name or an alias: exact, then prefix, then anywhere, then initials (ㅂㅊ → 배추).
export function searchCatalog(catalog, query, limit = 8) {
  const q = query.replace(/\s+/g, '').toLowerCase();
  if (!q) return [];
  const byInitials = onlyInitials(q);
  return catalog
    .map(entry => {
      const names = [entry.name, ...(ALIASES[entry.id] ?? [])].map(name => name.replace(/\s+/g, '').toLowerCase());
      let score = 0;
      for (const name of names) {
        if (name === q) score = Math.max(score, 4);
        else if (name.startsWith(q)) score = Math.max(score, 3);
        else if (name.includes(q)) score = Math.max(score, 2);
        else if (byInitials && initials(name).includes(q)) score = Math.max(score, 1);
      }
      return { entry, score };
    })
    .filter(result => result.score > 0)
    .sort((a, b) => b.score - a.score || a.entry.name.localeCompare(b.entry.name, 'ko'))
    .slice(0, limit)
    .map(result => result.entry);
}
