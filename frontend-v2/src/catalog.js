import { buildCategories } from './categories';
import { labelContext } from './forecastLabels';

// Other names people type for an item. Add a word here when a search should find it.
// 키는 품목 이름의 첫 낱말 ('풋고추 청양고추' → '풋고추', '깐마늘(국산) 남도' → '깐마늘').
export const ALIASES = {
  배추: ['김장배추'],
  무: ['무우'],
  대파: ['파'],
  깐마늘: ['마늘'],
  피마늘: ['마늘'],
  청양고추: ['고추'],
  풋고추: ['고추'],
  붉은고추: ['고추'],
  건고추: ['고추', '고춧가루'],
};
const baseName = name => name.split(/[\s(]/)[0];
const aliasesOf = entry => ALIASES[baseName(entry.name)] ?? [];

// Every item the app can show, once: the dashboard's products (예측이 있는 품목 전부).
// All of them open the forecast screen and can go in the cart when they have a weekly forecast.
export function buildCatalog(dashboard) {
  if (!dashboard) return [];
  return buildCategories(dashboard.products).flatMap(category => category.items.map(product => ({
    id: product.id,
    name: product.name,
    category: category.name,
    href: '#forecast/item/' + product.id,
    price: product.price,
    priceLabel: labelContext(
      product.actualDate
        ?? product.series?.day?.history?.at(-1)?.date
        ?? dashboard.asOf
    ).baseWord,
    change: product.change,
    changeLabel: '전일 대비',
    cartable: Boolean(product.series?.week?.forecast?.length),
  })));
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
      const names = [entry.name, baseName(entry.name), ...aliasesOf(entry)].map(name => name.replace(/\s+/g, '').toLowerCase());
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
