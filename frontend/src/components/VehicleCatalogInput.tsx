import { useEffect, useId, useMemo, useRef, useState, type KeyboardEvent } from "react";
import { ChevronDown } from "lucide-react";

import { useI18n } from "../i18n";

export function vehicleSearchKey(value: string) {
  return value.toLowerCase().normalize("NFD").replace(/\p{M}/gu, "").replaceAll("ı", "i").replace(/[^\p{L}\p{N}]/gu, "");
}

type Props = {
  label: string;
  placeholder: string;
  options: readonly string[];
  value: string;
  selected: string;
  disabled?: boolean;
  invalidMessage: string;
  onChange: (value: string) => void;
  onSelect: (value: string) => void;
};

export function VehicleCatalogInput({
  label, placeholder, options, value, selected, disabled, invalidMessage, onChange, onSelect,
}: Props) {
  const { t } = useI18n();
  const inputId = useId();
  const listId = `${inputId}-options`;
  const input = useRef<HTMLInputElement>(null);
  const list = useRef<HTMLUListElement>(null);
  const [open, setOpen] = useState(false);
  const [active, setActive] = useState(-1);
  const query = selected && value === selected ? "" : vehicleSearchKey(value);
  const matches = useMemo(() => {
    const prefixMatches: string[] = [];
    const otherMatches: string[] = [];
    for (const option of options) {
      const key = vehicleSearchKey(option);
      if (key.startsWith(query)) prefixMatches.push(option);
      else if (key.includes(query)) otherMatches.push(option);
    }
    return [...prefixMatches, ...otherMatches];
  }, [options, query]);
  const visible = open && !disabled;

  useEffect(() => {
    input.current?.setCustomValidity(value.trim() && !selected ? invalidMessage : "");
  }, [invalidMessage, selected, value]);

  useEffect(() => {
    const listbox = list.current;
    const option = listbox?.children[active] as HTMLElement | undefined;
    if (!visible || !listbox || !option) return;
    const above = option.offsetTop - listbox.scrollTop;
    const below = above + option.offsetHeight - listbox.clientHeight;
    if (above < 0) listbox.scrollTop += above;
    else if (below > 0) listbox.scrollTop += below;
  }, [active, matches, visible]);

  function choose(option: string) {
    input.current?.setCustomValidity("");
    onSelect(option);
    setOpen(false);
    setActive(-1);
  }

  function handleKey(event: KeyboardEvent<HTMLInputElement>) {
    if (event.nativeEvent.isComposing) return;
    if (event.key === "Escape" && open) {
      event.preventDefault();
      setOpen(false);
      setActive(-1);
    } else if (event.key === "ArrowDown" || event.key === "ArrowUp") {
      event.preventDefault();
      setOpen(true);
      if (matches.length) setActive((index) => {
        if (!open || index < 0) return event.key === "ArrowDown" ? 0 : matches.length - 1;
        const direction = event.key === "ArrowDown" ? 1 : -1;
        return (index + direction + matches.length) % matches.length;
      });
    } else if (event.key === "Enter" && open && matches[active]) {
      event.preventDefault();
      choose(matches[active]);
    }
  }

  return <div className="vehicle-catalog-field">
    <label htmlFor={inputId}>{label}</label>
    <div className="vehicle-catalog-control">
      <input
        ref={input} id={inputId} role="combobox" aria-autocomplete="list" aria-expanded={visible}
        aria-controls={visible ? listId : undefined}
        aria-activedescendant={visible && matches[active] ? `${listId}-${active}` : undefined}
        autoComplete="off" required disabled={disabled} maxLength={80}
        placeholder={placeholder} value={value}
        onFocus={() => setOpen(true)}
        onClick={() => setOpen(true)}
        onBlur={() => { setOpen(false); setActive(-1); }}
        onChange={(event) => {
          onChange(event.target.value);
          setOpen(true);
          setActive(0);
        }}
        onKeyDown={handleKey}
      />
      <ChevronDown size={16} aria-hidden="true" />
      {visible && <div className="vehicle-catalog-popup">
        <ul ref={list} id={listId} role="listbox" aria-label={label}>
          {matches.map((option, index) => <li
            key={option} id={`${listId}-${index}`} role="option" aria-selected={index === active}
            onPointerDown={(event) => event.preventDefault()}
            onClick={() => choose(option)}
          >{option}</li>)}
        </ul>
        {matches.length === 0 && <p role="status">{t("vehicles.catalogNoMatch")}</p>}
      </div>}
    </div>
  </div>;
}
