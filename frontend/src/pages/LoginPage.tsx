import { useState } from "react";
import { useNavigate } from "react-router-dom";

export default function LoginPage() {
  const navigate = useNavigate();
  const [username, setUsername] = useState("");

  function handleStart(e: React.FormEvent) {
    e.preventDefault();
    if (!username.trim()) return;

    localStorage.setItem("token", "test-token-" + Date.now());
    localStorage.setItem("user", JSON.stringify({ id: "test-user", email: username }));
    navigate("/chat");
  }

  return (
    <div className="min-h-screen bg-gradient-to-br from-blue-500 to-purple-600 flex items-center justify-center p-4">
      <div className="bg-white rounded-lg shadow-xl p-8 w-full max-w-md">
        <h1 className="text-3xl font-bold mb-2 text-center text-gray-900">
          RAG Masterclass
        </h1>
        <p className="text-center text-gray-600 mb-8">
          Start chatting with Gemini
        </p>

        <form onSubmit={handleStart} className="space-y-4">
          <div>
            <label className="block text-sm font-medium text-gray-700 mb-1">
              Your Name
            </label>
            <input
              type="text"
              value={username}
              onChange={(e) => setUsername(e.target.value)}
              className="w-full px-4 py-2 border border-gray-300 rounded-lg focus:ring-2 focus:ring-blue-500 focus:border-transparent"
              placeholder="Enter your name"
              required
            />
          </div>

          <button
            type="submit"
            className="w-full bg-blue-500 hover:bg-blue-600 text-white font-medium py-2 rounded-lg transition"
          >
            Start Chat
          </button>
        </form>
      </div>
    </div>
  );
}
