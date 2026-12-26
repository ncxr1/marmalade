// SPDX-License-Identifier: AGPL-3.0-or-later
import { useEffect, useState } from "react";

import { getHardware } from "./api";
import type { Everything, HardwareReading } from "./api";
import { gigabytes } from "./format";
import { Icon } from "./icons";

const EVERY = 2000; // ms between readings, while the page is in view

/** What is in use now, read again every couple of seconds. */
function useReading() {
  const [reading, setReading] = useState<HardwareReading | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  useEffect(() => {
    let current = true;
    let timer = 0;
    const read = async () => {
      if (!document.hidden) {
        try {
          const found = await getHardware();
          if (!current) return;
          setReading(found);
          setProblem(null);
        } catch (error) {
          if (current) setProblem((error as Error).message);
        }
      }
      if (current) timer = window.setTimeout(() => void read(), EVERY);
    };
    void read();
    return () => {
      current = false;
      window.clearTimeout(timer);
    };
  }, []);
  return { reading, problem };
}

/** One meter. `engine` is the part of `used` that the model engine holds. */
function Meter({
  title,
  text,
  exact,
  used,
  total,
  engine = 0,
}: {
  title: string;
  text: string;
  exact?: string;
  used: number;
  total: number;
  engine?: number;
}) {
  const own = Math.min(engine, used);
  const width = (part: number) => ({ width: `${(100 * part) / total}%` });
  return (
    <div className="setting stacked">
      <div className="setting-text">
        <h3>{title}</h3>
        <p data-tip={exact}>{text}</p>
      </div>
      <div className="usage" role="meter" aria-label={title} aria-valuemin={0} aria-valuemax={total} aria-valuenow={used}>
        {own > 0 && <i className="engine" style={width(own)} />}
        <i style={width(used - own)} />
      </div>
      {own > 0 && (
        <div className="meter-keys">
          <span className="meter-key">Model engine {gigabytes(engine)}</span>
          <span className="meter-key rest">Everything else {gigabytes(used - own)}</span>
        </div>
      )}
    </div>
  );
}

function Note({ title, text, warning }: { title: string; text: string; warning?: boolean }) {
  return (
    <div className="setting">
      <div className="setting-text">
        <h3>{title}</h3>
        {warning ? (
          <p className="setting-note warning">
            <Icon name="warning" size={14} />
            <span>{text}</span>
          </p>
        ) : (
          <p>{text}</p>
        )}
      </div>
    </div>
  );
}

type Amount = { used: number; free: number; total: number };
const inUse = (a: Amount) => `${gigabytes(a.used)} of ${gigabytes(a.total)} in use, ${gigabytes(a.free)} free`;
const inMib = (a: Amount) => `${a.used} MiB of ${a.total} MiB in use, ${a.free} MiB free`;

export function Hardware({ all }: { all: Everything }) {
  const { reading, problem } = useReading();
  if (!reading) return <p className={problem ? "problem" : "dim"}>{problem ?? "Reading…"}</p>;
  const { ram, cards, running, engine_ram, away } = reading;
  // The same check that stops a model from loading, shown before it is tried.
  const plan = all.settings.engine_source === "managed" ? all.plan : null;
  const onCards = cards.reduce((sum, card) => sum + card.engine, 0);
  return (
    <>
      {problem && <p className="problem">{problem}</p>}
      {ram && (
        <Meter
          title="Memory"
          text={inUse(ram)}
          exact={inMib(ram)}
          used={ram.used}
          total={ram.total}
          engine={engine_ram}
        />
      )}
      {cards.map((card, n) => (
        <div key={n}>
          <Meter
            title="Graphics memory"
            text={`${inUse(card)}, on the ${card.name}`}
            exact={inMib(card)}
            used={card.used}
            total={card.total}
            engine={card.engine}
          />
          {card.load !== null && <Meter title="Graphics load" text={`${card.load}% busy`} used={card.load} total={100} />}
        </div>
      ))}
      {!cards.length && <Note title="Graphics card" text="Readings need an NVIDIA card, and none was found." />}
      <Note
        title="Model engine"
        text={
          away
            ? `Your model runs with ${away}, so it uses none of this computer's memory.`
            : running
              ? `Using ${gigabytes(engine_ram)} of memory${onCards ? ` and ${gigabytes(onCards)} of graphics memory` : ""}.`
              : "Not running."
        }
      />
      {plan && (
        <Note
          title="Loading your model"
          text={plan.fits ? plan.summary : (plan.problem ?? plan.summary)}
          warning={!plan.fits}
        />
      )}
    </>
  );
}
