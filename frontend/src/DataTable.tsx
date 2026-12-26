// SPDX-License-Identifier: AGPL-3.0-or-later
import { useState } from "react";

import type { Cell, TableView } from "./api";
import { HIDDEN, cell, download, label, sentence, toCsv } from "./format";
import { useHidden } from "./privacy";
import { TableBox } from "./TableBox";
import { IconButton, SearchBox } from "./ui";

const FEW = 8;

export function sortRows(rows: Cell[][], column: number, down: boolean): Cell[][] {
  return [...rows].sort((a, b) => {
    const [x, y] = [a[column], b[column]];
    if (x === null || y === null) return x === y ? 0 : x === null ? 1 : -1; // blanks go last
    const order = typeof x === "number" && typeof y === "number" ? x - y : String(x).localeCompare(String(y));
    return down ? -order : order;
  });
}

/** A table that can be sorted, searched and saved as a CSV file. */
export function DataTable({ view }: { view: TableView }) {
  const [sort, setSort] = useState<{ column: number; down: boolean } | null>(null);
  const [search, setSearch] = useState("");
  const [all, setAll] = useState(false);
  const hidden = useHidden();
  const { columns, units } = view;
  const wanted = search.trim().toLowerCase();
  const found = wanted
    ? view.rows.filter((row) => row.some((value) => String(value ?? "").toLowerCase().includes(wanted)))
    : view.rows;
  const rows = sort ? sortRows(found, sort.column, sort.down) : found;
  const shown = all ? rows : rows.slice(0, FEW);
  // Money and percentages are colored where a column has both gains and losses in it.
  const mixed = columns.map(
    (_, c) =>
      (units[c] === "money" || units[c] === "percent") &&
      view.rows.some((row) => Number(row[c]) > 0) &&
      view.rows.some((row) => Number(row[c]) < 0),
  );
  const names = columns.map((name) => sentence(label(name.replace(/_/g, " "))));
  const lead = units.findIndex((unit, c) => c > 0 && unit !== "text");
  const color = (value: Cell, c: number) =>
    !mixed[c] || !Number(value) || (hidden && units[c] === "money") ? "" : Number(value) > 0 ? " up" : " down";
  return (
    <figure className="data-table">
      <figcaption>
        <span>{view.title}</span>
        {view.rows.length > FEW && (
          <SearchBox label="Search this table" placeholder="Search" value={search} onChange={setSearch} />
        )}
        <IconButton
          icon="download"
          label="Save as CSV"
          size={16}
          onClick={() => download(view.title, toCsv(columns, rows))}
        />
      </figcaption>
      <TableBox>
        <table>
          <thead>
            <tr>
              {names.map((name, index) => (
                <th
                  key={index}
                  className={units[index] === "text" ? "" : "number"}
                  aria-sort={sort?.column === index ? (sort.down ? "descending" : "ascending") : undefined}
                >
                  <button
                    type="button"
                    onClick={() =>
                      setSort(
                        sort?.column === index
                          ? { column: index, down: !sort.down }
                          : { column: index, down: units[index] !== "text" },
                      )
                    }
                  >
                    {name}
                    {sort?.column === index && <span aria-hidden="true">{sort.down ? " ↓" : " ↑"}</span>}
                  </button>
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {shown.map((row, r) => (
              <tr key={r}>
                {row.map((value, c) => (
                  <td
                    key={c}
                    data-label={names[c]}
                    className={units[c] === "text" ? "" : `number${color(value, c)}${c === lead ? " lead" : ""}`}
                  >
                    {hidden && units[c] === "money" && value !== null
                      ? HIDDEN
                      : typeof value === "string"
                        ? label(value)
                        : cell(value, units[c])}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </TableBox>
      {rows.length > FEW && (
        <button type="button" className="text-button" onClick={() => setAll(!all)}>
          {all ? "Show less" : `Show all ${rows.length}`}
        </button>
      )}
    </figure>
  );
}
