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

// The same day `months` calendar months later, kept inside the month (1월 31일 + 1달 = 2월 28일).
function addMonths(d, months) {
  const first = Date.UTC(d.getUTCFullYear(), d.getUTCMonth() + months, 1);
  const lastDay = new Date(Date.UTC(d.getUTCFullYear(), d.getUTCMonth() + months + 1, 0)).getUTCDate();
  return new Date(first + (Math.min(d.getUTCDate(), lastDay) - 1) * DAY_MS);
}

// Every point, daily, weekly or monthly, is the price of one day, never an average.
// Daily points are named from the viewer's today (내일, 3일 뒤). Weekly and monthly
// points are named from the base date, as the model counts them: 1주 뒤 is asOf + 7 days,
// 1달 뒤 the same day a month after asOf, and 28 days is 4주 뒤. When the base date is not
// today the name says so (12.9 기준 1주 뒤), so it does not clash with the daily names.
export function relativeName(period, iso, ctx) {
  const d = parse(iso);
  if (period === 'day') {
    const days = Math.round((d - parse(ctx.today)) / DAY_MS);
    if (days === 0) return '오늘';
    if (days === 1) return '내일';
    if (days === 2) return '모레';
    return days > 0 ? `${days}일 뒤` : `${-days}일 전`;
  }
  const name = horizonName(period, d, parse(ctx.asOf));
  return ctx.live ? name : `${ctx.baseShort} 기준 ${name}`;
}

// How far a weekly or monthly point is from the base date: 1주 뒤, 1달 뒤, else days.
function horizonName(period, d, base) {
  const days = Math.round((d - base) / DAY_MS);
  if (days <= 0) return days === 0 ? '기준일' : `${-days}일 전`;
  if (period === 'month') {
    const months = (d.getUTCFullYear() - base.getUTCFullYear()) * 12 + d.getUTCMonth() - base.getUTCMonth();
    if (months > 0 && addMonths(base, months).getTime() === d.getTime()) return `${months}달 뒤`;
  }
  return days % 7 === 0 ? `${days / 7}주 뒤` : `${days}일 뒤`;
}

export function axisName(iso) {
  const d = parse(iso);
  return `${d.getUTCMonth() + 1}.${d.getUTCDate()}`;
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
