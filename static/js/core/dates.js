export const dateObj = (value) => new Date(`${value}T12:00:00`);

export function shiftDate(value, days) {
  const result = dateObj(value);
  result.setDate(result.getDate() + days);
  return `${result.getFullYear()}-${String(result.getMonth() + 1).padStart(2, '0')}-${String(result.getDate()).padStart(2, '0')}`;
}

export const apart = (start, end) => Math.round((dateObj(end) - dateObj(start)) / 86400000);
