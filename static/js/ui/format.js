import { dateObj } from '../core/dates.js';
import { isPresent } from '../core/numbers.js';
const paths = {
  grid: '<rect x="3" y="3" width="7" height="7" rx="1.5"/><rect x="14" y="3" width="7" height="7" rx="1.5"/><rect x="3" y="14" width="7" height="7" rx="1.5"/><rect x="14" y="14" width="7" height="7" rx="1.5"/>',
  calendar:
    '<rect x="3" y="5" width="18" height="16" rx="3"/><path d="M16 3v4M8 3v4M3 11h18M8 15h2m4 0h2m-8 3h2"/>',
  chart: '<path d="M4 3v17h17M8 14l4-5 4 3 5-7"/>',
  settings:
    '<path d="m9 3-.7 2.3-2 .9L4 5.7 2.5 8.3 4.2 10v2L2.5 14 4 16.6l2.3-.5 2 .9L9 20h6l.7-3 2-.9 2.3.5 1.5-2.6-1.7-2v-2l1.7-1.7L20 5.7l-2.3.5-2-.9L15 3z"/><circle cx="12" cy="11.5" r="3"/>',
  lock: '<rect x="5" y="10" width="14" height="11" rx="2"/><path d="M8 10V7a4 4 0 0 1 8 0v3M12 14v3"/>',
  plus: '<path d="M12 5v14M5 12h14"/>',
  weight:
    '<rect x="4" y="4" width="16" height="17" rx="4"/><path d="M8 8a6 6 0 0 1 8 0l-2 5h-4zM12 7v3"/>',
  flame: '<path d="M13 3c1 5-5 6-3 10 1-2 3-2 3-4 4 3 6 5 6 8a7 7 0 0 1-14 0c0-5 6-6 8-14Z"/>',
  arrow: '<path d="M5 12h14m-5-5 5 5-5 5"/>',
  down: '<path d="M5 7l5 5 4-4 5 9M14 17h5v-5"/>',
  up: '<path d="m5 17 5-5 4 4 5-9m-5 0h5v5"/>',
  target:
    '<circle cx="12" cy="12" r="9"/><circle cx="12" cy="12" r="5"/><circle cx="12" cy="12" r="1"/>',
  spark: '<path d="m12 3 2.5 6.5L21 12l-6.5 2.5L12 21l-2.5-6.5L3 12l6.5-2.5zM20 3v4m-2-2h4"/>',
  edit: '<path d="m15 5 4 4M4 20l5-1 12-12a2.8 2.8 0 0 0-4-4L5 15z"/>',
  trash: '<path d="M3 6h18M9 6V3h6v3M5 6l1 15h12l1-15M10 10v7m4-7v7"/>',
  check: '<path d="m5 12 4 4L19 6"/>',
  close: '<path d="m6 6 12 12M6 18 18 6"/>',
  chevron: '<path d="m9 5 7 7-7 7"/>',
  back: '<path d="m15 5-7 7 7 7"/>',
  download: '<path d="M12 3v12m-5-5 5 5 5-5M4 16v5h16v-5"/>',
  upload: '<path d="M12 15V3m-5 5 5-5 5 5M4 16v5h16v-5"/>',
  info: '<circle cx="12" cy="12" r="9"/><path d="M12 11v6m0-10v1"/>',
  steps:
    '<path d="M8 3c-3 1-4 6-3 9 .8 2 4 1 4-1L9 5c0-1 0-2-1-2Zm-3 13c-2 3 2 6 4 3l1-2ZM16 5c3 1 4 6 3 9-.8 2-4 1-4-1l0-6c0-1 0-2 1-2Zm3 13c2 3-2 6-4 3l-1-2Z"/>',
  activity: '<path d="M3 12h4l3-8 4 16 3-8h4"/>',
  leaf: '<path d="M20 3c0 12-3 17-10 17a7 7 0 0 1-6-7C4 5 14 6 20 3ZM4 21l11-10"/>',
  clock: '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>',
  archive: '<path d="M4 8v12h16V8M3 3h18v5H3zM9 12h6"/>',
};

export const icon = (name, extra = '') =>
  `<svg class="icon ${extra}" viewBox="0 0 24 24" aria-hidden="true">${paths[name] || paths.info}</svg>`;

export const esc = (value) =>
  String(value ?? '').replace(
    /[&<>"']/g,
    (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c],
  );

// A long chart formats every measurement on each edit. Reuse the locale formatters.
const numberFormats = new Map();
export function fmt(value, digits = 0) {
  if (value == null) return 'No data';
  if (!numberFormats.has(digits))
    numberFormats.set(
      digits,
      new Intl.NumberFormat('en-GB', {
        minimumFractionDigits: digits,
        maximumFractionDigits: digits,
      }),
    );
  return numberFormats.get(digits).format(Number(value));
}

export const dateText = (value, options = { day: 'numeric', month: 'short' }) =>
  dateObj(value).toLocaleDateString('en-GB', options);

export const dayCount = (value) => `${value} ${value === 1 ? 'day' : 'days'}`;

export const isManualCalories = (row) =>
  row?.calories_source === 'manual' || isPresent(row?.calorie_override);
