import { Routes, Route } from "react-router-dom";
import TicketListPage from "./pages/TicketListPage";
import CreateTicketPage from "./pages/CreateTicketPage";
import TicketDetailPage from "./pages/TicketDetailPage";

function App() {
  return (
    <Routes>
      <Route path="/" element={<TicketListPage />} />
      <Route path="/new" element={<CreateTicketPage />} />
      <Route path="/tickets/:id" element={<TicketDetailPage />} />
      <Route path="*" element={<h2>Page not found</h2>} />
    </Routes>
  );
}

export default App;