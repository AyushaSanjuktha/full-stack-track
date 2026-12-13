import { useState, type ReactElement } from "react";
import { useChatStream } from "../hooks/useChatStream";
import "./ChatPanel.css";

function ChatPanel(): ReactElement {
  const { messages, status, error, sendMessage, stop, clear } = useChatStream();
  const [input, setInput] = useState("");
  const streaming = status === "streaming";
  const canSend = input.trim().length > 0 && !streaming;

  async function handleSubmit(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();

    if (!canSend) {
      return;
    }

    const content = input;
    setInput("");
    await sendMessage(content);
  }

  return (
    <section className="chat-panel" aria-label="AI support chat">
      <div className="chat-panel__toolbar">
        <p className="chat-panel__status" role="status">
          {streaming ? "Assistant is responding..." : "Ready"}
        </p>
        <button
          type="button"
          className="chat-panel__clear"
          onClick={clear}
          disabled={messages.length === 0 && !error}
        >
          Clear conversation
        </button>
      </div>

      <div
        className="chat-panel__messages"
        aria-live="polite"
        aria-atomic="false"
      >
        {messages.length === 0 && (
          <p className="chat-panel__empty">
            Ask about hardware, software, network, access, HR, facilities, or
            finance issues.
          </p>
        )}

        {messages.map((message, index) => {
          const isPlaceholder =
            streaming &&
            index === messages.length - 1 &&
            message.role === "assistant" &&
            message.content === "";

          return (
            <article
              key={`${message.role}-${index}`}
              className={`chat-message chat-message--${message.role}`}
            >
              <h2 className="chat-message__role">
                {message.role === "user" ? "You" : "Assistant"}
              </h2>
              <p className="chat-message__body">
                {isPlaceholder ? "..." : message.content}
              </p>
            </article>
          );
        })}
      </div>

      {error && (
        <p className="chat-panel__error" role="alert">
          {error}
        </p>
      )}

      <form className="chat-panel__form" onSubmit={handleSubmit}>
        <label htmlFor="chat-input">Message</label>
        <textarea
          id="chat-input"
          value={input}
          onChange={(event) => setInput(event.target.value)}
          maxLength={4000}
          rows={3}
          placeholder="How do I reset my VPN?"
          disabled={streaming}
          required
        />

        <div className="chat-panel__actions">
          <button type="submit" disabled={!canSend}>
            {streaming ? "Responding..." : "Send"}
          </button>

          {streaming && (
            <button
              type="button"
              className="chat-panel__stop"
              onClick={stop}
            >
              Stop
            </button>
          )}
        </div>
      </form>
    </section>
  );
}

export default ChatPanel;
