// Categories and items on the forecast screen, in tab order.
// The backend only has to send products with these ids. Add an id here when its model is ready.
export const CATEGORIES = [
  { id: 'agri', name: '농산', itemIds: ['cabbage', 'radish', 'onion'] },
  { id: 'livestock', name: '축산', itemIds: ['pork', 'chicken', 'beef'] },
  { id: 'fishery', name: '수산', itemIds: ['mackerel', 'squid', 'flatfish'] },
];
