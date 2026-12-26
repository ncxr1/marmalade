// SPDX-License-Identifier: AGPL-3.0-or-later
import { useState } from "react";

import type { Step, StepView } from "./api";
import { Chart } from "./charts";
import { DataTable } from "./DataTable";
import { label, siteOf } from "./format";
import { Icon } from "./icons";

// Lookups whose tables are for the assistant to work with.
const WORKING = new Set(["get_overview", "find_finance_data", "get_details"]);

// An answer with tables of its own, like a report. The looked-up ones would only repeat them.
const OWN_TABLE = /^\s*\|?[ :]*-{2,}[ :]*\|[ :|-]*$/m;

/** Results made to be looked at are shown with the answer. The rest stays inside its step. */
export function belongsWithAnswer(step: Step, answer: string): boolean {
  if (!step.ok || !step.view || WORKING.has(step.name)) return false;
  if (step.view.type === "table") {
    return step.view.rows.length > 1 && (step.name === "value_company" || !OWN_TABLE.test(answer));
  }
  return step.view.type === "chart";
}

export function View({ view }: { view: StepView }) {
  switch (view.type) {
    case "chart":
      return <ChartFigure view={view} />;
    case "table":
      return <DataTable view={view} />;
    case "calc":
      return <pre>{view.text}</pre>;
    case "links":
      return (
        <ul className="links">
          {view.items.map((item) => (
            <li key={item.url}>
              <a href={item.url} target="_blank" rel="noreferrer">
                {item.title}
              </a>
              <small>
                {siteOf(item.url)}
                {item.date && `, ${label(item.date)}`}
              </small>
            </li>
          ))}
        </ul>
      );
    case "code":
      return (
        <>
          <pre>{view.code}</pre>
          <pre>{view.output}</pre>
        </>
      );
  }
}

function ChartFigure({ view }: { view: Extract<StepView, { type: "chart" }> }) {
  const [table, setTable] = useState(false);
  if (table) {
    return (
      <div className="figure">
        <DataTable
          view={{
            type: "table",
            title: view.title,
            columns: ["", ...view.series.map((s) => s.name)],
            rows: view.labels.map((name, i) => [name, ...view.series.map((s) => s.values[i] ?? null)]),
            units: ["text", ...view.series.map(() => view.unit)],
          }}
        />
        <button type="button" className="text-button" onClick={() => setTable(false)}>
          Show as chart
        </button>
      </div>
    );
  }
  return (
    <figure className="figure">
      <figcaption>
        <span>{view.title}</span>
        <button type="button" className="text-button" onClick={() => setTable(true)}>
          Table
        </button>
      </figcaption>
      <Chart kind={view.chart} labels={view.labels} series={view.series} unit={view.unit} title={view.title} />
    </figure>
  );
}

function details(step: Step): string {
  const sql = step.args?.sql;
  return typeof sql === "string" ? sql : "";
}

function StepRow({ step, answer }: { step: Step; answer: string }) {
  const [open, setOpen] = useState(false);
  const running = step.ok === undefined;
  const shown = belongsWithAnswer(step, answer);
  return (
    <li className={running ? "running" : step.ok ? "" : "failed"}>
      <button type="button" disabled={running} aria-expanded={open} onClick={() => setOpen(!open)}>
        <Icon name={running ? "search" : step.ok ? "check" : "retry"} size={14} />
        <span>{step.label}</span>
        {!running && !step.ok && <em>{step.repeat ? "already done" : "tried again"}</em>}
      </button>
      {open && (
        <div className="step-details">
          {details(step) && <pre>{details(step)}</pre>}
          {step.ok && step.view && !shown ? (
            <View view={step.view} />
          ) : (
            // What is already shown with the answer isn't repeated here.
            !(details(step) && shown) && <pre>{step.result}</pre>
          )}
        </div>
      )}
    </li>
  );
}

/** What was looked up for an answer: one line, which opens to every step and its result. */
export function StepList({ steps, answer, live }: { steps: Step[]; answer: string; live?: boolean }) {
  const [open, setOpen] = useState(false);
  if (!steps.length) return null;
  const current = steps[steps.length - 1];
  if (live) {
    return (
      <ul className="steps" aria-live="polite">
        {steps.map((step) => (
          <StepRow key={step.id} step={step} answer={answer} />
        ))}
      </ul>
    );
  }
  const text = steps.length === 1 ? label(current.label) : `Looked at ${steps.length} things`;
  return (
    <div className="steps-summary">
      <button type="button" className="disclosure" aria-expanded={open} onClick={() => setOpen(!open)}>
        <span>{text}</span>
        <Icon name={open ? "down" : "right"} size={14} />
      </button>
      {open && (
        <ul className="steps">
          {steps.map((step) => (
            <StepRow key={step.id} step={step} answer={answer} />
          ))}
        </ul>
      )}
    </div>
  );
}
