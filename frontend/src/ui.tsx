// SPDX-License-Identifier: AGPL-3.0-or-later
import { useEffect, useEffectEvent, useId, useLayoutEffect, useRef, useState } from "react";
import type { ComponentProps, KeyboardEvent as KeyPress, ReactNode, RefObject } from "react";

import { shift, weeksOf } from "./calendar";
import { isoDay, longDate, monthName } from "./format";
import { Icon } from "./icons";
import type { IconName } from "./icons";

export function IconButton({
  icon,
  label,
  onClick,
  size,
  active,
  disabled,
  className = "",
}: {
  icon: IconName;
  label: string;
  onClick: () => void;
  size?: number;
  active?: boolean;
  disabled?: boolean;
  className?: string;
}) {
  return (
    <button
      type="button"
      className={`icon-button ${active ? "active" : ""} ${className}`}
      aria-label={label}
      data-tip={label}
      onClick={onClick}
      disabled={disabled}
    >
      <Icon name={icon} size={size} />
    </button>
  );
}

export function Switch({
  checked,
  label,
  disabled,
  onChange,
}: {
  checked: boolean;
  label: string;
  disabled?: boolean;
  onChange: (value: boolean) => void;
}) {
  return (
    <button
      type="button"
      role="switch"
      className="switch"
      aria-checked={checked}
      aria-label={label}
      disabled={disabled}
      onClick={() => onChange(!checked)}
    >
      <i />
    </button>
  );
}

export function Choice<T extends string>({
  value,
  options,
  label,
  onChange,
}: {
  value: T;
  options: readonly (readonly [T, string])[];
  label: string;
  onChange: (value: T) => void;
}) {
  return (
    <div className="choice" role="radiogroup" aria-label={label}>
      {options.map(([id, name]) => (
        <button key={id} type="button" role="radio" aria-checked={id === value} onClick={() => onChange(id)}>
          {name}
        </button>
      ))}
    </div>
  );
}

const EDGE = 8; // kept free around the window
const GAP = 4;
const TALLEST = 420;

/** A small panel next to what opened it. It lies on top of everything, so nothing cuts it off, and
 * closes on a click elsewhere or on Escape. */
function Popup({
  anchor,
  align = "left",
  fit = false,
  className = "",
  onClose,
  ...rest
}: {
  anchor: RefObject<HTMLElement | null>;
  align?: "left" | "right";
  fit?: boolean; // as wide as what is in it, not as what opened it
  onClose: (back: boolean) => void; // back: the keyboard goes back to what opened it
} & ComponentProps<"div">) {
  const ref = useRef<HTMLDivElement>(null);
  const close = useEffectEvent(onClose);
  useLayoutEffect(() => {
    const [box, from] = [ref.current, anchor.current];
    if (!box || !from) return;
    const place = () => {
      const at = from.getBoundingClientRect();
      const below = window.innerHeight - at.bottom - GAP - EDGE;
      const above = at.top - GAP - EDGE;
      const up = Math.min(box.scrollHeight, TALLEST) > below && above > below;
      if (!fit) box.style.minWidth = `${at.width}px`;
      box.style.maxHeight = `${Math.min(TALLEST, up ? above : below)}px`;
      const { offsetWidth: width, offsetHeight: height } = box;
      const left = align === "right" ? at.right - width : at.left;
      box.style.left = `${Math.max(EDGE, Math.min(left, window.innerWidth - width - EDGE))}px`;
      box.style.top = `${up ? at.top - GAP - height : at.bottom + GAP}px`;
    };
    box.showPopover();
    place();
    box.querySelector("input")?.focus();
    const outside = (event: Event) => {
      const target = event.target as Node;
      if (!box.contains(target) && !from.contains(target)) close(false);
    };
    const escape = (event: KeyboardEvent) => {
      if (event.key !== "Escape") return;
      event.preventDefault(); // a window underneath stays open
      event.stopPropagation();
      close(true);
    };
    const size = new ResizeObserver(place);
    size.observe(box);
    window.addEventListener("resize", place);
    document.addEventListener("scroll", place, true);
    document.addEventListener("pointerdown", outside);
    document.addEventListener("keydown", escape, true);
    return () => {
      size.disconnect();
      window.removeEventListener("resize", place);
      document.removeEventListener("scroll", place, true);
      document.removeEventListener("pointerdown", outside);
      document.removeEventListener("keydown", escape, true);
    };
  }, [anchor, align, fit]);
  return <div ref={ref} popover="manual" className={`popup ${className}`} {...rest} />;
}

/** A button that opens a small menu. */
export function Menu({
  button,
  label,
  className = "",
  align,
  children,
}: {
  button: ReactNode;
  label: string;
  className?: string;
  align?: "left" | "right";
  children: (close: () => void) => ReactNode;
}) {
  const [open, setOpen] = useState(false);
  const opener = useRef<HTMLButtonElement>(null);
  return (
    <div className={`menu ${className}`}>
      <button
        ref={opener}
        type="button"
        className="menu-button"
        aria-haspopup="true"
        aria-expanded={open}
        aria-label={label}
        data-tip={label}
        onClick={() => setOpen(!open)}
      >
        {button}
      </button>
      {open && (
        <Popup
          anchor={opener}
          align={align}
          onClose={(back) => {
            setOpen(false);
            if (back) opener.current?.focus();
          }}
        >
          {children(() => setOpen(false))}
        </Popup>
      )}
    </div>
  );
}

export const MANY = 12; // past this a list gets a box to search it with

/** Which of the names have every word that was typed. */
export function matching<T>(items: readonly T[], name: (item: T) => string, typed: string): readonly T[] {
  const words = typed.toLowerCase().split(/\s+/).filter(Boolean);
  return words.length ? items.filter((item) => words.every((word) => name(item).toLowerCase().includes(word))) : items;
}

/** A list to choose one thing from. Arrow keys, Home, End, Enter and typing a name all work. */
export function Select<T extends string | number>({
  value,
  options,
  label,
  placeholder = "Choose…",
  className = "",
  onChange,
}: {
  value: T | null;
  options: readonly (readonly [T, string])[];
  label: string;
  placeholder?: string;
  className?: string;
  onChange: (value: T) => void;
}) {
  const [open, setOpen] = useState(false);
  const [search, setSearch] = useState("");
  const [at, setAt] = useState(0);
  const button = useRef<HTMLButtonElement>(null);
  const typed = useRef({ text: "", when: 0 });
  const id = useId();
  const many = options.length > MANY;
  const shown = matching(options, ([, name]) => name, search);
  const current = open && shown.length ? `${id}-${at}` : undefined;

  useEffect(() => {
    if (current) document.getElementById(current)?.scrollIntoView({ block: "nearest" });
  }, [current]);

  const show = () => {
    setSearch("");
    setAt(Math.max(0, options.findIndex(([one]) => one === value)));
    setOpen(true);
  };
  const pick = (option?: readonly [T, string]) => {
    if (!option) return;
    setOpen(false);
    button.current?.focus();
    if (option[0] !== value) onChange(option[0]);
  };
  const onKeyDown = (event: KeyPress) => {
    if (event.ctrlKey || event.metaKey || event.altKey) return;
    if (!open) {
      if (["ArrowDown", "ArrowUp", "Enter", " "].includes(event.key)) {
        event.preventDefault();
        show();
      }
      return;
    }
    const last = shown.length - 1;
    const steps: Record<string, number> = { ArrowDown: at + 1, ArrowUp: at - 1, PageDown: at + 8, PageUp: at - 8 };
    if (!many) Object.assign(steps, { Home: 0, End: last });
    if (event.key in steps) {
      event.preventDefault();
      setAt(Math.max(0, Math.min(last, steps[event.key])));
    } else if (event.key === "Enter" || (event.key === " " && !many)) {
      event.preventDefault();
      pick(shown[at]);
    } else if (event.key === "Tab") {
      setOpen(false);
    } else if (!many && event.key.length === 1) {
      const recent = event.timeStamp - typed.current.when < 800;
      const text = (recent ? typed.current.text : "") + event.key.toLowerCase();
      typed.current = { text, when: event.timeStamp };
      const found = shown.findIndex(([, name]) => name.toLowerCase().startsWith(text));
      if (found >= 0) setAt(found);
    }
  };
  return (
    <div className={`select ${className}`} onKeyDown={onKeyDown}>
      <button
        ref={button}
        type="button"
        role="combobox"
        aria-haspopup="listbox"
        aria-expanded={open}
        aria-controls={open ? id : undefined}
        aria-activedescendant={current}
        aria-label={label}
        onClick={() => (open ? setOpen(false) : show())}
      >
        <span>{options.find(([one]) => one === value)?.[1] ?? placeholder}</span>
        <Icon name="down" size={16} />
      </button>
      {open && (
        <Popup
          anchor={button}
          onClose={(back) => {
            setOpen(false);
            if (back) button.current?.focus();
          }}
          // Keeps the keyboard on the button, and a label around it from opening the list again.
          onMouseDown={(event) => event.target instanceof HTMLInputElement || event.preventDefault()}
          onClick={(event) => event.preventDefault()}
        >
          {many && (
            <input
              type="text"
              className="popup-search"
              value={search}
              placeholder="Search"
              aria-label={`Search ${label.toLowerCase()}`}
              aria-controls={id}
              aria-activedescendant={current}
              spellCheck={false}
              onChange={(event) => {
                setSearch(event.target.value);
                setAt(0);
              }}
            />
          )}
          <div role="listbox" id={id} aria-label={label}>
            {shown.map((option, n) => (
              <div
                key={option[0]}
                id={`${id}-${n}`}
                role="option"
                aria-selected={option[0] === value}
                className={`menu-item ${n === at ? "at" : ""}`}
                onPointerMove={() => n !== at && setAt(n)}
                onClick={() => pick(option)}
              >
                <span>{option[1]}</span>
                {option[0] === value && <Icon name="check" size={16} />}
              </div>
            ))}
          </div>
          {!shown.length && <p className="menu-note">Nothing matches.</p>}
        </Popup>
      )}
    </div>
  );
}

const WEEKDAYS = ["Su", "Mo", "Tu", "We", "Th", "Fr", "Sa"];
const ARROWS: Record<string, { days?: number; months?: number }> = {
  ArrowLeft: { days: -1 },
  ArrowRight: { days: 1 },
  ArrowUp: { days: -7 },
  ArrowDown: { days: 7 },
  PageUp: { months: -1 },
  PageDown: { months: 1 },
};

/** A day chosen from a calendar. Arrows move by day and week, Page Up and Down by month. */
export function DatePicker({
  value,
  label,
  empty,
  min,
  onChange,
}: {
  value: string; // YYYY-MM-DD, or "" for none
  label: string;
  empty: string; // what having no day chosen is called
  min: string; // the first day that can be chosen
  onChange: (value: string) => void;
}) {
  const [open, setOpen] = useState(false);
  const [at, setAt] = useState(min); // the day the keyboard is on, and so the month shown
  const button = useRef<HTMLButtonElement>(null);
  const days = useRef<HTMLDivElement>(null);
  const follow = useRef(false); // whether the keyboard goes to that day

  useEffect(() => {
    if (open && follow.current) days.current?.querySelector<HTMLElement>('[tabindex="0"]')?.focus();
  }, [open, at]);

  const move = (to: string, focus: boolean) => {
    follow.current = focus;
    setAt(to < min ? min : to);
  };
  const pick = (day: string) => {
    onChange(day);
    setOpen(false);
    button.current?.focus();
  };
  const shown = value ? longDate(value) : empty;
  const today = isoDay(new Date());
  return (
    <div className="select">
      <button
        ref={button}
        type="button"
        aria-haspopup="dialog"
        aria-expanded={open}
        aria-label={`${label}: ${shown}`}
        onClick={() => {
          if (!open) move(value || min, true);
          setOpen(!open);
        }}
      >
        <span>{shown}</span>
        <Icon name="calendar" size={16} />
      </button>
      {open && (
        <Popup
          anchor={button}
          className="calendar"
          fit
          role="dialog"
          aria-label={label}
          onClose={(back) => {
            setOpen(false);
            if (back) button.current?.focus();
          }}
          // Keeps a label around it from opening or closing it again.
          onClick={(event) => event.preventDefault()}
        >
          <header>
            <IconButton
              icon="left"
              label="Previous month"
              disabled={at.slice(0, 7) <= min.slice(0, 7)}
              onClick={() => move(shift(at, { months: -1 }), false)}
            />
            <strong aria-live="polite">{monthName(at, "long")}</strong>
            <IconButton icon="right" label="Next month" onClick={() => move(shift(at, { months: 1 }), false)} />
          </header>
          <div className="weekdays" aria-hidden="true">
            {WEEKDAYS.map((name) => (
              <span key={name}>{name}</span>
            ))}
          </div>
          <div
            className="days"
            ref={days}
            onKeyDown={(event) => {
              if (!(event.key in ARROWS)) return;
              event.preventDefault();
              move(shift(at, ARROWS[event.key]), true);
            }}
          >
            {weeksOf(at).map((day) => (
              <button
                key={day}
                type="button"
                className={day.slice(0, 7) === at.slice(0, 7) ? "" : "other"}
                tabIndex={day === at ? 0 : -1}
                aria-label={longDate(day)}
                aria-pressed={day === value}
                aria-current={day === today ? "date" : undefined}
                disabled={day < min}
                onClick={() => pick(day)}
              >
                {Number(day.slice(8))}
              </button>
            ))}
          </div>
          <button type="button" className="menu-item" onClick={() => pick("")}>
            {empty}
          </button>
        </Popup>
      )}
    </div>
  );
}

export function SearchBox({
  value,
  label,
  placeholder = label,
  onChange,
}: {
  value: string;
  label: string;
  placeholder?: string;
  onChange: (value: string) => void;
}) {
  const field = useRef<HTMLInputElement>(null);
  return (
    <span className="search-box">
      <input
        ref={field}
        type="text"
        role="searchbox"
        value={value}
        placeholder={placeholder}
        aria-label={label}
        onChange={(event) => onChange(event.target.value)}
      />
      {value && (
        <IconButton
          icon="close"
          label="Clear"
          size={14}
          onClick={() => {
            onChange("");
            field.current?.focus();
          }}
        />
      )}
    </span>
  );
}

const TIP_WAIT = 450;
const isCut = (element: Element) =>
  [element, ...element.querySelectorAll("*")].some((one) => one.scrollWidth > one.clientWidth + 1);

/** The labels that show when the pointer rests on something, or the keyboard reaches it. One of
 * these serves everything on the page that has a `data-tip`. */
export function Tips() {
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const box = ref.current;
    if (!box) return;
    let over: HTMLElement | null = null;
    let timer = 0;
    const find = (event: Event) =>
      event.target instanceof Element ? event.target.closest<HTMLElement>("[data-tip]") : null;
    const hide = () => {
      clearTimeout(timer);
      if (box.matches(":popover-open")) box.hidePopover();
    };
    const show = (from: HTMLElement) => {
      const text = from.dataset.tip;
      // A name that can be read in full needs no label saying it again.
      if (!text || !from.isConnected || (from.textContent.trim() === text && !isCut(from))) return;
      box.textContent = text;
      box.showPopover();
      const at = from.getBoundingClientRect();
      const { offsetWidth: width, offsetHeight: height } = box;
      const left = at.left + (at.width - width) / 2;
      const top = at.bottom + 6 + height > window.innerHeight - EDGE ? at.top - 6 - height : at.bottom + 6;
      box.style.left = `${Math.max(EDGE, Math.min(left, window.innerWidth - width - EDGE))}px`;
      box.style.top = `${top}px`;
    };
    const enter = (event: PointerEvent) => {
      const from = event.pointerType === "touch" ? null : find(event);
      if (from === over) return;
      hide();
      over = from;
      if (from) timer = window.setTimeout(() => show(from), TIP_WAIT);
    };
    const focus = (event: FocusEvent) => {
      hide();
      const from = find(event);
      if (from?.matches(":focus-visible")) show(from);
    };
    const leave = () => {
      hide();
      over = null;
    };
    document.addEventListener("pointerover", enter);
    document.addEventListener("focusin", focus);
    document.addEventListener("focusout", hide);
    document.addEventListener("pointerdown", hide, true);
    document.addEventListener("keydown", hide, true);
    document.addEventListener("scroll", hide, true);
    document.documentElement.addEventListener("pointerleave", leave);
    return () => {
      hide();
      document.removeEventListener("pointerover", enter);
      document.removeEventListener("focusin", focus);
      document.removeEventListener("focusout", hide);
      document.removeEventListener("pointerdown", hide, true);
      document.removeEventListener("keydown", hide, true);
      document.removeEventListener("scroll", hide, true);
      document.documentElement.removeEventListener("pointerleave", leave);
    };
  }, []);
  return <div ref={ref} popover="manual" className="tip" aria-hidden="true" />;
}

/** A window over the page, using the browser's own dialog for focus and Escape. */
export function Dialog({
  title,
  className = "",
  onClose,
  children,
}: {
  title: string;
  className?: string;
  onClose: () => void;
  children: ReactNode;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const dialog = ref.current;
    if (!dialog || dialog.open) return;
    dialog.showModal();
    // The browser starts on the first thing it can. That shouldn't be the button that closes it.
    if (document.activeElement?.classList.contains("icon-button")) dialog.focus();
  }, []);
  return (
    <dialog
      ref={ref}
      tabIndex={-1}
      className={`dialog ${className}`}
      aria-label={title}
      onClose={onClose}
      onPointerDown={(event) => {
        if (event.target === event.currentTarget) onClose();
      }}
    >
      {children}
    </dialog>
  );
}

export function Confirm({
  title,
  text,
  action,
  onConfirm,
  onClose,
}: {
  title: string;
  text: string;
  action: string;
  onConfirm: () => void;
  onClose: () => void;
}) {
  return (
    <Dialog title={title} className="confirm" onClose={onClose}>
      <h2>{title}</h2>
      <p>{text}</p>
      <footer>
        <button type="button" className="button" onClick={onClose}>
          Cancel
        </button>
        <button
          type="button"
          className="button danger"
          onClick={() => {
            onConfirm();
            onClose();
          }}
        >
          {action}
        </button>
      </footer>
    </Dialog>
  );
}
