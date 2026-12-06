import { useState } from "react";
import TicketList from "./components/TicketList";
import TicketForm from "./components/TicketForm";

function App() {
  const [refreshKey, setRefreshKey] = useState(0);

  return (
    <div>
      <h1>Ticket Management System</h1>

      <TicketForm onCreated={() => setRefreshKey(refreshKey + 1)} />

      <TicketList refreshKey={refreshKey} />
    </div>
  );
}

export default App;