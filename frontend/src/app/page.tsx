"use client";

import { useState, useEffect } from "react";
import ReactMarkdown from "react-markdown";
import { useSession, signIn, signOut } from "next-auth/react";

interface Message {
  role: "user" | "assistant";
  content: string;
  sources?: string[];
}

interface ConversationItem {
  id: number;
  title: string;
}

export default function ChatPage() {
  const { data: session, status } = useSession();
  const [messages, setMessages] = useState<Message[]>([]);
  const [input, setInput] = useState("");
  const [isLoading, setIsLoading] = useState(false);
  const [activePdfUrl, setActivePdfUrl] = useState<string | null>(null);
  
  const [conversationId, setConversationId] = useState<number | null>(null);
  const [conversations, setConversations] = useState<ConversationItem[]>([]);
  const [isSidebarOpen, setIsSidebarOpen] = useState(true);

  // States for renaming conversations
  const [editingConvId, setEditingConvId] = useState<number | null>(null);
  const [editingTitle, setEditingTitle] = useState<string>("");

  const [pdfWidth, setPdfWidth] = useState(550);
  const [isDragging, setIsDragging] = useState(false);
  const [isPdfFullScreen, setIsPdfFullScreen] = useState(false);
  
  const [windowWidth, setWindowWidth] = useState(1200);

  const fetchConversations = async () => {
    if (!session?.user?.email) return;
    try {
      const res = await fetch(`http://localhost:8000/api/conversations?user_email=${session.user.email}`);
      if (res.ok) {
        const data = await res.json();
        setConversations(data);
      }
    } catch (error) {
      console.error("Failed to fetch conversations", error);
    }
  };

  useEffect(() => {
    if (session?.user?.email) {
      fetchConversations();
    }
  }, [session]);

  useEffect(() => {
    setWindowWidth(window.innerWidth);
    const handleResize = () => setWindowWidth(window.innerWidth);
    window.addEventListener("resize", handleResize);
    return () => window.removeEventListener("resize", handleResize);
  }, []);

  useEffect(() => {
    const handleMouseMove = (e: MouseEvent) => {
      if (!isDragging) return;
      const newWidth = window.innerWidth - e.clientX;
      if (newWidth > 350 && newWidth < window.innerWidth - 300) {
        setPdfWidth(newWidth);
      }
    };

    const handleMouseUp = () => {
      setIsDragging(false);
      document.body.style.cursor = 'default';
    };

    if (isDragging) {
      window.addEventListener("mousemove", handleMouseMove);
      window.addEventListener("mouseup", handleMouseUp);
      document.body.style.cursor = 'col-resize';
    }

    return () => {
      window.removeEventListener("mousemove", handleMouseMove);
      window.removeEventListener("mouseup", handleMouseUp);
      document.body.style.cursor = 'default';
    };
  }, [isDragging]);

  const loadConversation = async (id: number) => {
    setConversationId(id);
    setActivePdfUrl(null);
    setIsPdfFullScreen(false);
    try {
      const res = await fetch(`http://localhost:8000/api/conversations/${id}/messages?user_email=${session?.user?.email}`);
      if (res.ok) {
        const data = await res.json();
        setMessages(data.map((m: any) => ({
          role: m.role,
          content: m.content,
          sources: m.sources ? m.sources.split(',') : undefined
        })));
      }
    } catch (error) {
      console.error("Failed to load messages", error);
    }
  };

  const createNewChat = () => {
    setConversationId(null);
    setMessages([]);
    setActivePdfUrl(null);
    setIsPdfFullScreen(false);
  };

  const deleteConversation = async (id: number, e: React.MouseEvent) => {
    e.stopPropagation();
    if (!session?.user?.email) return;
    
    if (!confirm("Are you sure you want to delete this chat?")) return;

    try {
      const res = await fetch(`http://localhost:8000/api/conversations/${id}?user_email=${session.user.email}`, {
        method: 'DELETE',
      });
      
      if (res.ok) {
        setConversations(prev => prev.filter(c => c.id !== id));
        if (conversationId === id) {
          createNewChat();
        }
      }
    } catch (error) {
      console.error("Failed to delete conversation", error);
    }
  };

  const startRenaming = (conv: ConversationItem, e: React.MouseEvent) => {
    e.stopPropagation();
    setEditingConvId(conv.id);
    setEditingTitle(conv.title);
  };

  const saveRename = async (id: number) => {
    if (!editingTitle.trim() || !session?.user?.email) {
      setEditingConvId(null);
      return;
    }

    try {
      const res = await fetch(`http://localhost:8000/api/conversations/${id}`, {
        method: 'PATCH',
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          title: editingTitle.trim(),
          user_email: session.user.email
        }),
      });

      if (res.ok) {
        setConversations(prev => prev.map(c => c.id === id ? { ...c, title: editingTitle.trim() } : c));
      }
    } catch (error) {
      console.error("Failed to rename conversation", error);
    } finally {
      setEditingConvId(null);
    }
  };

  if (status === "loading") {
    return <div className="flex h-screen items-center justify-center bg-gray-50 text-gray-600 font-medium">Verifying secure session...</div>;
  }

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

  const sendMessage = async () => {
    if (!input.trim()) return;

    const userMsg = input.trim();
    setInput("");
    
    setMessages((prev) => [...prev, { role: "user", content: userMsg }]);
    setMessages((prev) => [...prev, { role: "assistant", content: "", sources: [] }]);
    
    setIsLoading(true); 

    try {
      const res = await fetch("http://localhost:8000/api/chat", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ 
          query: userMsg,
          user_email: session.user?.email,
          conversation_id: conversationId
        }),
      });

      if (!res.ok) throw new Error("Failed to fetch stream");

      const reader = res.body?.getReader();
      const decoder = new TextDecoder("utf-8");
      let done = false;
      let currentConvId = conversationId;
      let buffer = "";

      while (!done && reader) {
        const { value, done: readerDone } = await reader.read();
        done = readerDone;
        
        if (value) {
          buffer += decoder.decode(value, { stream: true });
          const parts = buffer.split("\n\n");
          buffer = parts.pop() || "";
          
          for (const part of parts) {
            const line = part.trim();
            if (line.startsWith("data: ")) {
              try {
                const data = JSON.parse(line.slice(6));
                
                if (data.type === "metadata") {
                  if (!currentConvId && data.conversation_id) {
                    setConversationId(data.conversation_id);
                    currentConvId = data.conversation_id;
                    fetchConversations();
                  }
                } else if (data.type === "content") {
                  setMessages((prev) => {
                    const newMessages = [...prev];
                    const lastIndex = newMessages.length - 1;
                    newMessages[lastIndex] = {
                      ...newMessages[lastIndex],
                      content: newMessages[lastIndex].content + data.text
                    };
                    return newMessages;
                  });
                } else if (data.type === "sources") {
                  setMessages((prev) => {
                    const newMessages = [...prev];
                    const lastIndex = newMessages.length - 1;
                    newMessages[lastIndex] = {
                      ...newMessages[lastIndex],
                      sources: data.sources
                    };
                    return newMessages;
                  });
                }
              } catch (e) {
                console.error("Stream parse error", e);
              }
            }
          }
        }
      }
    } catch (error) {
      setMessages((prev) => {
        const newMessages = [...prev];
        const lastIndex = newMessages.length - 1;
        newMessages[lastIndex] = {
          ...newMessages[lastIndex],
          content: "Error connecting to the streaming server."
        };
        return newMessages;
      });
    } finally {
      setIsLoading(false);
    }
  };

  const sidebarW = isSidebarOpen && !isPdfFullScreen ? 256 : 0;
  const currentChatWidth = (activePdfUrl && !isPdfFullScreen) 
    ? windowWidth - sidebarW - pdfWidth 
    : windowWidth - sidebarW;
    
  const headerOpacity = Math.max(0, Math.min(1, (currentChatWidth - 250) / 300));

  return (
    <div className="flex h-screen bg-gray-50 overflow-hidden">
      {/* Sidebar */}
      <div 
        className={`bg-gray-900 text-white flex flex-col flex-shrink-0 transition-all duration-300 ease-in-out ${
          isSidebarOpen && !isPdfFullScreen ? "w-64" : "w-0"
        } overflow-hidden z-20`}
      >
        <div className="w-64 h-full flex flex-col">
          <div className="p-4 border-b border-gray-800">
            <button 
              onClick={createNewChat}
              className="w-full bg-blue-600 hover:bg-blue-700 text-white font-medium py-2 px-4 rounded transition-colors flex items-center justify-center gap-2"
            >
              <span>+</span> New Chat
            </button>
          </div>
          <div className="flex-1 overflow-y-auto p-3 space-y-1">
            <div className="text-xs font-semibold text-gray-500 uppercase tracking-wider mb-3 px-2 mt-2">Recent Chats</div>
            {conversations.map((conv) => (
              <div key={conv.id} className="group relative flex items-center">
                {editingConvId === conv.id ? (
                  <input
                    type="text"
                    value={editingTitle}
                    onChange={(e) => setEditingTitle(e.target.value)}
                    onBlur={() => saveRename(conv.id)}
                    onKeyDown={(e) => {
                      if (e.key === "Enter") saveRename(conv.id);
                      if (e.key === "Escape") setEditingConvId(null);
                    }}
                    autoFocus
                    className="w-full bg-gray-800 text-white text-sm px-3 py-2 rounded focus:outline-none focus:ring-1 focus:ring-blue-500"
                  />
                ) : (
                  <>
                    <button
                      onClick={() => loadConversation(conv.id)}
                      className={`w-full text-left px-3 py-2.5 pr-14 rounded text-sm truncate transition-colors ${
                        conversationId === conv.id ? "bg-gray-800 text-white" : "text-gray-400 hover:bg-gray-800 hover:text-gray-200"
                      }`}
                    >
                      💬 {conv.title}
                    </button>
                    <div className="absolute right-2 flex items-center gap-1 opacity-0 group-hover:opacity-100 transition-opacity">
                      <button
                        onClick={(e) => startRenaming(conv, e)}
                        className="text-gray-500 hover:text-blue-400 focus:outline-none p-1"
                        title="Rename Chat"
                      >
                        <svg className="w-3.5 h-3.5" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                          <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M15.232 5.232l3.536 3.536m-2.036-5.036a2.5 2.5 0 113.536 3.536L6.5 21.036H3v-3.572L16.732 3.732z" />
                        </svg>
                      </button>
                      <button
                        onClick={(e) => deleteConversation(conv.id, e)}
                        className="text-gray-500 hover:text-red-500 focus:outline-none p-1"
                        title="Delete Chat"
                      >
                        <svg className="w-3.5 h-3.5" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                          <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M19 7l-.867 12.142A2 2 0 0116.138 21H7.862a2 2 0 01-1.995-1.858L5 7m5 4v6m4-6v6m1-10V4a1 1 0 00-1-1h-4a1 1 0 00-1 1v3M4 7h16" />
                        </svg>
                      </button>
                    </div>
                  </>
                )}
              </div>
            ))}
            {conversations.length === 0 && (
              <div className="text-sm text-gray-500 px-2 italic">No previous chats.</div>
            )}
          </div>
        </div>
      </div>

      {/* Main Chat Interface */}
      <div className={`flex flex-col flex-1 transition-all duration-300 min-w-0 overflow-hidden ${isPdfFullScreen ? "hidden" : "flex"}`}>
        
        {/* Header */}
        <header className="bg-white text-gray-800 h-[72px] shadow-sm border-b border-gray-200 z-10 shrink-0 overflow-hidden relative">
          <div 
            className="absolute inset-0 flex justify-between items-center px-4 min-w-[500px]"
            style={{ 
              opacity: headerOpacity, 
              pointerEvents: headerOpacity < 0.1 ? 'none' : 'auto',
              transition: isDragging ? 'none' : 'opacity 0.2s ease-in-out'
            }}
          >
            <div className="flex items-center gap-3">
              <button 
                onClick={() => setIsSidebarOpen(!isSidebarOpen)}
                className="p-1 text-gray-500 hover:text-blue-700 transition-colors focus:outline-none"
                title="Toggle Sidebar"
              >
                <svg className="w-6 h-6" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                  <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M4 6h16M4 12h16M4 18h16" />
                </svg>
              </button>
              <h1 className="text-xl font-bold text-blue-700">e-Gov AI Assistant</h1>
              <span className="bg-blue-100 text-blue-800 text-xs px-2 py-1 rounded font-medium">RAG Powered</span>
            </div>
            <div className="flex items-center gap-4 text-sm font-medium">
              <span className="text-gray-500">User: {session.user?.name}</span>
              <button 
                onClick={() => signOut()}
                className="text-gray-600 hover:text-red-600 px-3 py-1.5 rounded transition-colors border border-gray-200 hover:border-red-200 hover:bg-red-50"
              >
                Sign Out
              </button>
            </div>
          </div>
        </header>

        <div className="flex-1 overflow-y-auto p-6 space-y-6">
          {messages.length === 0 && !isLoading && (
            <div className="h-full flex flex-col items-center justify-center text-gray-400 space-y-4">
              <span className="text-4xl">🏛️</span>
              <p>How can I assist you with government schemes today?</p>
            </div>
          )}
          {messages.map((msg, idx) => (
            <div key={idx} className={`flex ${msg.role === "user" ? "justify-end" : "justify-start"}`}>
              <div className={`max-w-[85%] p-4 rounded-xl shadow-sm ${msg.role === "user" ? "bg-blue-600 text-white" : "bg-white border border-gray-200 text-gray-800"}`}>
                
                <div className="prose prose-sm max-w-none text-inherit overflow-hidden min-h-[24px]">
                  {msg.role === "assistant" && msg.content === "" && isLoading ? (
                    <span className="animate-pulse text-gray-500 font-medium flex items-center gap-2">
                      <svg className="animate-spin h-4 w-4 text-gray-400" xmlns="http://www.w3.org/2000/svg" fill="none" viewBox="0 0 24 24">
                        <circle className="opacity-25" cx="12" cy="12" r="10" stroke="currentColor" strokeWidth="4"></circle>
                        <path className="opacity-75" fill="currentColor" d="M4 12a8 8 0 018-8V0C5.373 0 0 5.373 0 12h4zm2 5.291A7.962 7.962 0 014 12H0c0 3.042 1.135 5.824 3 7.938l3-2.647z"></path>
                      </svg>
                      Searching documents...
                    </span>
                  ) : (
                    <ReactMarkdown
                      components={{
                        a: ({ node, href, children, ...props }) => {
                          if (href && href.includes(".pdf")) {
                            return (
                              <button
                                onClick={(e) => {
                                  e.preventDefault();
                                  setActivePdfUrl(`http://localhost:8000/pdfs/${href}`);
                                  if (isPdfFullScreen) setIsPdfFullScreen(false);
                                }}
                                className="text-blue-600 hover:text-blue-800 font-semibold cursor-pointer underline decoration-blue-300 underline-offset-2 transition-colors inline"
                              >
                                {children}
                              </button>
                            );
                          }
                          return <a href={href} target="_blank" rel="noopener noreferrer" className="text-blue-600 underline" {...props}>{children}</a>;
                        }
                      }}
                    >
                      {msg.content}
                    </ReactMarkdown>
                  )}
                </div>
              </div>
            </div>
          ))}
        </div>

        <div className="p-4 bg-white border-t border-gray-200">
          <div className="flex gap-2">
            <input
              type="text"
              value={input}
              onChange={(e) => setInput(e.target.value)}
              onKeyDown={(e) => e.key === "Enter" && sendMessage()}
              placeholder="e.g., What is PM Kisan? / पीएम किसान क्या है? / পিএম কিষান কি?"
              className="flex-1 p-3 border border-gray-300 rounded-lg focus:outline-none focus:ring-2 focus:ring-blue-500 text-black bg-gray-50"
            />
            <button
              onClick={sendMessage}
              disabled={isLoading}
              className="bg-blue-600 hover:bg-blue-700 text-white px-6 py-3 rounded-lg font-medium disabled:opacity-50 transition-colors shrink-0"
            >
              Send
            </button>
          </div>
        </div>
      </div>

      {/* PDF Viewer Side Panel */}
      {activePdfUrl && (
        <>
          {/* Draggable Divider Handle */}
          {!isPdfFullScreen && (
            <div
              onMouseDown={(e) => { e.preventDefault(); setIsDragging(true); }}
              className={`w-1.5 cursor-col-resize z-20 transition-colors ${
                isDragging ? "bg-blue-500" : "bg-gray-300 hover:bg-blue-400"
              }`}
            />
          )}

          {/* Document Viewer */}
          <div 
            style={{ width: isPdfFullScreen ? "100%" : `${pdfWidth}px` }}
            className={`h-full flex flex-col relative shadow-2xl bg-gray-900 ${
              !isDragging ? "transition-all duration-300" : ""
            }`}
          >
            <div className="bg-gray-800 text-gray-200 p-3 flex justify-between items-center text-sm border-b border-gray-700 z-10 shrink-0">
              <span className="truncate pl-2 font-bold text-gray-100">Document Viewer</span>
              <div className="flex items-center gap-2 shrink-0">
                <button 
                  onClick={() => setIsPdfFullScreen(!isPdfFullScreen)}
                  className="bg-gray-700 hover:bg-gray-600 text-gray-200 px-3 py-1.5 rounded transition-colors text-xs font-semibold"
                >
                  {isPdfFullScreen ? "◨ Split View" : "⛶ Fullscreen"}
                </button>
                <button 
                  onClick={() => {
                    setActivePdfUrl(null);
                    setIsPdfFullScreen(false);
                  }}
                  className="bg-gray-700 hover:bg-red-600 text-gray-200 hover:text-white px-3 py-1.5 rounded transition-colors text-xs font-semibold"
                >
                  ✕ Close
                </button>
              </div>
            </div>
            <iframe 
              src={activePdfUrl} 
              className="flex-1 w-full h-full border-none bg-gray-100"
              title="PDF Document Viewer"
              style={{ pointerEvents: isDragging ? "none" : "auto" }}
            />
          </div>
        </>
      )}
    </div>
  );
}