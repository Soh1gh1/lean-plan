export const isPresent = (value) => value !== null && value !== undefined;

export function sum(values) {
  let total = 0;
  let correction = 0;
  for (const value of values) {
    const next = total + value;
    correction += Math.abs(total) >= Math.abs(value) ? total - next + value : value - next + total;
    total = next;
  }
  return total + correction;
}

export const average = (values) => (values.length ? sum(values) / values.length : null);

function roundWithTolerance(value, magnitude) {
  if (!isPresent(value)) return null;
  const scaled = Math.abs(value) * 1000;
  const tolerance = 4 * Number.EPSILON * Math.max(1, scaled, magnitude * 1000);
  return (Math.sign(value) * Math.floor(scaled + 0.5 + tolerance)) / 1000 || 0;
}

export function round(value) {
  return roundWithTolerance(value, 0);
}

export function roundDifference(left, right) {
  if (!isPresent(left) || !isPresent(right)) return null;
  // Subtraction can retain floating-point noise from the larger operands.
  return roundWithTolerance(left - right, Math.max(Math.abs(left), Math.abs(right)));
}

export function freezeTree(value) {
  if (value && typeof value === 'object' && !Object.isFrozen(value)) {
    Object.values(value).forEach(freezeTree);
    Object.freeze(value);
  }
  return value;
}
