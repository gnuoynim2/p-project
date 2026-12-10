// Items the app shows, in order: the 10 농산물 on the price map (src/teamForecasts.json).
// The backend only has to send products with these ids; anything else it sends is left out.
// Add an id here when its model is ready. With one category the forecast screen hides the
// category tabs; add another entry here to bring them back.
export const CATEGORIES = [
  {
    id: 'agri',
    name: '농산',
    itemIds: ['cabbage', 'radish', 'onion', 'leek', 'potato', 'carrot', 'cucumber', 'garlic', 'pepper', 'tomato'],
  },
];

export const ITEM_IDS = new Set(CATEGORIES.flatMap(category => category.itemIds));
