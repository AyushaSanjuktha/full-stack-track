import type { ReactElement } from "react";
import "./SlaBadge.css";

function SlaBadge(): ReactElement {
  return (
    <span className="sla-badge" role="status" aria-label="Overdue ticket">
      Overdue
    </span>
  );
}

export default SlaBadge;
