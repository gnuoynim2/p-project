import React, { useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react';

// A row that scrolls sideways instead of wrapping onto more lines.
// Drag it with the mouse, swipe it, use a trackpad or shift+wheel, or Tab through it.
// The bar under it shows which part of the whole row is on screen; drag or click the bar
// to move too. When everything fits there is no bar.
// When `activeKey` changes, the row scrolls to show the entry marked aria-pressed="true"
// (on first show it is centred, so an item opened from the map is not hidden off to the side).
export default function DragRow({ as: Tag = 'div', className = '', activeKey, children, ...rest }) {
  const rowRef = useRef(null);
  const barRef = useRef(null);
  const rowDrag = useRef(null); // { x, left, id, moved } while the mouse drags the row
  const barDrag = useRef(null); // { x, left, id, scale } while the mouse drags the bar
  const swallowClick = useRef(false);
  const shown = useRef(false);
  const [view, setView] = useState({ start: 0, size: 1 }); // visible part, as shares of the whole row
  const [dragging, setDragging] = useState(false);

  const measure = useCallback(() => {
    const row = rowRef.current;
    if (!row || row.scrollWidth === 0) return;
    const next = { start: row.scrollLeft / row.scrollWidth, size: Math.min(1, row.clientWidth / row.scrollWidth) };
    setView(prev => (Math.abs(prev.start - next.start) < 1e-4 && Math.abs(prev.size - next.size) < 1e-4 ? prev : next));
  }, []);

  // Content can change width on any render (and when the web font arrives); the row itself on resize.
  useLayoutEffect(measure);
  useEffect(() => {
    const observer = new ResizeObserver(measure);
    observer.observe(rowRef.current);
    document.fonts?.ready.then(measure);
    return () => observer.disconnect();
  }, [measure]);

  const reveal = useCallback(center => {
    const row = rowRef.current;
    const active = row?.querySelector('[aria-pressed="true"]');
    if (!active) return;
    const rowBox = row.getBoundingClientRect();
    const box = active.getBoundingClientRect();
    const margin = 32;
    let delta = 0;
    if (center) delta = box.left + box.width / 2 - (rowBox.left + rowBox.width / 2);
    else if (box.left < rowBox.left + margin) delta = box.left - rowBox.left - margin;
    else if (box.right > rowBox.right - margin) delta = box.right - rowBox.right + margin;
    if (center && box.left >= rowBox.left && box.right <= rowBox.right) delta = 0; // already in view
    if (delta !== 0) row.scrollTo({ left: row.scrollLeft + delta, behavior: center ? 'auto' : 'smooth' });
  }, []);

  useLayoutEffect(() => {
    const first = !shown.current;
    shown.current = true;
    reveal(first);
    if (first) document.fonts?.ready.then(() => reveal(true));
  }, [activeKey, reveal]);

  // Dragging the row. A click that ends a drag is swallowed, so the item under the
  // mouse is not chosen. Touch and pen scroll natively.
  const onPointerDown = e => {
    if (e.pointerType !== 'mouse' || e.button !== 0 || view.size >= 1) return;
    rowDrag.current = { x: e.clientX, left: rowRef.current.scrollLeft, id: e.pointerId, moved: false };
  };
  const onPointerMove = e => {
    const drag = rowDrag.current;
    if (!drag || drag.id !== e.pointerId) return;
    const dx = e.clientX - drag.x;
    if (!drag.moved) {
      if (Math.abs(dx) < 6) return; // still a click
      drag.moved = true;
      rowRef.current.setPointerCapture(e.pointerId);
      setDragging(true);
    }
    rowRef.current.scrollLeft = drag.left - dx;
  };
  const onPointerEnd = e => {
    const drag = rowDrag.current;
    if (!drag || drag.id !== e.pointerId) return;
    rowDrag.current = null;
    if (!drag.moved) return;
    setDragging(false);
    swallowClick.current = true;
    setTimeout(() => { swallowClick.current = false; }, 0);
  };
  const onClickCapture = e => {
    if (!swallowClick.current) return;
    swallowClick.current = false;
    e.preventDefault();
    e.stopPropagation();
  };

  // Dragging or clicking the bar. A click on the track moves the thumb's middle there.
  const onBarPointerDown = e => {
    if (e.button !== 0) return;
    const row = rowRef.current;
    const track = barRef.current.getBoundingClientRect();
    const thumbLeft = track.left + view.start * track.width;
    if (e.clientX < thumbLeft || e.clientX > thumbLeft + view.size * track.width) {
      row.scrollLeft = ((e.clientX - track.left) / track.width - view.size / 2) * row.scrollWidth;
    }
    barDrag.current = { x: e.clientX, left: row.scrollLeft, id: e.pointerId, scale: row.scrollWidth / track.width };
    barRef.current.setPointerCapture(e.pointerId);
    setDragging(true);
    e.preventDefault();
  };
  const onBarPointerMove = e => {
    const drag = barDrag.current;
    if (!drag || drag.id !== e.pointerId) return;
    rowRef.current.scrollLeft = drag.left + (e.clientX - drag.x) * drag.scale;
  };
  const onBarPointerEnd = e => {
    if (barDrag.current?.id !== e.pointerId) return;
    barDrag.current = null;
    setDragging(false);
  };

  const scrolls = view.size < 0.999;
  const edges = [
    scrolls && 'can-scroll',
    view.start > 0.001 && 'more-before',
    view.start + view.size < 0.999 && 'more-after',
  ].filter(Boolean).join(' ');

  return (
    <div className={dragging ? 'ap-drag is-dragging' : 'ap-drag'}>
      <Tag
        ref={rowRef}
        className={`ap-drag-row ${edges} ${className}`}
        onScroll={measure}
        onPointerDown={onPointerDown}
        onPointerMove={onPointerMove}
        onPointerUp={onPointerEnd}
        onPointerCancel={onPointerEnd}
        onClickCapture={onClickCapture}
        onDragStart={e => e.preventDefault()}
        {...rest}
      >
        {children}
      </Tag>
      {scrolls && (
        <div
          ref={barRef}
          className="ap-drag-bar"
          aria-hidden="true"
          onPointerDown={onBarPointerDown}
          onPointerMove={onBarPointerMove}
          onPointerUp={onBarPointerEnd}
          onPointerCancel={onBarPointerEnd}
        >
          <span className="ap-drag-thumb" style={{ left: `${view.start * 100}%`, width: `${view.size * 100}%` }} />
        </div>
      )}
    </div>
  );
}
