import { useEffect, useRef, useState } from "react";
import { streamChat, type ChatMessage } from "../api/client";

export type ChatStatus = "idle" | "streaming" | "error";

const MAX_HISTORY_MESSAGES = 19;

export type UseChatStream = {
  messages: ChatMessage[];
  status: ChatStatus;
  error: string;
  sendMessage: (content: string) => Promise<void>;
  stop: () => void;
  clear: () => void;
};

function isAbortError(error: unknown): boolean {
  return (
    typeof error === "object" &&
    error !== null &&
    "name" in error &&
    (error as { name?: string }).name === "AbortError"
  );
}

function appendToAssistant(
  messages: ChatMessage[],
  text: string
): ChatMessage[] {
  if (messages.length === 0) {
    return messages;
  }

  const last = messages[messages.length - 1];

  if (last.role !== "assistant") {
    return messages;
  }

  return [...messages.slice(0, -1), { ...last, content: last.content + text }];
}

function finalizeAssistant(
  messages: ChatMessage[],
  fallback: string
): ChatMessage[] {
  if (messages.length === 0) {
    return messages;
  }

  const last = messages[messages.length - 1];

  if (last.role !== "assistant" || last.content !== "") {
    return messages;
  }

  return [...messages.slice(0, -1), { ...last, content: fallback }];
}

function limitHistory(messages: ChatMessage[]): ChatMessage[] {
  const limited = messages.slice(-MAX_HISTORY_MESSAGES);

  return limited[0]?.role === "assistant" ? limited.slice(1) : limited;
}

export function useChatStream(): UseChatStream {
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [status, setStatus] = useState<ChatStatus>("idle");
  const [error, setError] = useState("");
  const controllerRef = useRef<AbortController | null>(null);

  useEffect(() => {
    return () => {
      controllerRef.current?.abort();
    };
  }, []);

  async function sendMessage(content: string): Promise<void> {
    const trimmed = content.trim();

    if (!trimmed || controllerRef.current) {
      return;
    }

    const conversation: ChatMessage[] = [
      ...messages,
      { role: "user", content: trimmed },
    ];
    const requestMessages = limitHistory(conversation);

    setMessages([...conversation, { role: "assistant", content: "" }]);
    setStatus("streaming");
    setError("");

    const controller = new AbortController();
    controllerRef.current = controller;

    try {
      await streamChat(requestMessages, {
        signal: controller.signal,
        onDelta: (text) => {
          setMessages((current) => appendToAssistant(current, text));
        },
      });

      setMessages((current) =>
        finalizeAssistant(current, "No response was received.")
      );
      setStatus("idle");
    } catch (streamError) {
      if (isAbortError(streamError)) {
        setMessages((current) =>
          finalizeAssistant(current, "Response stopped.")
        );
        setStatus("idle");
        return;
      }

      setMessages((current) =>
        finalizeAssistant(current, "No response was received.")
      );
      setStatus("error");
      setError(
        streamError instanceof Error
          ? streamError.message
          : "The AI assistant failed. Please try again."
      );
    } finally {
      if (controllerRef.current === controller) {
        controllerRef.current = null;
      }
    }
  }

  function stop(): void {
    controllerRef.current?.abort();
  }

  function clear(): void {
    controllerRef.current?.abort();
    controllerRef.current = null;
    setMessages([]);
    setStatus("idle");
    setError("");
  }

  return { messages, status, error, sendMessage, stop, clear };
}
