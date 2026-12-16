const steps = [
  0.01, 0.025, 0.05, 0.075, 0.1, 0.125, 0.15, 0.2, 0.25, 0.5, 0.75, 1, 1.5, 2,
  3,
];

const descending = [...steps].reverse();

export function nextZoom(current: number, direction: 1 | -1) {
  const step =
    direction === 1
      ? steps.find((value) => value > current)
      : descending.find((value) => value < current);
  return step ?? current;
}

export function zoomLabel(scale: number) {
  return `${Number((scale * 100).toFixed(1))}%`;
}
