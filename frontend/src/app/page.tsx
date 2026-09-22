"use client";

import { useState } from "react";
import ReactMarkdown from "react-markdown";
import { useSession, signIn, signOut } from "next-auth/react";

interface Message {
  role: "user" | "assistant";
  content: string;
  sources?: string[];
}

export default function ChatPage() {
  const { data: session, status } = useSession();
  const [messages, setMessages] = useState<Message[]>([]);
  const [input, setInput] = useState("");
  const [isLoading, setIsLoading] = useState(false);
  const [activePdfUrl, setActivePdfUrl] = useState<string | null>(null);

  // Show a loading state while NextAuth checks the session
  if (status === "loading") {
    return <div className="flex h-screen items-center justify-center bg-gray-50 text-gray-600 font-medium">Verifying secure session...</div>;
  }

  // Show a login prompt if the user is not authenticated
  if (!session) {
    return (
      <div className="flex h-screen flex-col items-center justify-center bg-gray-50">
        <div className="max-w-md w-full bg-white p-8 rounded-xl shadow-md text-center border border-gray-200">
          <h1 className="text-2xl font-bold text-gray-800 mb-2">e-Gov AI Assistant</h1>
          <p className="text-gray-600 mb-8 text-sm">Secure access required. Please sign in to query official government documents.</p>
          <button 
            onClick={() => signIn()} 
            className="w-full bg-blue-600 hover:bg-blue-700 text-white font-semibold py-3 px-4 rounded-lg transition-colors"
          >
            Sign In to Continue
          </button>
        </div>
      </div>
    );
  }

  const handleSourceClick = (source: string) => {
    const match = source.match(/(.+?)\s*\(Page\s*(\d+)\)/);
    if (match) {
      const filename = match[1];
      const page = match[2];
      setActivePdfUrl(`http://localhost:8000/pdfs/${filename}#page=${page}`);
    }
  };

  const sendMessage = async () => {
    if (!input.trim()) return;

    const userMsg = input.trim();
    setInput("");
    setMessages((prev) => [...prev, { role: "user", content: userMsg }]);
    setIsLoading(true);

    try {
      const res = await fetch("http://localhost:8000/api/chat", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ query: userMsg }),
      });

      if (!res.ok) throw new Error("Failed to fetch response");

      const data = await res.json();
      setMessages((prev) => [
        ...prev,
        { role: "assistant", content: data.answer, sources: data.sources },
      ]);
    } catch (error) {
      setMessages((prev) => [
        ...prev,
        { role: "assistant", content: "Error connecting to the backend server." },
      ]);
    } finally {
      setIsLoading(false);
    }
  };

  return (
    <div className="flex h-screen bg-gray-50">
      {/* Left Panel: Chat Interface */}
      <div className={`flex flex-col ${activePdfUrl ? "w-1/2" : "w-full"} transition-all duration-300 border-r border-gray-200`}>
        <header className="bg-blue-600 text-white p-4 shadow-md flex justify-between items-center">
          <div className="flex items-center gap-3">
            <h1 className="text-xl font-bold">e-Gov AI Assistant</h1>
            <span className="bg-blue-800 text-xs px-2 py-1 rounded border border-blue-500">RAG Powered</span>
          </div>
          <div className="flex items-center gap-4 text-sm font-medium">
            <span className="hidden sm:inline-block text-blue-100">User: {session.user?.name}</span>
            <button 
              onClick={() => signOut()}
              className="bg-blue-700 hover:bg-blue-800 border border-blue-500 px-3 py-1.5 rounded transition-colors"
            >
              Sign Out
            </button>
          </div>
        </header>

        <div className="flex-1 overflow-y-auto p-6 space-y-6">
          {messages.map((msg, idx) => (
            <div key={idx} className={`flex ${msg.role === "user" ? "justify-end" : "justify-start"}`}>
              <div className={`max-w-[85%] p-4 rounded-xl shadow-sm ${msg.role === "user" ? "bg-blue-600 text-white" : "bg-white border border-gray-200 text-gray-800"}`}>
                <div className="prose prose-sm max-w-none text-inherit">
                  <ReactMarkdown>{msg.content}</ReactMarkdown>
                </div>
                
                {msg.sources && msg.sources.length > 0 && (
                  <div className="mt-4 pt-3 border-t border-gray-100 flex flex-wrap gap-2">
                    <span className="text-xs font-semibold text-gray-500 w-full mb-1">Sources (Click to view):</span>
                    {msg.sources.map((src, i) => (
                      <button
                        key={i}
                        onClick={() => handleSourceClick(src)}
                        className="text-xs bg-gray-100 hover:bg-blue-100 hover:text-blue-700 text-gray-600 px-3 py-1.5 rounded-full transition-colors font-medium border border-gray-200 cursor-pointer"
                      >
                        📄 {src}
                      </button>
                    ))}
                  </div>
                )}
              </div>
            </div>
          ))}
          {isLoading && (
            <div className="flex justify-start">
              <div className="bg-white border border-gray-200 text-gray-500 p-4 rounded-xl shadow-sm animate-pulse">
                Thinking...
              </div>
            </div>
          )}
        </div>

        <div className="p-4 bg-white border-t border-gray-200">
          <div className="flex gap-2">
            <input
              type="text"
              value={input}
              onChange={(e) => setInput(e.target.value)}
              onKeyDown={(e) => e.key === "Enter" && sendMessage()}
              placeholder="e.g., What are the eligibility criteria for the PM Kisan scheme?"
              className="flex-1 p-3 border border-gray-300 rounded-lg focus:outline-none focus:ring-2 focus:ring-blue-500 text-black"
            />
            <button
              onClick={sendMessage}
              disabled={isLoading}
              className="bg-blue-600 hover:bg-blue-700 text-white px-6 py-3 rounded-lg font-medium disabled:opacity-50 transition-colors"
            >
              Send
            </button>
          </div>
        </div>
      </div>

      {/* Right Panel: PDF Viewer */}
      {activePdfUrl && (
        <div className="w-1/2 h-full bg-gray-100 flex flex-col relative">
          <div className="bg-gray-800 text-gray-200 p-2 flex justify-between items-center text-sm shadow-md z-10">
            <span className="truncate pl-2">Document Viewer</span>
            <button 
              onClick={() => setActivePdfUrl(null)}
              className="hover:text-white hover:bg-gray-700 px-3 py-1 rounded transition-colors"
            >
              ✕ Close
            </button>
          </div>
          <iframe 
            src={activePdfUrl} 
            className="flex-1 w-full h-full border-none bg-white"
            title="PDF Document Viewer"
          />
        </div>
      )}
    </div>
  );
}