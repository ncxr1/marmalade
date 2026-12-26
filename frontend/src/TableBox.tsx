// SPDX-License-Identifier: AGPL-3.0-or-later
import { useLayoutEffect, useRef, useState } from "react";
import type { ReactNode } from "react";

/** Holds a table. When its columns don't all fit, each row is shown as a small block instead. */
export function TableBox({ children }: { children: ReactNode }) {
  const box = useRef<HTMLDivElement>(null);
  const needed = useRef(0);
  const [stacked, setStacked] = useState(false);
  useLayoutEffect(() => {
    const element = box.current;
    if (!element) return;
    const fit = () => {
      const { clientWidth, scrollWidth } = element;
      if (stacked) {
        if (clientWidth >= needed.current) setStacked(false);
      } else if (scrollWidth > clientWidth) {
        needed.current = scrollWidth;
        setStacked(true);
      }
    };
    fit();
    const observer = new ResizeObserver(fit);
    observer.observe(element);
    return () => observer.disconnect();
  });
  return (
    <div ref={box} className={`table-box ${stacked ? "stacked" : ""}`}>
      {children}
    </div>
  );
}
