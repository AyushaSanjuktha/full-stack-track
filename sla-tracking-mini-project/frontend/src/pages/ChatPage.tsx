import type { ReactElement } from "react";
import { Link } from "react-router-dom";
import ChatPanel from "../components/ChatPanel";
import "./ChatPage.css";

function ChatPage(): ReactElement {
  return (
    <div className="chat-page">
      <header className="chat-page__header">
        <h1>Ask AI Support</h1>
        <Link to="/">Back to tickets</Link>
      </header>

      <p className="chat-page__intro">
        Describe your issue and the assistant will suggest practical next
        steps. Messages are not saved after you leave this page.
      </p>

      <ChatPanel />
    </div>
  );
}

export default ChatPage;
