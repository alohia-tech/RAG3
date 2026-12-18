import { useEffect, useState } from "react";
import { listThreads, createThread, deleteThread } from "../lib/api";

interface Thread {
  id: string;
  title: string;
  created_at: string;
}

interface ThreadListProps {
  selectedThreadId: string | null;
  onSelectThread: (id: string) => void;
  onThreadsChange: () => void;
}

export default function ThreadList({
  selectedThreadId,
  onSelectThread,
  onThreadsChange,
}: ThreadListProps) {
  const [threads, setThreads] = useState<Thread[]>([]);
  const [loading, setLoading] = useState(false);

  useEffect(() => {
    fetchThreads();
  }, [onThreadsChange]);

  async function fetchThreads() {
    setLoading(true);
    try {
      const data = await listThreads();
      setThreads(data);
    } catch (error) {
      console.error("Failed to fetch threads:", error);
    } finally {
      setLoading(false);
    }
  }

  async function handleNewThread() {
    try {
      const thread = await createThread();
      onSelectThread(thread.id);
      await fetchThreads();
    } catch (error) {
      console.error("Failed to create thread:", error);
    }
  }

  async function handleDeleteThread(id: string, e: React.MouseEvent) {
    e.stopPropagation();
    if (!confirm("Delete this thread?")) return;

    try {
      await deleteThread(id);
      await fetchThreads();
      if (selectedThreadId === id) {
        onSelectThread("");
      }
    } catch (error) {
      console.error("Failed to delete thread:", error);
    }
  }

  return (
    <div className="w-64 bg-gray-100 border-r border-gray-300 flex flex-col h-full">
      <div className="p-4 border-b border-gray-300">
        <button
          onClick={handleNewThread}
          className="w-full bg-blue-500 hover:bg-blue-600 text-white font-medium py-2 rounded-lg transition"
        >
          + New Thread
        </button>
      </div>

      <div className="flex-1 overflow-y-auto p-2">
        {loading ? (
          <div className="text-gray-500 text-sm p-4">Loading...</div>
        ) : threads.length === 0 ? (
          <div className="text-gray-500 text-sm p-4">No threads yet</div>
        ) : (
          threads.map((thread) => (
            <button
              key={thread.id}
              onClick={() => onSelectThread(thread.id)}
              className={`w-full text-left p-3 rounded-lg mb-2 transition flex items-center justify-between group ${
                selectedThreadId === thread.id
                  ? "bg-blue-500 text-white"
                  : "bg-white text-gray-900 hover:bg-gray-200"
              }`}
            >
              <span className="truncate text-sm">{thread.title}</span>
              <button
                onClick={(e) => handleDeleteThread(thread.id, e)}
                className="opacity-0 group-hover:opacity-100 text-red-500 hover:text-red-700 ml-2"
              >
                ✕
              </button>
            </button>
          ))
        )}
      </div>
    </div>
  );
}
