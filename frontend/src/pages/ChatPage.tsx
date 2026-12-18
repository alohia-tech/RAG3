import { useEffect, useState, useRef } from "react";
import { useNavigate } from "react-router-dom";
import { useAuth, logout } from "../lib/auth";
import { getMessages, streamMessage } from "../lib/api";
import ThreadList from "../components/ThreadList";
import MessageList from "../components/MessageList";
import MessageInput from "../components/MessageInput";

interface Message {
  id: string;
  role: "user" | "assistant";
  content: string;
  created_at: string;
}

export default function ChatPage() {
  const navigate = useNavigate();
  const { user, token } = useAuth();
  const [selectedThreadId, setSelectedThreadId] = useState<string | null>(null);
  const [messages, setMessages] = useState<Message[]>([]);
  const [streaming, setStreaming] = useState(false);
  const [threadsRefresh, setThreadsRefresh] = useState(0);
  const messagesEndRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!token && !localStorage.getItem("token")) {
      navigate("/login");
    }
  }, [navigate]);

  useEffect(() => {
    if (selectedThreadId) {
      fetchMessages();
    }
  }, [selectedThreadId]);

  useEffect(() => {
    messagesEndRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages, streaming]);

  async function fetchMessages() {
    if (!selectedThreadId) return;

    try {
      const data = await getMessages(selectedThreadId);
      setMessages(data);
    } catch (error) {
      console.error("Failed to fetch messages:", error);
    }
  }

  async function handleSendMessage(content: string) {
    if (!selectedThreadId) return;

    setStreaming(true);
    const tempId = Math.random().toString();
    setMessages((prev) => [
      ...prev,
      { id: tempId, role: "user", content, created_at: new Date().toISOString() },
    ]);

    try {
      let fullResponse = "";
      let assistantMessageId = "";

      for await (const data of streamMessage(selectedThreadId, content)) {
        if (data.type === "token") {
          fullResponse += data.token;
          setMessages((prev) => {
            const lastMsg = prev[prev.length - 1];
            if (lastMsg?.role === "assistant" && lastMsg?.id === assistantMessageId) {
              return [
                ...prev.slice(0, -1),
                { ...lastMsg, content: fullResponse },
              ];
            } else {
              return [
                ...prev,
                {
                  id: assistantMessageId || "temp",
                  role: "assistant",
                  content: fullResponse,
                  created_at: new Date().toISOString(),
                },
              ];
            }
          });
        } else if (data.type === "done") {
          assistantMessageId = data.message_id;
        }
      }

      await fetchMessages();
    } catch (error) {
      console.error("Failed to send message:", error);
    } finally {
      setStreaming(false);
    }
  }

  function handleLogout() {
    logout();
    navigate("/login");
  }

  if (!token && !localStorage.getItem("token")) {
    return null;
  }

  return (
    <div className="flex h-screen bg-white">
      <ThreadList
        selectedThreadId={selectedThreadId}
        onSelectThread={setSelectedThreadId}
        onThreadsChange={() => setThreadsRefresh((prev) => prev + 1)}
      />

      <div className="flex-1 flex flex-col">
        <div className="bg-white border-b border-gray-300 px-6 py-4 flex justify-between items-center">
          <h1 className="text-2xl font-bold text-gray-900">RAG Chat</h1>
          <div className="flex items-center gap-4">
            <span className="text-gray-600 text-sm">{user?.email}</span>
            <button
              onClick={handleLogout}
              className="bg-red-500 hover:bg-red-600 text-white font-medium px-4 py-2 rounded-lg transition text-sm"
            >
              Logout
            </button>
          </div>
        </div>

        {selectedThreadId ? (
          <>
            <MessageList messages={messages} streaming={streaming} />
            <div ref={messagesEndRef} />
            <MessageInput
              onSend={handleSendMessage}
              disabled={streaming}
            />
          </>
        ) : (
          <div className="flex-1 flex items-center justify-center text-gray-500">
            <p>Select a thread to start chatting</p>
          </div>
        )}
      </div>
    </div>
  );
}
