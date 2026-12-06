import { number } from './marketData';

const WEEKDAYS = ['일', '월', '화', '수', '목', '금', '토'];
const DAY_MS = 86400000;
const parse = iso => new Date(iso.slice(0, 10) + 'T00:00:00Z');

export const PERIOD_UNITS = { day: '일', week: '주', month: '개월' };
export const int = value => number(Math.round(value));

// The viewer's calendar date, so "오늘" and "내일" follow their clock.
export function localToday(now = new Date()) {
  return new Date(now.getTime() - now.getTimezoneOffset() * 60000).toISOString().slice(0, 10);
}

// Wholesale markets close on Sundays and holidays, so the data's base date (asOf)
// is not always today. When it isn't, comparisons name the base date instead.
export function labelContext(asOf, today = localToday()) {
  const d = parse(asOf);
  const live = asOf === today;
  return {
    asOf,
    today,
    live,
    baseWord: live ? '오늘' : `${d.getUTCMonth() + 1}월 ${d.getUTCDate()}일`,
    baseShort: live ? '오늘' : `${d.getUTCMonth() + 1}.${d.getUTCDate()}`,
  };
}

export function dayName(iso) {
  const d = parse(iso);
  return `${d.getUTCMonth() + 1}월 ${d.getUTCDate()}일 (${WEEKDAYS[d.getUTCDay()]})`;
}

// A week point covers the 7 days that end on its date.
// A month point covers the calendar month its date falls in.
export function spanName(period, iso, ctx) {
  const d = parse(iso);
  if (period === 'day') return dayName(iso);
  if (period === 'week') {
    const start = new Date(d.getTime() - 6 * DAY_MS);
    const startMonth = start.getUTCMonth() + 1;
    const endMonth = d.getUTCMonth() + 1;
    return `${startMonth}월 ${start.getUTCDate()}일~${startMonth === endMonth ? '' : endMonth + '월 '}${d.getUTCDate()}일`;
  }
  const year = d.getUTCFullYear() !== parse(ctx.asOf).getUTCFullYear() ? `${d.getUTCFullYear()}년 ` : '';
  return `${year}${d.getUTCMonth() + 1}월`;
}

export function relativeName(period, iso, index, ctx) {
  if (period === 'week') return `${index + 1}주 차`;
  const today = parse(ctx.today);
  const d = parse(iso);
  if (period === 'day') {
    const days = Math.round((d - today) / DAY_MS);
    if (days === 0) return '오늘';
    if (days === 1) return '내일';
    if (days === 2) return '모레';
    return days > 0 ? `${days}일 뒤` : `${-days}일 전`;
  }
  const months = (d.getUTCFullYear() - today.getUTCFullYear()) * 12 + d.getUTCMonth() - today.getUTCMonth();
  if (months === 0) return '이번 달';
  if (months === 1) return '다음 달';
  return months > 0 ? `${months}달 뒤` : `${-months}달 전`;
}

export function axisName(period, iso) {
  const d = parse(iso);
  return period === 'month' ? `${d.getUTCMonth() + 1}월` : `${d.getUTCMonth() + 1}.${d.getUTCDate()}`;
}

// Compares two per-kg prices the way they are shown: rounded to the won first.
export function compare(value, base) {
  const diff = Math.round(value) - Math.round(base);
  const pct = (Math.abs(diff) / base * 100).toFixed(1);
  const mark = diff > 0 ? '▲ ' : diff < 0 ? '▼ ' : '';
  return {
    direction: diff > 0 ? 'up' : diff < 0 ? 'down' : 'flat',
    percent: `${mark}${pct}%`,
    amount: `${mark}${number(Math.abs(diff))}원 (${pct}%)`,
    verb: diff > 0 ? '올라요' : '내려요',
  };
}

export function dailyChange(change) {
  const mark = change > 0 ? '▲ ' : change < 0 ? '▼ ' : '';
  return {
    direction: change > 0 ? 'up' : change < 0 ? 'down' : 'flat',
    text: `${mark}${Math.abs(change).toFixed(1)}%`,
  };
}
