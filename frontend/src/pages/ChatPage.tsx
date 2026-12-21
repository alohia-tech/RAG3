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
  const [connectionError, setConnectionError] = useState<string | null>(null);
  const [retrying, setRetrying] = useState(false);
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
    setConnectionError(null);
    const tempId = Math.random().toString();
    setMessages((prev) => [
      ...prev,
      { id: tempId, role: "user", content, created_at: new Date().toISOString() },
    ]);

    try {
      let fullResponse = "";
      let assistantMessageId = "";
      let timeout: NodeJS.Timeout;
      let isConnectionError = false;

      const timeoutPromise = new Promise((_, reject) => {
        timeout = setTimeout(() => {
          isConnectionError = true;
          reject(new Error("Connection timeout - Backend not responding. Please check if backend is running on port 8002."));
        }, 30000); // 30 second timeout
      });

      try {
        const streamPromise = (async () => {
          for await (const data of streamMessage(selectedThreadId, content)) {
            clearTimeout(timeout);
            timeout = setTimeout(() => {
              isConnectionError = true;
            }, 30000);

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
        })();

        await Promise.race([streamPromise, timeoutPromise]);
        clearTimeout(timeout);
      } catch (err) {
        clearTimeout(timeout);
        throw err;
      }

      await fetchMessages();
    } catch (error: unknown) {
      const errorMsg = error instanceof Error ? error.message : String(error);
      console.error("Failed to send message:", error);

      setConnectionError(errorMsg);

      setMessages((prev) => [
        ...prev,
        {
          id: "error-" + Date.now(),
          role: "assistant",
          content: `❌ Error: ${errorMsg}\n\nThis usually means:\n1. Backend is not running on port 8002\n2. Network connection lost\n3. Backend crashed or is unresponsive\n\nTry:\n- Run cleanup.bat to restart\n- Check if 'uvicorn app.main:app --port 8002' is running`,
          created_at: new Date().toISOString(),
        },
      ]);
    } finally {
      setStreaming(false);
    }
  }

  async function handleRetry() {
    setRetrying(true);
    try {
      const response = await fetch("http://localhost:8002/health");
      if (response.ok) {
        setConnectionError(null);
        // Refresh messages after backend comes back online
        await fetchMessages();
      }
    } catch {
      setConnectionError("Backend still not responding. Run cleanup.bat and try again.");
    } finally {
      setRetrying(false);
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

        {connectionError && (
          <div className="bg-red-50 border-l-4 border-red-500 p-4 mx-4 mt-4 rounded">
            <div className="flex items-start justify-between">
              <div>
                <p className="text-red-800 font-semibold">Connection Error</p>
                <p className="text-red-700 text-sm mt-1">{connectionError}</p>
              </div>
              <button
                onClick={handleRetry}
                disabled={retrying}
                className="ml-4 bg-red-600 hover:bg-red-700 disabled:bg-gray-400 text-white px-3 py-1 rounded text-sm font-medium transition"
              >
                {retrying ? "Checking..." : "Retry"}
              </button>
            </div>
          </div>
        )}

        {selectedThreadId ? (
          <>
            <MessageList messages={messages} streaming={streaming} />
            <div ref={messagesEndRef} />
            <MessageInput
              onSend={handleSendMessage}
              disabled={streaming || !!connectionError}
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
