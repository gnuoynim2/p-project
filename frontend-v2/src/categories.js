// 예측 화면의 분류 탭과 품목 순서.
// 백엔드(/api/dashboard)가 품목마다 category(채소류·과일류·식량작물·특용작물)를 보내면 그 값으로 묶는다.
// 품목을 여기 적지 않는다: DB 에 오늘 예측이 있는 품목은 모두 나오고, 새 품목도 자동으로 들어온다.
// category 가 없는 자료(백엔드 없이 여는 예시 화면)는 예전처럼 아래 10개 품목만 '농산' 한 묶음으로 보여 준다.

// 분류 탭 순서. 여기 없는 분류는 뒤에 가나다순으로 붙는다.
const CATEGORY_ORDER = ['채소류', '과일류', '식량작물', '특용작물'];

export const DEMO_CATEGORY = {
  id: 'agri',
  name: '농산',
  itemIds: ['cabbage', 'radish', 'onion', 'leek', 'potato', 'carrot', 'cucumber', 'garlic', 'pepper', 'tomato'],
};

const hasCategory = products => products.some(product => typeof product.category === 'string' && product.category !== '');

// products → [{ id, name, items: [product, ...] }]. 분류 안의 품목은 이름 가나다순.
export function buildCategories(products) {
  if (!hasCategory(products)) {
    const byId = new Map(products.map(product => [product.id, product]));
    const items = DEMO_CATEGORY.itemIds.map(id => byId.get(id)).filter(Boolean);
    return [{ id: DEMO_CATEGORY.id, name: DEMO_CATEGORY.name, items: items.length ? items : products }];
  }
  const groups = new Map();
  for (const product of products) {
    const name = product.category || '기타';
    if (!groups.has(name)) groups.set(name, []);
    groups.get(name).push(product);
  }
  const rank = name => {
    const index = CATEGORY_ORDER.indexOf(name);
    return index < 0 ? CATEGORY_ORDER.length : index;
  };
  return [...groups.entries()]
    .sort(([a], [b]) => rank(a) - rank(b) || a.localeCompare(b, 'ko'))
    .map(([name, items]) => ({
      id: 'cat-' + name,
      name,
      items: [...items].sort((a, b) => a.name.localeCompare(b.name, 'ko')),
    }));
}

// 예시 화면에서만 쓰는 품목 거르기: category 가 없는 자료면 위 10개만 남긴다.
export function listedProducts(products) {
  if (hasCategory(products)) return products;
  const ids = new Set(DEMO_CATEGORY.itemIds);
  const listed = products.filter(product => ids.has(product.id));
  return listed.length > 0 ? listed : products;
}
