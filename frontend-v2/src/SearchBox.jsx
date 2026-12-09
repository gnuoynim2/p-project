import React, { useMemo, useState } from 'react';
import { SearchIcon } from './icons';
import { searchCatalog } from './catalog';
import { won } from './marketData';

// Header search: a combobox. Arrow keys move, Enter opens, Esc closes.
export default function SearchBox({ catalog }) {
  const [query, setQuery] = useState('');
  const [open, setOpen] = useState(false);
  const [active, setActive] = useState(0);
  const results = useMemo(() => searchCatalog(catalog, query), [catalog, query]);
  const showing = open && query.trim() !== '';
  const current = results[Math.min(active, results.length - 1)];

  function go(entry) {
    setQuery('');
    setOpen(false);
    location.hash = entry.href;
  }

  function onKeyDown(event) {
    if (event.nativeEvent.isComposing) return; // let the Korean IME finish the syllable first
    if (event.key === 'ArrowDown') {
      event.preventDefault();
      setOpen(true);
      setActive(i => Math.min(i + 1, results.length - 1));
    } else if (event.key === 'ArrowUp') {
      event.preventDefault();
      setActive(i => Math.max(i - 1, 0));
    } else if (event.key === 'Enter' && showing && current) {
      event.preventDefault();
      go(current);
    } else if (event.key === 'Escape') {
      setOpen(false);
    }
  }

  return (
    <div className="ap-search" role="search">
      <label htmlFor="ap-search-input" className="fh-sr-only">품목 검색</label>
      <div className="ap-search-field">
        <SearchIcon />
        <input id="ap-search-input" type="search" role="combobox" autoComplete="off" spellCheck="false"
          placeholder="품목 검색 (예: 배추, ㅂㅊ)" value={query}
          aria-expanded={showing} aria-controls="ap-search-results" aria-autocomplete="list"
          aria-activedescendant={showing && current ? `ap-search-${current.id}` : undefined}
          onChange={event => { setQuery(event.target.value); setOpen(true); setActive(0); }}
          onFocus={() => setOpen(true)} onBlur={() => setOpen(false)} onKeyDown={onKeyDown} />
      </div>
      {showing && (
        <ul id="ap-search-results" className="ap-search-list" role="listbox" aria-label="검색 결과">
          {results.length > 0 ? results.map(entry => (
            <li key={entry.id} id={`ap-search-${entry.id}`} role="option" aria-selected={entry === current}
              className="ap-search-option" onMouseEnter={() => setActive(results.indexOf(entry))}
              onMouseDown={event => { event.preventDefault(); go(entry); }}>
              <span className="ap-search-name">{entry.name}</span>
              <span className="ap-search-meta">{entry.category}</span>
              <span className="ap-search-price">{entry.priceLabel} {won(entry.price)}</span>
            </li>
          )) : (
            <li className="ap-search-empty" role="option" aria-selected="false" aria-disabled="true">
              ‘{query.trim()}’에 맞는 품목이 없어요. 배추, 돼지고기, 고등어처럼 품목 이름으로 찾아 보세요.
            </li>
          )}
        </ul>
      )}
    </div>
  );
}
