// SPDX-License-Identifier: AGPL-3.0-or-later
import { useLayoutEffect, useRef, useState } from "react";
import type { PointerEvent, ReactNode } from "react";

import type { Slice, Unit } from "./api";
import { axis, cell, label as nice, percent, shortDate } from "./format";
import { Icon } from "./icons";
import { useHidden } from "./privacy";
import { foldSeries, isTime, spaced, ticks } from "./scale";

export interface Series {
  name: string;
  values: number[];
}

interface Props {
  kind: "bar" | "line" | "stacked";
  labels: string[];
  series: Series[];
  unit: Unit;
  currency?: string;
  height?: number;
  title: string; // read out to screen readers
  partial?: boolean; // the last bar is a period that isn't over
  always?: boolean; // public amounts, such as a share price, which are never hidden
}

const LEFT = 52;
const RIGHT = 12;
const TOP = 10;
const BOTTOM = 24;
const color = (index: number) => `var(--series-${(index % 8) + 1})`;

function useWidth() {
  const ref = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(0);
  useLayoutEffect(() => {
    const box = ref.current;
    if (!box) return;
    const measure = () => setWidth(box.clientWidth);
    measure();
    const observer = new ResizeObserver(measure);
    observer.observe(box);
    return () => observer.disconnect();
  }, []);
  return [ref, width] as const;
}

/** A bar with a rounded end away from the baseline and a square one on it. */
function barPath(x: number, y: number, width: number, height: number, down: boolean, round: boolean) {
  const r = round ? Math.min(4, width / 2, height) : 0;
  return down
    ? `M${x},${y}h${width}v${height - r}q0,${r} ${-r},${r}h${-(width - 2 * r)}q${-r},0 ${-r},${-r}z`
    : `M${x},${y + height}v${-(height - r)}q0,${-r} ${r},${-r}h${width - 2 * r}q${r},0 ${r},${r}v${height - r}z`;
}

/** Bars lying down, so that long names have room. */
function NameBars({ kind, labels, series, low, high, show, title }: Pick<Props, "kind" | "labels" | "series" | "title"> & {
  low: number;
  high: number;
  show: (value: number) => string;
}) {
  const share = (value: number) => `${((100 * value) / (high - low || 1)).toFixed(2)}%`;
  return (
    <ul className="name-bars" aria-label={title}>
      {labels.map((name, i) => {
        const parts = series.map((s, n) => ({ name: s.name, n, value: s.values[i] ?? 0 }));
        return (
          <li key={i}>
            <span>{nice(name)}</span>
            {(kind === "stacked" ? [parts] : parts.map((part) => [part])).map((line, l) => {
              let [up, down] = [0, 0];
              return (
                <div key={l}>
                  <i>
                    {line.map(({ name: part, n, value }) => {
                      const from = value < 0 ? (down += value) : (up += value) - value;
                      return (
                        value !== 0 && (
                          <b
                            key={n}
                            data-tip={series.length > 1 ? `${part} ${show(value)}` : undefined}
                            style={{ left: share(from - low), width: share(Math.abs(value)), background: color(n) }}
                          />
                        )
                      );
                    })}
                  </i>
                  <em>{show(up + down)}</em>
                </div>
              );
            })}
          </li>
        );
      })}
    </ul>
  );
}

export function Chart({ kind, labels, series: given, unit, currency, height = 220, title, partial, always }: Props) {
  const [box, width] = useWidth();
  const [at, setAt] = useState<number | null>(null);
  const hidden = useHidden() && unit === "money" && !always;
  const series = foldSeries(given);
  const count = labels.length;

  const totals = labels.map((_, i) => ({
    up: series.reduce((sum, s) => sum + Math.max(0, s.values[i] ?? 0), 0),
    down: series.reduce((sum, s) => sum + Math.min(0, s.values[i] ?? 0), 0),
  }));
  const all = series.flatMap((s) => s.values);
  const range =
    kind === "stacked"
      ? [Math.min(0, ...totals.map((t) => t.down)), Math.max(0, ...totals.map((t) => t.up))]
      : kind === "bar"
        ? [Math.min(0, ...all), Math.max(0, ...all)]
        : [Math.min(...all), Math.max(...all)];
  const marks = ticks(range[0], range[1]);
  const low = marks[0];
  const high = marks[marks.length - 1];
  const most = Math.max(Math.abs(low), Math.abs(high));

  const inner = Math.max(0, width - LEFT - RIGHT);
  const plot = height - TOP - BOTTOM;
  const y = (value: number) => TOP + plot * (1 - (value - low) / (high - low || 1));
  const slot = inner / Math.max(1, count);
  const x = (index: number) =>
    kind === "line" ? LEFT + (count > 1 ? (inner * index) / (count - 1) : inner / 2) : LEFT + slot * (index + 0.5);

  const daily = /^\d{4}-\d{2}-\d{2}$/.test(labels[0] ?? "");
  const monthly = /^\d{4}-\d{2}$/.test(labels[0] ?? "");
  const short = (text: string) => {
    if (daily) return shortDate(text);
    const name = nice(text);
    if (monthly || /^[A-Z][a-z]{2} \d{4}$/.test(name)) return name.slice(0, 3);
    return name.length > 14 ? `${name.slice(0, 13)}…` : name;
  };
  const widest = Math.max(...labels.map((l) => short(l).length), 1) * 6.6 + 14;
  // The last label is moved left when its middle is too close to the edge, so its neighbour needs more room.
  const edge = kind === "line" ? width - RIGHT : width;
  const atEdge = kind === "line" || x(count - 1) + (widest - 14) / 2 > edge;
  // Dates can skip a few and still be read. Names can't.
  const lying = width > 0 && kind !== "line" && !isTime(labels) && spaced(count, inner, widest).length < count;

  function onMove(event: PointerEvent<SVGSVGElement>) {
    const position = event.clientX - event.currentTarget.getBoundingClientRect().left - LEFT;
    const index = kind === "line" ? Math.round((position / inner) * (count - 1)) : Math.floor(position / slot);
    setAt(Math.min(count - 1, Math.max(0, index)));
  }

  const drawn: ReactNode[] = [];
  if (width > 0 && kind === "line") {
    series.forEach((s, n) => {
      const points = s.values.map((v, i) => `${x(i).toFixed(1)},${y(v).toFixed(1)}`).join("L");
      if (series.length === 1) {
        const base = y(Math.max(low, Math.min(high, 0)));
        drawn.push(<path key={`a${n}`} d={`M${x(0)},${base}L${points}L${x(count - 1)},${base}Z`} fill={color(n)} opacity={0.1} />);
      }
      drawn.push(
        <path key={n} d={`M${points}`} fill="none" stroke={color(n)} strokeWidth={2} strokeLinejoin="round" strokeLinecap="round" />,
      );
    });
  } else if (width > 0) {
    const groups = kind === "bar" ? series.length : 1;
    const bar = Math.min(24, Math.max(2, (slot * 0.68 - 2 * (groups - 1)) / groups));
    labels.forEach((_, i) => {
      const dim = at !== null && at !== i;
      const faded = partial && i === count - 1;
      let up = 0;
      let down = 0;
      const present = series.map((s) => s.values[i] ?? 0);
      const lastUp = present.findLastIndex((v) => v > 0);
      const lastDown = present.findLastIndex((v) => v < 0);
      present.forEach((value, n) => {
        if (!value) return;
        const start = kind === "stacked" ? (value > 0 ? up : down) : 0;
        if (value > 0) up += value;
        else down += value;
        const top = Math.min(y(start), y(start + value));
        const gap = kind === "stacked" && start !== 0 ? 2 : 0;
        const tall = Math.max(0.5, Math.abs(y(start) - y(start + value)) - gap);
        const left = kind === "bar" ? x(i) - (bar * groups + 2 * (groups - 1)) / 2 + n * (bar + 2) : x(i) - bar / 2;
        const end = kind === "bar" || n === (value > 0 ? lastUp : lastDown);
        drawn.push(
          <path
            key={`${i}-${n}`}
            d={barPath(left, value < 0 ? top + gap : top, bar, tall, value < 0, end)}
            fill={color(n)}
            opacity={dim ? 0.45 : faded ? 0.6 : 1}
          />,
        );
      });
    });
  }

  const shown = at !== null && at < count ? at : null;
  const show = (value: number) => (hidden ? "••••" : cell(value, unit === "text" ? "number" : unit, currency));
  return (
    <div className="chart">
      {series.length > 1 && (
        <ul className="legend">
          {series.map((s, n) => (
            <li key={s.name}>
              <i style={{ background: color(n) }} />
              {s.name}
            </li>
          ))}
        </ul>
      )}
      <div className="chart-box" ref={box} style={lying ? undefined : { height }}>
        {lying && <NameBars {...{ kind, labels, series, show, title }} low={Math.min(0, low)} high={Math.max(0, high)} />}
        {width > 0 && count > 0 && !lying && (
          <svg
            width={width}
            height={height}
            role="img"
            aria-label={title}
            tabIndex={0}
            onPointerMove={onMove}
            onPointerLeave={() => setAt(null)}
            onBlur={() => setAt(null)}
            onKeyDown={(event) => {
              const move = { ArrowLeft: -1, ArrowRight: 1 }[event.key];
              if (move) setAt((now) => Math.min(count - 1, Math.max(0, (now ?? count) + move)));
            }}
          >
            {marks.map((mark) => (
              <g key={mark}>
                <line className={mark === 0 ? "base" : "grid"} x1={LEFT} x2={width - RIGHT} y1={y(mark)} y2={y(mark)} />
                <text className="tick" x={LEFT - 8} y={y(mark) + 4} textAnchor="end">
                  {hidden ? "•••" : axis(mark, unit, most, currency)}
                </text>
              </g>
            ))}
            {spaced(count, inner, widest)
              .filter((i) => i === count - 1 || !atEdge || x(i) + widest / 2 < edge - widest)
              .map((i) => (
                <text
                  key={i}
                  className="tick"
                  x={atEdge && i === count - 1 ? edge : x(i)}
                  y={height - 6}
                  textAnchor={atEdge && i === count - 1 ? "end" : kind === "line" && i === 0 ? "start" : "middle"}
                >
                  {short(labels[i])}
                </text>
              ))}
            {drawn}
            {shown !== null && kind === "line" && (
              <>
                <line className="cross" x1={x(shown)} x2={x(shown)} y1={TOP} y2={TOP + plot} />
                {series.map((s, n) => (
                  <circle key={s.name} cx={x(shown)} cy={y(s.values[shown])} r={4} fill={color(n)} className="dot" />
                ))}
              </>
            )}
          </svg>
        )}
        {shown !== null && !lying && (
          <div
            className="tooltip"
            style={x(shown) > width / 2 ? { right: width - x(shown) + 12 } : { left: x(shown) + 12 }}
          >
            <strong>
              {nice(labels[shown])}
              {partial && shown === count - 1 ? " so far" : ""}
            </strong>
            {series
              .map((s, n) => ({ ...s, n, value: s.values[shown] ?? 0 }))
              .filter((s) => kind !== "stacked" || s.value)
              .map((s) => (
                <span key={s.name}>
                  <i style={{ background: color(s.n) }} />
                  {series.length > 1 && <em>{s.name}</em>}
                  <b>{show(s.value)}</b>
                </span>
              ))}
            {kind === "stacked" && series.length > 1 && (
              <span className="sum">
                <em>Total</em>
                <b>{show(totals[shown].up + totals[shown].down)}</b>
              </span>
            )}
          </div>
        )}
      </div>
    </div>
  );
}

/** One whole split into parts, with the parts listed under it. */
export function Split({ slices, currency, title }: { slices: Slice[]; currency: string; title: string }) {
  const hidden = useHidden();
  const [open, setOpen] = useState<string | null>(null);
  const toggle = (name: string) => setOpen(open === name ? null : name);
  const amount = (value: number) => (hidden ? "••••" : cell(value, "money", currency));
  const parts =
    slices.length <= 8
      ? slices
      : [
          ...slices.slice(0, 7),
          slices.slice(7).reduce<Slice>(
            (sum, s) => ({
              name: "Other",
              value: sum.value + s.value,
              weight: sum.weight + s.weight,
              holdings: [...sum.holdings, ...s.holdings],
            }),
            { name: "Other", value: 0, weight: 0, holdings: [] },
          ),
        ];
  return (
    <div className="split">
      <div className="split-bar" role="img" aria-label={`${title}: ${parts.map((p) => `${p.name} ${percent(p.weight)}`).join(", ")}`}>
        {parts.map((part, n) => (
          <i
            key={part.name}
            data-tip={`${part.name} ${percent(part.weight)}`}
            style={{ flexGrow: part.weight, background: color(n) }}
            onClick={() => toggle(part.name)}
          />
        ))}
      </div>
      <ul>
        {parts.map((part, n) => (
          <li key={part.name}>
            <button type="button" aria-expanded={open === part.name} onClick={() => toggle(part.name)}>
              <i style={{ background: color(n) }} />
              <span>
                {part.name}
                <Icon name="down" size={14} />
              </span>
              <em>{amount(part.value)}</em>
              <b>{percent(part.weight)}</b>
            </button>
            {open === part.name && (
              <ul>
                {part.holdings.map((held, i) => (
                  <li key={`${held.label} ${i}`}>
                    <span data-tip={held.name || undefined}>
                      {held.label} <small>{held.name}</small>
                    </span>
                    <em>{amount(held.value)}</em>
                    <b>{percent(part.value ? (part.weight * held.value) / part.value : 0)}</b>
                  </li>
                ))}
              </ul>
            )}
          </li>
        ))}
      </ul>
    </div>
  );
}
