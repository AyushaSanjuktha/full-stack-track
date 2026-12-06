import { useId, type ChangeEvent, type ReactElement } from "react";
import "./TicketFilter.css";

export type TicketFilterValue =
  | "all"
  | "open"
  | "in_progress"
  | "resolved"
  | "closed";

export type TicketFilterProps = {
  value: TicketFilterValue;
  onChange: (value: TicketFilterValue) => void;
  name?: string;
};

const FILTERS: readonly { value: TicketFilterValue; label: string }[] = [
  { value: "all", label: "All" },
  { value: "open", label: "Open" },
  { value: "in_progress", label: "In Progress" },
  { value: "resolved", label: "Resolved" },
  { value: "closed", label: "Closed" },
];

function isTicketFilterValue(candidate: string): candidate is TicketFilterValue {
  return FILTERS.some((filter) => filter.value === candidate);
}

function TicketFilter({
  value,
  onChange,
  name,
}: TicketFilterProps): ReactElement {
  const generatedId = useId();
  const groupName = name ?? `ticket-filter-${generatedId}`;

  const handleChange = (event: ChangeEvent<HTMLInputElement>): void => {
    const next = event.target.value;
    if (isTicketFilterValue(next)) {
      onChange(next);
    }
  };

  return (
    <fieldset className="ticket-filter">
      <legend className="ticket-filter__legend">Filter by status</legend>
      <div className="ticket-filter__options">
        {FILTERS.map((filter) => {
          const inputId = `${groupName}-${filter.value}`;
          return (
            <label key={filter.value} className="ticket-filter__option" htmlFor={inputId}>
              <input
                id={inputId}
                type="radio"
                name={groupName}
                value={filter.value}
                checked={value === filter.value}
                onChange={handleChange}
              />
              <span>{filter.label}</span>
            </label>
          );
        })}
      </div>
    </fieldset>
  );
}

export default TicketFilter;
