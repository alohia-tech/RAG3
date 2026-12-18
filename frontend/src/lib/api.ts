const API_URL = import.meta.env.VITE_API_URL;

function getToken() {
  return localStorage.getItem("token");
}

function getAuthHeader() {
  const token = getToken();
  return token ? { Authorization: `Bearer ${token}` } : {};
}

export async function listThreads() {
  const response = await fetch(`${API_URL}/api/threads`, {
    headers: getAuthHeader(),
  });

  if (!response.ok) throw new Error("Failed to fetch threads");
  return response.json();
}

export async function createThread(title?: string) {
  const response = await fetch(`${API_URL}/api/threads`, {
    method: "POST",
    headers: { "Content-Type": "application/json", ...getAuthHeader() },
    body: JSON.stringify({ title }),
  });

  if (!response.ok) throw new Error("Failed to create thread");
  return response.json();
}

export async function deleteThread(threadId: string) {
  const response = await fetch(`${API_URL}/api/threads/${threadId}`, {
    method: "DELETE",
    headers: getAuthHeader(),
  });

  if (!response.ok) throw new Error("Failed to delete thread");
  return response.json();
}

export async function getMessages(threadId: string) {
  const response = await fetch(`${API_URL}/api/threads/${threadId}/messages`, {
    headers: getAuthHeader(),
  });

  if (!response.ok) throw new Error("Failed to fetch messages");
  return response.json();
}

export async function sendMessage(threadId: string, content: string) {
  const response = await fetch(
    `${API_URL}/api/threads/${threadId}/messages`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json", ...getAuthHeader() },
      body: JSON.stringify({ content }),
    }
  );

  if (!response.ok) throw new Error("Failed to send message");
  return response;
}

export async function* streamMessage(threadId: string, content: string) {
  const response = await sendMessage(threadId, content);

  if (!response.body) throw new Error("No response body");

  const reader = response.body.getReader();
  const decoder = new TextDecoder();

  while (true) {
    const { done, value } = await reader.read();
    if (done) break;

    const chunk = decoder.decode(value);
    const lines = chunk.split("\n");

    for (const line of lines) {
      if (line.startsWith("data: ")) {
        try {
          const data = JSON.parse(line.slice(6));
          yield data;
        } catch (e) {
          // Skip invalid JSON
        }
      }
    }
  }
}
