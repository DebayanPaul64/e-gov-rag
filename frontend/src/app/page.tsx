"use client";
import { useState } from "react";
import ReactMarkdown from "react-markdown";

export default function Home() {
  const [messages, setMessages] = useState<{ role: "user" | "assistant"; content: string }[]>([]);
  const [input, setInput] = useState("");
  const [loading, setLoading] = useState(false);

  const sendMessage = async () => {
    if (!input.trim()) return;

    const userMsg = input.trim();
    // Add user message to UI immediately
    setMessages((prev) => [...prev, { role: "user", content: userMsg }]);
    setInput("");
    setLoading(true);

    try {
      // POST query to the FastAPI backend
      const res = await fetch("http://localhost:8000/api/chat", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ query: userMsg }),
      });
      
      const data = await res.json();
      
      // Add Gemini's response to UI
      setMessages((prev) => [...prev, { role: "assistant", content: data.answer }]);
    } catch (error) {
      console.error(error);
      setMessages((prev) => [
        ...prev,
        { role: "assistant", content: "Error: Could not connect to the backend server. Ensure Uvicorn is running." },
      ]);
    } finally {
      setLoading(false);
    }
  };

  return (
    <main className="flex flex-col h-screen bg-gray-50 text-gray-900">
      <header className="bg-blue-700 text-white p-4 shadow-md flex justify-between items-center">
        <h1 className="text-xl font-bold">e-Gov AI Assistant</h1>
        <span className="text-sm bg-blue-800 px-3 py-1 rounded-full border border-blue-600">RAG Powered</span>
      </header>

      <div className="flex-1 overflow-y-auto p-4 space-y-6 max-w-5xl mx-auto w-full">
        {messages.length === 0 && (
          <div className="text-center text-gray-400 mt-20">
            <p className="text-lg">Welcome to the e-Gov RAG System.</p>
            <p className="text-sm mt-2">Ask a question about government schemes to begin.</p>
          </div>
        )}
        
        {messages.map((msg, i) => (
          <div key={i} className={`flex ${msg.role === "user" ? "justify-end" : "justify-start"}`}>
            <div
              className={`p-4 rounded-xl max-w-[85%] prose prose-sm sm:prose-base ${
                msg.role === "user"
                  ? "bg-blue-600 text-white rounded-br-none"
                  : "bg-white border border-gray-200 text-gray-800 shadow-sm rounded-bl-none"
              }`}
            >
              {/* react-markdown parses the formatting returned by Gemini */}
              <ReactMarkdown>{msg.content}</ReactMarkdown>
            </div>
          </div>
        ))}
        
        {loading && (
          <div className="flex justify-start">
            <div className="p-4 bg-white border border-gray-200 text-gray-500 rounded-xl rounded-bl-none shadow-sm flex gap-2 items-center">
              <span className="animate-pulse">●</span>
              <span className="animate-pulse delay-150">●</span>
              <span className="animate-pulse delay-300">●</span>
              <span className="ml-2 text-sm">Searching government database...</span>
            </div>
          </div>
        )}
      </div>

      <footer className="p-4 bg-white border-t border-gray-200">
        <div className="max-w-5xl mx-auto flex gap-3">
          <input
            type="text"
            className="flex-1 p-4 border border-gray-300 rounded-xl focus:outline-none focus:ring-2 focus:ring-blue-500 bg-gray-50"
            placeholder="e.g., What are the eligibility criteria for the PM Kisan scheme?"
            value={input}
            onChange={(e) => setInput(e.target.value)}
            onKeyDown={(e) => e.key === "Enter" && sendMessage()}
          />
          <button
            onClick={sendMessage}
            disabled={loading}
            className="bg-blue-700 text-white px-8 py-4 rounded-xl font-medium hover:bg-blue-800 transition-colors disabled:opacity-50 disabled:cursor-not-allowed"
          >
            Send
          </button>
        </div>
      </footer>
    </main>
  );
}