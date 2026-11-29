"use client";

import { useState, useEffect, useRef } from "react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import { useSession, signIn, signOut } from "next-auth/react";
import dynamic from 'next/dynamic';
import 'react-pdf/dist/Page/AnnotationLayer.css';
import 'react-pdf/dist/Page/TextLayer.css';

// Dynamically load Document and Page with SSR disabled to prevent "Iterator is not defined" server errors
const Document = dynamic(() => import('react-pdf').then(mod => mod.Document), { ssr: false });
const Page = dynamic(() => import('react-pdf').then(mod => mod.Page), { ssr: false });

// Initialize the PDF worker strictly on the client side
if (typeof window !== "undefined") {
  import('react-pdf').then(({ pdfjs }) => {
    pdfjs.GlobalWorkerOptions.workerSrc = `//unpkg.com/pdfjs-dist@${pdfjs.version}/build/pdf.worker.min.mjs`;
  });
}

interface Message {
  role: "user" | "assistant";
  content: string;
  sources?: string[];
}

interface ConversationItem {
  id: number;
  title: string;
}

function deduplicateHierarchicalCitations(content: string): string {
  let cleaned = content.replace(/^\s*---+\s*\n+/, '').replace(/\\\[/g, '[').replace(/\\\]/g, ']').replace(/\]\(([^)\s]+),\s*\[/g, ']($1), [').replace(/\)([।.,;:])/g, ') $1');
  const numberedHeadings = cleaned.match(/^(?:#{1,4}\s+|\*\*)\d+\.\s+/gm);
  if (numberedHeadings && numberedHeadings.length === 1) {
    cleaned = cleaned.replace(/^(#{1,4}\s+|\*\*)1\.\s+/m, '$1');
  }
  const lines = cleaned.split('\n');
  let headingCitations = new Set<string>();
  const linkRegex = /\[([^\]]+?\(Page\s*[\d\-]+\))\]\(([^)]+)\)/g;

  const processed = lines.map((line) => {
    const trimmed = line.trim();
    if (/^#{1,4}\s+/.test(trimmed)) {
      headingCitations = new Set<string>();
      let match;
      while ((match = linkRegex.exec(line)) !== null) {
        headingCitations.add(match[0]);
      }
      return line;
    }
    if (headingCitations.size > 0) {
      let updated = line.replace(linkRegex, (fullMatch) => {
        return headingCitations.has(fullMatch) ? '' : fullMatch;
      });
      updated = updated.replace(/\s+([.,;:])/g, '$1').replace(/,\s*([.,;:])/g, '$1').replace(/\s{2,}/g, ' ');
      return updated;
    }
    return line;
  });

  let inSubList = false;
  return processed.map((line) => {
    const trimmed = line.trim();
    if (/^#{1,4}\s+/.test(trimmed) || trimmed === '' || /^---+$/.test(trimmed)) {
      inSubList = false;
      return line;
    }
    if (/^[\*\-]\s+\*\*[^*]+:\*\*\s*$/.test(trimmed)) {
      inSubList = true;
      return line;
    }
    if (inSubList && /^[\*\-]\s+/.test(trimmed) && !/^[\*\-]\s+\*\*[^*]+:\*\*/.test(trimmed)) {
      return '  ' + trimmed;
    }
    inSubList = false;
    return line;
  }).join('\n');
}

export default function ChatPage() {
  const { data: session, status } = useSession();
  const [messages, setMessages] = useState<Message[]>([]);
  const [input, setInput] = useState("");
  const [isLoading, setIsLoading] = useState(false);
  
  const [activePdfUrl, setActivePdfUrl] = useState<string | null>(null);
  const [pdfPage, setPdfPage] = useState<number>(1);
  const [numPages, setNumPages] = useState<number | null>(null);
  const [pdfError, setPdfError] = useState<string | null>(null);
  
  const [conversationId, setConversationId] = useState<number | null>(null);
  const conversationIdRef = useRef<number | null>(null);

  const [conversations, setConversations] = useState<ConversationItem[]>([]);
  const [isSidebarOpen, setIsSidebarOpen] = useState(false);

  const [editingConvId, setEditingConvId] = useState<number | null>(null);
  const [editingTitle, setEditingTitle] = useState<string>("");

  const [chatToDelete, setChatToDelete] = useState<number | null>(null);

  const [editingMsgIdx, setEditingMsgIdx] = useState<number | null>(null);
  const [editingMsgText, setEditingMsgText] = useState("");

  const [showLoginModal, setShowLoginModal] = useState(false);
  const [isRegisterMode, setIsRegisterMode] = useState(false);
  const [registerName, setRegisterName] = useState("");
  const [loginEmail, setLoginEmail] = useState("");
  const [loginPassword, setLoginPassword] = useState("");
  const [loginError, setLoginError] = useState("");
  const [isLoggingIn, setIsLoggingIn] = useState(false);

  const [copiedIndex, setCopiedIndex] = useState<number | null>(null);

  const [pdfWidth, setPdfWidth] = useState(550);
  const [isDragging, setIsDragging] = useState(false);
  const [isPdfFullScreen, setIsPdfFullScreen] = useState(false);
  
  const [windowWidth, setWindowWidth] = useState(1200);
  const [uiLang, setUiLang] = useState<"en" | "hi" | "bn">("en");
  const [ragStatusIdx, setRagStatusIdx] = useState(0);

  const starterPool = [
    { text: "What is PM Kisan?", icon: "🌾" },
    { text: "पीएम किसान योजना क्या है?", icon: "🇮🇳" },
    { text: "পিএম কিষান যোজনা কী?", icon: "📜" },
    { text: "Schemes for teachers", icon: "🎓" },
    { text: "Eligibility for Ayushman Bharat", icon: "🩺" },
    { text: "Schemes for persons with disabilities", icon: "♿" },
    { text: "Incentives for cottage and rural industries", icon: "🏭" },
    { text: "Go Green Three Wheelers Scheme", icon: "🛺" },
    { text: "Sports schemes and scholarships", icon: "🏅" },
    { text: "आयुष्मान भारत योजना की पात्रता क्या है?", icon: "🏥" },
  ];

  const [starterChips, setStarterChips] = useState(starterPool.slice(0, 5));
  const [fadingChipIdx, setFadingChipIdx] = useState<number | null>(null);

  useEffect(() => {
    if (messages.length !== 0) return;
    let timeoutId: ReturnType<typeof setTimeout>;
    const interval = setInterval(() => {
      const slotIdx = Math.floor(Math.random() * 5);
      setFadingChipIdx(slotIdx);
      timeoutId = setTimeout(() => {
        setStarterChips((prev) => {
          const currentTexts = new Set(prev.map((c) => c.text));
          const available = starterPool.filter((c) => !currentTexts.has(c.text));
          if (available.length === 0) return prev;
          const replacement = available[Math.floor(Math.random() * available.length)];
          const next = [...prev];
          next[slotIdx] = replacement;
          return next;
        });
        setFadingChipIdx(null);
      }, 300);
    }, 3500);
    return () => {
      clearInterval(interval);
      if (timeoutId) clearTimeout(timeoutId);
    };
  }, [messages.length]);

  const ragStatuses = [
    "Searching official gazettes & scheme records...",
    "Verifying eligibility & benefits...",
    "Translating & formatting response..."
  ];

  useEffect(() => {
    if (!isLoading) {
      setRagStatusIdx(0);
      return;
    }
    const interval = setInterval(() => {
      setRagStatusIdx((prev) => (prev + 1) % 3);
    }, 1800);
    return () => clearInterval(interval);
  }, [isLoading]);

  const abortControllerRef = useRef<AbortController | null>(null);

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

  const onDocumentLoadSuccess = ({ numPages }: { numPages: number }) => {
    setNumPages(numPages);
  };

  // Enable smooth mouse wheel scrolling between pages
  const handlePdfWheelScroll = (e: React.WheelEvent) => {
    if (!numPages) return;
    if (e.deltaY > 30) {
      setPdfPage((prev) => Math.min(numPages, prev + 1));
    } else if (e.deltaY < -30) {
      setPdfPage((prev) => Math.max(1, prev - 1));
    }
  };

  const loadConversation = async (id: number) => {
    if (isLoading) stopGenerating();
    conversationIdRef.current = id;
    setConversationId(id);
    setActivePdfUrl(null);
    setIsPdfFullScreen(false);
    setEditingMsgIdx(null);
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
    if (isLoading) stopGenerating();
    conversationIdRef.current = null;
    setConversationId(null);
    setMessages([]);
    setActivePdfUrl(null);
    setIsPdfFullScreen(false);
    setEditingMsgIdx(null);
  };

  const confirmDelete = (id: number, e: React.MouseEvent) => {
    e.stopPropagation();
    setChatToDelete(id);
  };

  const executeDelete = async () => {
    if (!chatToDelete || !session?.user?.email) return;

    try {
      const res = await fetch(`http://localhost:8000/api/conversations/${chatToDelete}?user_email=${session.user.email}`, {
        method: 'DELETE',
      });
      
      if (res.ok) {
        setConversations(prev => prev.filter(c => c.id !== chatToDelete));
        if (conversationIdRef.current === chatToDelete) {
          createNewChat();
        }
      }
    } catch (error) {
      console.error("Failed to delete conversation", error);
    } finally {
      setChatToDelete(null);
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

  const handleLoginSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setIsLoggingIn(true);
    setLoginError("");

    try {
      if (isRegisterMode) {
        const regRes = await fetch("http://localhost:8000/api/auth/register", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            name: registerName,
            email: loginEmail,
            password: loginPassword,
          }),
        });
        if (!regRes.ok) {
          const errData = await regRes.json().catch(() => ({}));
          setLoginError(errData.detail || "Registration failed. Please try again.");
          setIsLoggingIn(false);
          return;
        }
      }

      const res = await signIn("credentials", {
        redirect: false,
        username: loginEmail,
        email: loginEmail,
        password: loginPassword,
      });

      if (res?.error) {
        setLoginError("Sign in failed. Check the details you provided are correct.");
      } else {
        setShowLoginModal(false);
        setIsRegisterMode(false);
        setRegisterName("");
      }
    } catch (error) {
      setLoginError("An unexpected error occurred. Please try again.");
    } finally {
      setIsLoggingIn(false);
    }
  };

  const handleCopy = async (content: string, idx: number) => {
    try {
      await navigator.clipboard.writeText(content);
      setCopiedIndex(idx);
      setTimeout(() => setCopiedIndex(null), 2000);
    } catch (err) {
      console.error("Failed to copy", err);
    }
  };

  const startEditing = (idx: number, content: string) => {
    setEditingMsgIdx(idx);
    setEditingMsgText(content);
  };

  const cancelEditing = () => {
    setEditingMsgIdx(null);
    setEditingMsgText("");
  };

  const stopGenerating = () => {
    if (abortControllerRef.current) {
      abortControllerRef.current.abort();
      abortControllerRef.current = null;
    }
  };

  const streamAnswer = async (queryText: string, aiMsgIndex: number) => {
    setIsLoading(true); 
    
    const controller = new AbortController();
    abortControllerRef.current = controller;

    try {
      const res = await fetch("http://localhost:8000/api/chat", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ 
          query: queryText,
          user_email: session?.user?.email,
          conversation_id: conversationIdRef.current 
        }),
        signal: controller.signal
      });

      if (!res.ok) throw new Error("Failed to fetch stream");

      const reader = res.body?.getReader();
      const decoder = new TextDecoder("utf-8");
      let done = false;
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
                  if (data.conversation_id) {
                    conversationIdRef.current = data.conversation_id;
                    setConversationId(data.conversation_id);
                    fetchConversations();
                  }
                } else if (data.type === "content") {
                  setMessages((prev) => {
                    const newMessages = [...prev];
                    if (newMessages[aiMsgIndex]) {
                      newMessages[aiMsgIndex] = {
                        ...newMessages[aiMsgIndex],
                        content: newMessages[aiMsgIndex].content + data.text
                      };
                    }
                    return newMessages;
                  });
                } else if (data.type === "sources") {
                  setMessages((prev) => {
                    const newMessages = [...prev];
                    if (newMessages[aiMsgIndex]) {
                      newMessages[aiMsgIndex] = {
                        ...newMessages[aiMsgIndex],
                        sources: data.sources
                      };
                    }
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
    } catch (error: any) {
      if (error.name === 'AbortError') {
        console.log("Generation stopped by user");
      } else {
        setMessages((prev) => {
          const newMessages = [...prev];
          if (newMessages[aiMsgIndex]) {
            newMessages[aiMsgIndex] = {
              ...newMessages[aiMsgIndex],
              content: "Error connecting to the streaming server. Please try again."
            };
          }
          return newMessages;
        });
      }
    } finally {
      setIsLoading(false);
      abortControllerRef.current = null;
    }
  };

  const handleTryAgain = (aiIdx: number) => {
    const prevMsg = messages[aiIdx - 1];
    if (prevMsg && prevMsg.role === "user") {
      setMessages(prev => {
        const next = [...prev];
        next[aiIdx] = { role: "assistant", content: "", sources: [] };
        return next;
      });
      streamAnswer(prevMsg.content, aiIdx);
    }
  };

  const submitEdit = (userIdx: number) => {
    if (!editingMsgText.trim()) return;
    const newText = editingMsgText.trim();
    setEditingMsgIdx(null);
    
    const newAiIdx = userIdx + 1;
    setMessages(prev => {
      const next = prev.slice(0, userIdx); 
      next.push({ role: "user", content: newText }); 
      next.push({ role: "assistant", content: "", sources: [] });
      return next;
    });
    
    streamAnswer(newText, newAiIdx);
  };

  const sendMessage = () => {
    if (!input.trim()) return;
    if (!session) {
      setShowLoginModal(true);
      return;
    }
    
    const userMsg = input.trim();
    setInput("");
    
    const newAiIdx = messages.length + 1;
    setMessages((prev) => [...prev, { role: "user", content: userMsg }, { role: "assistant", content: "", sources: [] }]);
    
    streamAnswer(userMsg, newAiIdx);
  };

  if (status === "loading") {
    return (
      <div className="flex h-screen items-center justify-center bg-slate-50">
        <div className="flex flex-col items-center gap-3">
          <div className="w-8 h-8 border-4 border-orange-500 border-t-transparent rounded-full animate-spin"></div>
          <p className="text-slate-500 font-medium tracking-wide">Initializing session...</p>
        </div>
      </div>
    );
  }

  const sidebarW = isSidebarOpen && !isPdfFullScreen ? 260 : 0;
  const currentChatWidth = (activePdfUrl && !isPdfFullScreen) 
    ? windowWidth - sidebarW - pdfWidth 
    : windowWidth - sidebarW;
    
  const headerOpacity = Math.max(0, Math.min(1, (currentChatWidth - 250) / 300));

  return (
    <div className="flex h-screen bg-[#FAF9F6] overflow-hidden font-sans relative">
      
      {showLoginModal && (
        <div className="absolute inset-0 z-[100] flex items-center justify-center bg-slate-900/40 backdrop-blur-sm transition-all duration-300 px-4">
          <div className="max-w-md w-full bg-white p-8 rounded-3xl shadow-2xl border border-slate-100 text-center animate-in fade-in zoom-in-95 duration-200">
            <div className="w-16 h-16 bg-gradient-to-b from-orange-50 to-amber-50/60 rounded-t-[1.75rem] rounded-b-xl flex items-center justify-center mx-auto mb-5 shadow-sm border border-orange-200/70">
              <svg className="w-8 h-8 text-orange-600" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round">
                <path d="M12 3c-2 3-3 5.5-3 8 0 2 1.5 3.5 3 4 1.5-.5 3-2 3-4 0-2.5-1-5-3-8z" />
                <path d="M9 15c-3-.5-5.5-2-7-4.5 1.5-1 3.5-1.2 5.5-.5" />
                <path d="M15 15c3-.5 5.5-2 7-4.5-1.5-1-3.5-1.2-5.5-.5" />
                <path d="M4 18c2.5-1 5.5-1 8 1 2.5-2 5.5-2 8-1" />
              </svg>
            </div>
            <h2 className="text-3xl font-extrabold text-[#1E2952] mb-2 tracking-tight">Yojna<span className="text-orange-600">AI</span></h2>
            <p className="text-slate-500 mb-6 text-sm leading-relaxed">Secure access required. Please sign in to query official Indian government schemes and welfare documents.</p>
            
            <form onSubmit={handleLoginSubmit} className="space-y-4 text-left">
              {loginError && (
                <div className="p-3 bg-red-50 border border-red-200 text-red-600 rounded-xl text-sm font-medium text-center">
                  {loginError}
                </div>
              )}
              {isRegisterMode && (
                <div>
                  <label className="block text-sm font-semibold text-slate-700 mb-1">Full Name</label>
                  <input 
                    type="text" 
                    value={registerName}
                    onChange={e => setRegisterName(e.target.value)}
                    required
                    className="w-full px-4 py-3 rounded-xl bg-slate-50 border border-slate-200 focus:outline-none focus:ring-2 focus:ring-orange-500/20 focus:border-orange-500 transition-all text-slate-800"
                    placeholder="Rahul Sharma"
                  />
                </div>
              )}
              <div>
                <label className="block text-sm font-semibold text-slate-700 mb-1">Email</label>
                <input 
                  type="email" 
                  value={loginEmail}
                  onChange={e => setLoginEmail(e.target.value)}
                  required
                  className="w-full px-4 py-3 rounded-xl bg-slate-50 border border-slate-200 focus:outline-none focus:ring-2 focus:ring-orange-500/20 focus:border-orange-500 transition-all text-slate-800"
                  placeholder="rahul.sharma@example.com"
                />
              </div>
              <div>
                <label className="block text-sm font-semibold text-slate-700 mb-1">Password</label>
                <input 
                  type="password" 
                  value={loginPassword}
                  onChange={e => setLoginPassword(e.target.value)}
                  required
                  className="w-full px-4 py-3 rounded-xl bg-slate-50 border border-slate-200 focus:outline-none focus:ring-2 focus:ring-orange-500/20 focus:border-orange-500 transition-all text-slate-800"
                  placeholder="••••••••"
                />
              </div>
              <button 
                type="submit" 
                disabled={isLoggingIn}
                className="w-full mt-2 bg-[#1E2952] hover:bg-[#161E3A] disabled:bg-slate-700 text-white font-semibold py-3.5 px-4 rounded-xl transition-all shadow-md active:scale-[0.98] flex justify-center items-center gap-2"
              >
                {isLoggingIn ? (
                  <div className="w-5 h-5 border-2 border-white border-t-transparent rounded-full animate-spin"></div>
                ) : (isRegisterMode ? "Create Account" : "Sign In")}
              </button>
            </form>

            <div className="mt-4 text-sm text-slate-500">
              {isRegisterMode ? "Already have an account? " : "Don't have an account? "}
              <button
                type="button"
                onClick={() => {
                  setIsRegisterMode(!isRegisterMode);
                  setLoginError("");
                }}
                className="text-orange-600 hover:text-orange-700 font-semibold"
              >
                {isRegisterMode ? "Sign In" : "Sign Up"}
              </button>
            </div>
            
            <button 
              type="button" 
              onClick={() => {
                setShowLoginModal(false);
                setIsRegisterMode(false);
                setLoginError("");
              }}
              className="mt-3 text-sm text-slate-400 hover:text-slate-700 font-medium transition-colors w-full"
            >
              Cancel
            </button>
          </div>
        </div>
      )}

      {chatToDelete !== null && (
        <div className="absolute inset-0 z-[100] flex items-center justify-center bg-slate-900/40 backdrop-blur-sm transition-all duration-300 px-4">
          <div className="max-w-sm w-full bg-white p-6 rounded-3xl shadow-2xl border border-slate-100 text-center animate-in fade-in zoom-in-95 duration-200">
            <div className="w-14 h-14 bg-red-50 rounded-2xl flex items-center justify-center mx-auto mb-4 shadow-sm border border-red-100">
              <svg className="w-7 h-7 text-red-500" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M19 7l-.867 12.142A2 2 0 0116.138 21H7.862a2 2 0 01-1.995-1.858L5 7m5 4v6m4-6v6m1-10V4a1 1 0 00-1-1h-4a1 1 0 00-1 1v3M4 7h16" />
              </svg>
            </div>
            <h3 className="text-xl font-bold text-slate-800 mb-2">Delete Chat?</h3>
            <p className="text-slate-500 text-sm mb-6">This action cannot be undone. Are you sure you want to permanently delete this conversation?</p>
            <div className="flex gap-3">
              <button 
                onClick={() => setChatToDelete(null)}
                className="flex-1 bg-slate-100 hover:bg-slate-200 text-slate-700 font-semibold py-2.5 rounded-xl transition-colors"
              >
                Cancel
              </button>
              <button 
                onClick={executeDelete}
                className="flex-1 bg-red-500 hover:bg-red-600 text-white font-semibold py-2.5 rounded-xl transition-colors shadow-sm"
              >
                Delete
              </button>
            </div>
          </div>
        </div>
      )}

      <div 
        className={`bg-[#161E3A] text-slate-300 flex flex-col flex-shrink-0 transition-all duration-300 ease-in-out border-r border-white/10 ${
          isSidebarOpen && !isPdfFullScreen ? "w-[260px]" : "w-0 border-r-0"
        } overflow-hidden z-20 shadow-xl`}
      >
        <div className="w-[260px] h-full flex flex-col">
          <div className="p-4 pt-5">
            <button 
              onClick={createNewChat}
              className="w-full bg-gradient-to-r from-orange-500 to-orange-600 hover:from-orange-600 hover:to-orange-700 text-white font-semibold py-2.5 px-4 rounded-xl transition-all flex items-center justify-center gap-2 shadow-md shadow-orange-950/30 active:scale-[0.98]"
            >
              <svg className="w-4 h-4" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2.2} d="M12 4v16m8-8H4"/></svg>
              New Chat
            </button>
          </div>
          <div className="flex-1 overflow-y-auto px-3 pb-3 space-y-0.5 custom-scrollbar">
            <div className="text-[10px] font-semibold text-slate-400/70 uppercase tracking-[0.12em] mb-2 px-3 mt-2">Recent Conversations</div>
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
                    className="w-full bg-white/10 text-white text-sm px-3 py-2 rounded-lg focus:outline-none focus:ring-1 focus:ring-orange-500"
                  />
                ) : (
                  <>
                    <button
                      onClick={() => loadConversation(conv.id)}
                      className={`w-full text-left px-3 py-2 rounded-lg text-[13.5px] truncate transition-all flex items-center gap-2.5 border-l-2 ${
                        conversationIdRef.current === conv.id 
                          ? "bg-white/[0.09] text-white font-medium border-orange-500 shadow-sm" 
                          : "text-slate-300/80 border-transparent hover:bg-white/[0.05] hover:text-white"
                      }`}
                    >
                      <svg className={`w-3.5 h-3.5 shrink-0 transition-opacity ${conversationIdRef.current === conv.id ? "text-orange-400 opacity-100" : "opacity-50 group-hover:opacity-80"}`} fill="none" stroke="currentColor" viewBox="0 0 24 24"><path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M8 12h.01M12 12h.01M16 12h.01M21 12c0 4.418-4.03 8-9 8a9.863 9.863 0 01-4.255-.949L3 20l1.395-3.72C3.512 15.042 3 13.574 3 12c0-4.418 4.03-8 9-8s9 3.582 9 8z"/></svg>
                      <span className="truncate">{conv.title}</span>
                    </button>
                    <div className="absolute right-1.5 flex items-center gap-0.5 opacity-0 group-hover:opacity-100 transition-opacity bg-gradient-to-l from-[#1C2545] via-[#1C2545] to-transparent pl-5 py-1 rounded-r-lg">
                      <button
                        onClick={(e) => startRenaming(conv, e)}
                        className="text-slate-400 hover:text-white focus:outline-none p-1 rounded-md hover:bg-white/10 transition-colors"
                        title="Rename"
                      >
                        <svg className="w-3.5 h-3.5" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M15.232 5.232l3.536 3.536m-2.036-5.036a2.5 2.5 0 113.536 3.536L6.5 21.036H3v-3.572L16.732 3.732z" /></svg>
                      </button>
                      <button
                        onClick={(e) => confirmDelete(conv.id, e)}
                        className="text-slate-400 hover:text-red-400 focus:outline-none p-1 rounded-md hover:bg-white/10 transition-colors"
                        title="Delete"
                      >
                        <svg className="w-3.5 h-3.5" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M19 7l-.867 12.142A2 2 0 0116.138 21H7.862a2 2 0 01-1.995-1.858L5 7m5 4v6m4-6v6m1-10V4a1 1 0 00-1-1h-4a1 1 0 00-1 1v3M4 7h16" /></svg>
                      </button>
                    </div>
                  </>
                )}
              </div>
            ))}
            {conversations.length === 0 && (
              <div className="text-xs text-slate-400/70 px-3 py-4 italic">
                {!session ? "Sign in to view history." : "No previous chats."}
              </div>
            )}
          </div>
          
          <div className="p-3.5 border-t border-white/10 bg-[#11182F]/80">
            <div className="flex items-center justify-between">
              <div className="flex items-center gap-2.5 overflow-hidden">
                <div className="w-8 h-8 rounded-full bg-orange-500/20 border border-orange-500/30 flex items-center justify-center text-orange-400 text-sm font-bold shrink-0">
                  {session?.user?.name?.charAt(0) || 'G'}
                </div>
                <span className="text-sm font-medium text-slate-200 truncate">{session?.user?.name || 'Guest User'}</span>
              </div>
              {session ? (
                <button 
                  onClick={() => signOut()}
                  className="text-slate-400 hover:text-white p-2 rounded-lg hover:bg-white/10 transition-colors"
                  title="Sign Out"
                >
                  <svg className="w-4 h-4" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M17 16l4-4m0 0l-4-4m4 4H7m6 4v1a3 3 0 01-3 3H6a3 3 0 01-3-3V7a3 3 0 013-3h4a3 3 0 013 3v1" /></svg>
                </button>
              ) : (
                <button 
                  onClick={() => setShowLoginModal(true)}
                  className="text-xs font-semibold text-orange-400 hover:text-orange-300 bg-white/10 hover:bg-white/15 px-3 py-1.5 rounded-md transition-colors"
                >
                  Sign In
                </button>
              )}
            </div>
          </div>
        </div>
      </div>

      <div className={`relative flex flex-col flex-1 h-full transition-all duration-300 min-w-0 overflow-hidden ${isPdfFullScreen ? "hidden" : "flex"}`}>
        {/* Welcome Screen Background Image (fades out smoothly when chat starts) */}
        <div
          className={`pointer-events-none absolute inset-0 z-0 transition-all duration-300 ease-out ${
            messages.length === 0 && !isLoading ? "opacity-100 scale-100" : "opacity-60 scale-100"
          }`}
        >
          <img
            src="/welcome-bg.png"
            alt=""
            className="w-full h-full object-cover object-center opacity-90"
          />
          <div className="absolute inset-0 bg-[#FAF9F6]/20" />
          <div
            className={`absolute inset-0 transition-opacity duration-300 ease-out ${
              messages.length === 0 && !isLoading ? "opacity-0" : "opacity-100"
            }`}
            style={{
              background:
                "linear-gradient(to right, transparent 0%, rgba(250,249,246,0.96) 18%, rgba(250,249,246,0.96) 82%, transparent 100%)",
            }}
          />
        </div>

        <div className="absolute top-0 left-0 right-0 z-30 pointer-events-none">
          <div className="h-1 w-full bg-gradient-to-r from-orange-500 via-white to-green-600" />
          <header className="bg-[#FAF9F6]/45 backdrop-blur-xl shadow-sm border-b border-stone-200/50 text-slate-800 h-[68px] overflow-hidden relative pointer-events-auto">
          <div 
            className="absolute inset-0 flex justify-between items-center px-5 min-w-[500px]"
            style={{ 
              opacity: headerOpacity, 
              pointerEvents: headerOpacity < 0.1 ? 'none' : 'auto',
              transition: isDragging ? 'none' : 'opacity 0.2s ease-in-out'
            }}
          >
            <div className="flex items-center gap-3">
              <button 
                onClick={() => setIsSidebarOpen(!isSidebarOpen)}
                className="p-1.5 text-slate-500 hover:text-slate-900 hover:bg-slate-100 rounded-lg transition-colors focus:outline-none"
                title="Toggle Sidebar"
              >
                <svg className="w-5 h-5" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M4 6h16M4 12h16M4 18h16" /></svg>
              </button>
              <h1 className="text-xl font-extrabold text-[#1E2952] tracking-tight">Yojna<span className="text-orange-600">AI</span></h1>
            </div>

            <div className="flex items-center gap-2.5">
              {messages.length > 0 && (
                <button
                  onClick={createNewChat}
                  className="flex items-center gap-1.5 text-xs font-semibold text-slate-600 hover:text-orange-600 bg-white hover:bg-orange-50 border border-stone-200 hover:border-orange-300 px-3 py-1.5 rounded-full transition-colors shadow-sm"
                  title="Start New Chat"
                >
                  <svg className="w-3.5 h-3.5" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M12 4v16m8-8H4"/></svg>
                  New Chat
                </button>
              )}

              {session ? (
                <div className="flex items-center gap-2 bg-white border border-stone-200 pl-1.5 pr-3 py-1 rounded-full shadow-sm">
                  <div className="w-6 h-6 rounded-full bg-[#1E2952] text-white text-xs font-bold flex items-center justify-center">
                    {session.user?.name?.charAt(0) || "U"}
                  </div>
                  <span className="text-xs font-semibold text-slate-700 max-w-[120px] truncate">
                    {session.user?.name}
                  </span>
                </div>
              ) : (
                <button
                  onClick={() => setShowLoginModal(true)}
                  className="text-xs font-semibold text-white bg-[#1E2952] hover:bg-[#161E3A] px-3.5 py-1.5 rounded-full transition-colors shadow-sm"
                >
                  Sign In
                </button>
              )}
            </div>
          </div>
          </header>
        </div>

        <div className={`h-full w-full px-4 space-y-6 scroll-smooth ${messages.length === 0 && !isLoading ? "overflow-hidden" : "overflow-y-auto pt-24 pb-36"}`} style={{ maskImage: "linear-gradient(to bottom, black 0px, black calc(100% - 110px), transparent 100%)", WebkitMaskImage: "linear-gradient(to bottom, black 0px, black calc(100% - 110px), transparent 100%)" }}>
          {messages.length === 0 && !isLoading && (
            <div className="relative h-full flex flex-col items-center justify-center text-slate-600 space-y-5 animate-in fade-in duration-700 overflow-hidden">
              {/* Authentic Ashoka Chakra Watermark */}
              <svg className="pointer-events-none absolute w-[430px] h-[430px] text-[#1E2952] opacity-[0.06] chakra-watermark" viewBox="0 0 100 100" fill="none">
                <circle cx="50" cy="50" r="44" stroke="currentColor" strokeWidth="3.2" />
                <circle cx="50" cy="50" r="8.5" stroke="currentColor" strokeWidth="1.8" />
                <circle cx="50" cy="50" r="3.5" fill="currentColor" />
                {Array.from({ length: 24 }).map((_, idx) => {
                  const angle = (idx * 15 * Math.PI) / 180;
                  const midAngle = ((idx * 15 + 7.5) * Math.PI) / 180;
                  const perp = angle + Math.PI / 2;
                  const x1 = 50 + 8.5 * Math.cos(angle);
                  const y1 = 50 + 8.5 * Math.sin(angle);
                  const xMid = 50 + 22 * Math.cos(angle);
                  const yMid = 50 + 22 * Math.sin(angle);
                  const x2 = 50 + 42.5 * Math.cos(angle);
                  const y2 = 50 + 42.5 * Math.sin(angle);
                  const w = 1.05;
                  const pts = `${x1},${y1} ${xMid + w * Math.cos(perp)},${yMid + w * Math.sin(perp)} ${x2},${y2} ${xMid - w * Math.cos(perp)},${yMid - w * Math.sin(perp)}`;
                  const dotX = 50 + 41.6 * Math.cos(midAngle);
                  const dotY = 50 + 41.6 * Math.sin(midAngle);
                  return (
                    <g key={idx}>
                      <polygon points={pts} fill="currentColor" />
                      <circle cx={dotX} cy={dotY} r="1.15" fill="currentColor" />
                    </g>
                  );
                })}
              </svg>
              {/* Subtle Floating Indic Script Watermarks */}
              <span className="pointer-events-none absolute top-12 left-12 text-6xl font-bold text-[#1E2952] opacity-[0.03] select-none script-float">अ</span>
              <span className="pointer-events-none absolute top-16 right-16 text-6xl font-bold text-orange-600 opacity-[0.035] select-none script-float">ক</span>
              <span className="pointer-events-none absolute bottom-20 left-20 text-5xl font-bold text-[#15803D] opacity-[0.03] select-none script-float">அ</span>
              <span className="pointer-events-none absolute bottom-16 right-20 text-5xl font-bold text-[#1E2952] opacity-[0.03] select-none script-float">అ</span>

              <h2 className="hero-stagger-1 relative text-5xl md:text-6xl font-extrabold text-[#1E2952] tracking-tight text-center">
                {session?.user?.name ? (
                  <>
                    {uiLang === "hi" ? "नमस्ते, " : uiLang === "bn" ? "নমস্কার, " : "Namaste, "}
                    <span className="text-orange-600">{session.user.name.split(" ")[0]}</span>!
                  </>
                ) : (
                  uiLang === "hi" ? "नमस्ते!" : uiLang === "bn" ? "নমস্কার!" : "नमस्ते! • Namaste!"
                )}
              </h2>
              <p className="hero-stagger-2 relative text-center max-w-lg text-slate-700 font-medium leading-relaxed">
                {uiLang === "hi"
                  ? "मैं योजनाAI हूँ — आधिकारिक भारतीय सरकारी योजनाओं और नीतियों के लिए आपका डिजिटल सहायक।"
                  : uiLang === "bn"
                  ? "আমি যোজনাAI — সরকারি প্রকল্প ও জনকল্যাণমূলক নীতির জন্য আপনার ডিজিটাল সহায়ক।"
                  : "I am YojnaAI, your digital assistant for official Indian government schemes, policies, and welfare programs."}
              </p>

              {/* Bhashini-Style Interactive Language Selector Pill */}
              <div className="relative flex items-center gap-1.5 text-xs font-semibold text-[#1E2952] bg-white border border-stone-200 px-2.5 py-1 rounded-full shadow-sm">
                <span className="text-orange-600 font-bold px-1">अ / A</span>
                {(["en", "hi", "bn"] as const).map((lang) => (
                  <button
                    key={lang}
                    onClick={() => setUiLang(lang)}
                    className={`px-2 py-0.5 rounded-full transition-colors ${
                      uiLang === lang ? "bg-orange-600 text-white" : "text-slate-600 hover:bg-stone-100"
                    }`}
                  >
                    {lang === "en" ? "English" : lang === "hi" ? "हिंदी" : "বাংলা"}
                  </button>
                ))}
              </div>

              <div className="hero-stagger-3 relative flex gap-2 flex-wrap justify-center mt-4 max-w-2xl">
                {starterChips.map((item, i) => (
                  <button
                    key={i}
                    onClick={() => { setInput(item.text); setTimeout(() => sendMessage(), 10); }}
                    className={`bg-white/90 backdrop-blur-sm border border-stone-200/80 text-slate-700 px-4 py-2 rounded-full text-sm font-medium hover:border-orange-400 hover:text-orange-700 hover:bg-orange-50/80 transition-all duration-300 shadow-sm flex items-center gap-1.5 ${fadingChipIdx === i ? "opacity-0 scale-95" : "opacity-100 scale-100"}`}
                  >
                    <span>{item.icon}</span>
                    <span>{item.text}</span>
                  </button>
                ))}
              </div>
            </div>
          )}
          
          <div className="max-w-6xl w-full mx-auto space-y-8 pb-8">
            {messages.map((msg, idx) => {
              const citationMap = new Map<string, number>();
              return (
              <div key={idx} className={`flex flex-col ${msg.role === "user" ? "items-end" : "items-start"}`}>
                <div className={`${
                  msg.role === "user" 
                    ? editingMsgIdx === idx
                      ? "w-fit max-w-[85%] md:max-w-[75%] px-4 py-2.5 bg-[#1E2952] text-white rounded-2xl shadow-sm"
                      : "user-bubble max-w-[85%] md:max-w-[75%] px-4 py-2 bg-[#1E2952] text-white rounded-2xl shadow-sm"
                    : "w-full py-2 text-slate-800"
                }`}>
                  <div className="prose prose-sm md:prose-base max-w-none text-inherit overflow-visible min-h-[24px]">
                    {editingMsgIdx === idx ? (
                      <div className="flex flex-col gap-2.5">
                        <div className="grid">
                          <span className="col-start-1 row-start-1 invisible whitespace-pre-wrap break-words text-sm md:text-base leading-relaxed">
                            {editingMsgText + " "}
                          </span>
                          <textarea
                            value={editingMsgText}
                            onChange={(e) => setEditingMsgText(e.target.value)}
                            rows={1}
                            className="col-start-1 row-start-1 w-full h-full p-0 bg-transparent text-white placeholder:text-slate-300 border-0 focus:outline-none focus:ring-0 resize-none text-sm md:text-base leading-relaxed overflow-hidden"
                            autoFocus
                          />
                        </div>
                        <div className="flex justify-end gap-2">
                          <button onClick={cancelEditing} className="px-3 py-1 text-xs font-semibold text-slate-300 hover:text-white hover:bg-white/10 rounded-lg transition-colors">
                            Cancel
                          </button>
                          <button onClick={() => submitEdit(idx)} className="px-3.5 py-1.5 text-xs font-semibold text-white bg-orange-500 hover:bg-orange-600 rounded-lg transition-colors shadow-sm">
                            Save & Submit
                          </button>
                        </div>
                      </div>
                    ) : (
                      msg.role === "assistant" && msg.content === "" && isLoading ? (
                        <div className="flex items-center gap-3 text-slate-600 font-medium py-1">
                          <div className="tricolor-loader">
                            <span className="tricolor-dot dot-saffron" />
                            <span className="tricolor-dot dot-white" />
                            <span className="tricolor-dot dot-green" />
                          </div>
                          <span className="text-sm text-[#1E2952] animate-pulse">{ragStatuses[ragStatusIdx]}</span>
                        </div>
                      ) : (
                        <>
                        <ReactMarkdown
                          remarkPlugins={[remarkGfm]}
                          components={{
                            a: ({ node, href, children, ...props }) => {
                              if (href && href.includes(".pdf")) {
                                let targetPage = 1;
                                let textContent = "";
                                if (node && node.children) {
                                  textContent = node.children.map((c: any) => c.value || '').join('');
                                } else {
                                  textContent = String(children);
                                }
                                const pageMatch = textContent.match(/\(Page\s*(\d+)/i);
                                if (pageMatch) {
                                  targetPage = parseInt(pageMatch[1], 10);
                                }
                                const decodedLabel = decodeURIComponent(textContent);
                                const citeKey = `${href}#page=${targetPage}`;
                                if (!citationMap.has(citeKey)) {
                                  citationMap.set(citeKey, citationMap.size + 1);
                                }
                                const citeNum = citationMap.get(citeKey);

                                return (
                                  <button
                                    type="button"
                                    onClick={async (e) => {
                                      e.preventDefault();
                                      e.stopPropagation();
                                      const finalUrl = `http://localhost:8000/pdfs/${encodeURI(href)}`;
                                      setPdfError(null);
                                      if (finalUrl !== activePdfUrl) {
                                        setNumPages(null);
                                        setActivePdfUrl(finalUrl);
                                      }
                                      setPdfPage(targetPage);
                                      if (isPdfFullScreen) setIsPdfFullScreen(false);
                                      try {
                                        const check = await fetch(finalUrl, { method: "HEAD" });
                                        if (!check.ok) {
                                          setPdfError(`Document not found on server (${check.status}).`);
                                        }
                                      } catch {
                                        setPdfError("Unable to reach document server.");
                                      }
                                    }}
                                    className="relative group inline-flex items-center font-bold text-[11px] leading-none text-orange-600 hover:text-orange-700 bg-orange-50 hover:bg-orange-100 px-1 py-0.5 rounded ml-0.5 align-super transition-colors cursor-pointer"
                                  >
                                    [{citeNum}]
                                    <span className="pointer-events-none opacity-0 group-hover:opacity-100 transition-opacity duration-150 absolute bottom-full left-1/2 -translate-x-1/2 mb-1.5 px-2.5 py-1 text-xs font-medium text-white bg-slate-800 rounded-lg shadow-lg whitespace-nowrap z-50">
                                      {decodedLabel}
                                    </span>
                                  </button>
                                );
                              }
                              return <a href={href} target="_blank" rel="noopener noreferrer" className="text-blue-600 hover:text-blue-800 underline decoration-blue-200 underline-offset-2" {...props}>{children}</a>;
                            }
                          }}
                        >
                          {deduplicateHierarchicalCitations(msg.content)}
                        </ReactMarkdown>
                        {isLoading && idx === messages.length - 1 && msg.role === "assistant" && msg.content !== "" && (
                          <span className="streaming-cursor" />
                        )}
                        </>
                      )
                    )}
                  </div>
                </div>
                
                {!(isLoading && idx === messages.length - 1) && msg.content && editingMsgIdx !== idx && (
                  <div className={`flex items-center gap-1 mt-1.5 ${msg.role === "user" ? "flex-row-reverse" : "flex-row"}`}>
                    {msg.role === "user" ? (
                      <>
                        <button onClick={() => handleCopy(msg.content, idx)} title="Copy Message" className="p-1.5 text-slate-400 hover:text-slate-600 rounded-md hover:bg-slate-200/50 transition-colors flex items-center gap-1.5 text-[11px] font-semibold">
                          {copiedIndex === idx ? (
                            <><svg className="w-3.5 h-3.5 text-green-500" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2.5} d="M5 13l4 4L19 7" /></svg> Copied</>
                          ) : (
                            <><svg className="w-3.5 h-3.5" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M8 16H6a2 2 0 01-2-2V6a2 2 0 012-2h8a2 2 0 012 2v2m-6 12h8a2 2 0 002-2v-8a2 2 0 00-2-2h-8a2 2 0 00-2 2v8a2 2 0 002 2z" /></svg> Copy</>
                          )}
                        </button>
                        <button onClick={() => startEditing(idx, msg.content)} title="Edit Message" className="p-1.5 text-slate-400 hover:text-slate-600 rounded-md hover:bg-slate-200/50 transition-colors flex items-center gap-1.5 text-[11px] font-semibold">
                          <svg className="w-3.5 h-3.5" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M11 5H6a2 2 0 00-2 2v11a2 2 0 002 2h11a2 2 0 002-2v-5m-1.414-9.414a2 2 0 112.828 2.828L11.828 15H9v-2.828l8.586-8.586z" /></svg> Edit
                        </button>
                      </>
                    ) : (
                      <>
                        <button onClick={() => handleCopy(msg.content, idx)} title="Copy Response" className="p-1.5 text-slate-400 hover:text-slate-600 rounded-md hover:bg-slate-200/50 transition-colors flex items-center gap-1.5 text-[11px] font-semibold">
                          {copiedIndex === idx ? (
                            <><svg className="w-3.5 h-3.5 text-green-500" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2.5} d="M5 13l4 4L19 7" /></svg> Copied</>
                          ) : (
                            <><svg className="w-3.5 h-3.5" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M8 16H6a2 2 0 01-2-2V6a2 2 0 012-2h8a2 2 0 012 2v2m-6 12h8a2 2 0 002-2v-8a2 2 0 00-2-2h-8a2 2 0 00-2 2v8a2 2 0 002 2z" /></svg> Copy</>
                          )}
                        </button>
                        <button onClick={() => handleTryAgain(idx)} title="Try Again" className="p-1.5 text-slate-400 hover:text-slate-600 rounded-md hover:bg-slate-200/50 transition-colors flex items-center gap-1.5 text-[11px] font-semibold">
                          <svg className="w-3.5 h-3.5" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M4 4v5h.582m15.356 2A8.001 8.001 0 004.582 9m0 0H9m11 11v-5h-.581m0 0a8.003 8.003 0 01-15.357-2m15.357 2H15" /></svg> Try Again
                        </button>
                      </>
                    )}
                  </div>
                )}
              </div>
              );
            })}
          </div>
        </div>

        <div className="absolute bottom-0 left-0 right-0 z-30 px-4 pb-4 pt-6 bg-gradient-to-t from-[#FAF9F6] via-[#FAF9F6]/90 to-transparent pointer-events-none">
          <div className="pointer-events-auto max-w-6xl w-full mx-auto relative flex items-end gap-2 bg-white/80 backdrop-blur-md border border-slate-300 rounded-2xl p-2 shadow-sm focus-within:ring-2 focus-within:ring-orange-500/20 focus-within:border-orange-500 transition-all">
            <textarea
              value={input}
              onChange={(e) => setInput(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter" && !e.shiftKey && !isLoading) {
                  e.preventDefault();
                  sendMessage();
                }
              }}
              placeholder="Ask in English, हिंदी, বাংলা, or your language..."
              className="flex-1 max-h-32 min-h-[44px] p-2.5 bg-transparent resize-none focus:outline-none text-slate-800 placeholder:text-slate-600 text-base"
              rows={1}
            />
            {isLoading ? (
              <button
                onClick={stopGenerating}
                className="mb-1 mr-1 bg-slate-800 hover:bg-slate-900 text-white p-2.5 rounded-xl transition-colors shrink-0 flex items-center justify-center"
                title="Stop Generating"
              >
                <svg className="w-5 h-5" fill="currentColor" viewBox="0 0 24 24">
                  <rect x="7" y="7" width="10" height="10" rx="1.5" />
                </svg>
              </button>
            ) : (
              <button
                onClick={sendMessage}
                disabled={!input.trim()}
                className="mb-1 mr-1 bg-orange-500 hover:bg-orange-600 disabled:bg-slate-200 disabled:text-slate-400 text-white p-2.5 rounded-xl font-medium transition-colors shrink-0 flex items-center justify-center"
                title="Send Message"
              >
                <svg className="w-5 h-5 translate-x-px translate-y-px" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M12 19l9 2-9-18-9 18 9-2zm0 0v-8" /></svg>
              </button>
            )}
          </div>
          <div className="text-center mt-2 text-xs text-gray-500 font-normal">
            YojnaAI answers in your language strictly using official Indian Government documents.
          </div>
        </div>
      </div>

      {activePdfUrl && (
        <>
          {!isPdfFullScreen && (
            <div
              onMouseDown={(e) => { e.preventDefault(); setIsDragging(true); }}
              className={`w-1.5 cursor-col-resize z-20 transition-colors flex items-center justify-center group ${
                isDragging ? "bg-orange-500" : "bg-slate-200 hover:bg-orange-300"
              }`}
            >
              <div className="h-8 w-1 rounded-full bg-slate-400 group-hover:bg-white transition-colors" />
            </div>
          )}

          <div 
            style={{ width: isPdfFullScreen ? "100%" : `${pdfWidth}px` }}
            className={`h-full flex flex-col relative shadow-2xl bg-slate-100 border-l border-slate-200 ${
              !isDragging ? "transition-all duration-300" : ""
            }`}
          >
            <div className="bg-white text-slate-700 p-3 flex justify-between items-center text-sm border-b border-slate-200 z-10 shrink-0">
              <div className="flex items-center gap-3 pl-2">
                <svg className="w-4 h-4 text-orange-500" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M9 12h6m-6 4h6m2 5H7a2 2 0 01-2-2V5a2 2 0 012-2h5.586a1 1 0 01.707.293l5.414 5.414a1 1 0 01.293.707V19a2 2 0 01-2 2z" /></svg>
                <div className="flex items-center gap-2">
                  <button 
                    onClick={() => setPdfPage(p => Math.max(1, p - 1))}
                    disabled={pdfPage <= 1}
                    className="p-1 rounded hover:bg-slate-100 disabled:opacity-50"
                    title="Previous Page"
                  >
                    <svg className="w-4 h-4" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M15 19l-7-7 7-7" /></svg>
                  </button>
                  <span className="font-semibold text-xs tracking-wide">
                    Page {pdfPage} of {numPages || '--'}
                  </span>
                  <button 
                    onClick={() => setPdfPage(p => (numPages && p < numPages) ? p + 1 : p)}
                    disabled={pdfPage >= (numPages || 1)}
                    className="p-1 rounded hover:bg-slate-100 disabled:opacity-50"
                    title="Next Page"
                  >
                    <svg className="w-4 h-4" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M9 5l7 7-7 7" /></svg>
                  </button>
                </div>
              </div>
              <div className="flex items-center gap-2 shrink-0">
                <a
                  href={activePdfUrl}
                  download
                  target="_blank"
                  rel="noopener noreferrer"
                  className="text-slate-500 hover:bg-slate-100 hover:text-slate-800 px-3 py-1.5 rounded-lg transition-colors text-xs font-semibold flex items-center gap-1.5"
                  title="Download PDF"
                >
                  <svg className="w-3.5 h-3.5" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M4 16v1a3 3 0 003 3h10a3 3 0 003-3v-1m-4-4l-4 4m0 0l-4-4m4 4V4" /></svg>
                  Download
                </a>
                <button 
                  onClick={() => setIsPdfFullScreen(!isPdfFullScreen)}
                  className="text-slate-500 hover:bg-slate-100 hover:text-slate-800 px-3 py-1.5 rounded-lg transition-colors text-xs font-semibold flex items-center gap-1.5"
                >
                  {isPdfFullScreen ? (
                    <><svg className="w-3.5 h-3.5" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M9 19V6l12-3v13M9 19c-1.105 0-2-.895-2-2V7c0-1.105.895-2 2-2h12c1.105 0 2 .895 2 2v10c0 1.105-.895 2-2 2H9z" /></svg> Split View</>
                  ) : (
                    <><svg className="w-3.5 h-3.5" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M4 8V4m0 0h4M4 4l5 5m11-1V4m0 0h-4m4 0l-5 5M4 16v4m0 0h4m-4 0l5-5m11 5l-5-5m5 5v-4m0 4h-4" /></svg> Fullscreen</>
                  )}
                </button>
                <button 
                  onClick={() => {
                    setActivePdfUrl(null);
                    setIsPdfFullScreen(false);
                  }}
                  className="text-slate-500 hover:bg-red-50 hover:text-red-600 px-3 py-1.5 rounded-lg transition-colors text-xs font-semibold flex items-center gap-1"
                >
                  <svg className="w-3.5 h-3.5" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M6 18L18 6M6 6l12 12" /></svg> Close
                </button>
              </div>
            </div>
            
            <div 
              onWheel={handlePdfWheelScroll}
              className="flex-1 overflow-y-auto bg-slate-200/50 flex flex-col items-center p-6 space-y-6 custom-scrollbar" 
              style={{ pointerEvents: isDragging ? "none" : "auto" }}
            >
              {pdfError ? (
                <div className="flex flex-col items-center justify-center mt-20 gap-2 text-red-500 text-center px-6">
                  <svg className="w-8 h-8" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M12 9v2m0 4h.01m-6.938 4h13.856c1.54 0 2.502-1.667 1.732-3L13.732 4c-.77-1.333-2.694-1.333-3.464 0L3.34 16c-.77 1.333.192 3 1.732 3z" /></svg>
                  <span className="text-sm font-semibold">{pdfError}</span>
                </div>
              ) : (
              <Document 
                key={activePdfUrl}
                file={activePdfUrl} 
                onLoadSuccess={onDocumentLoadSuccess}
                onLoadError={(err) => console.error("PDF load error:", err)}
                loading={
                  <div className="flex flex-col items-center justify-center mt-20 gap-3 text-slate-400">
                    <div className="w-8 h-8 border-4 border-orange-500 border-t-transparent rounded-full animate-spin"></div>
                    <span className="text-sm font-medium">Rendering PDF...</span>
                  </div>
                }
                error={<div className="text-red-500 mt-10">Failed to load PDF.</div>}
              >
                {numPages && pdfPage >= 1 && pdfPage <= numPages && (
                  <Page 
                    key={`page_${pdfPage}`}
                    pageNumber={pdfPage} 
                    width={isPdfFullScreen ? windowWidth - 100 : pdfWidth - 80}
                    renderTextLayer={true}
                    renderAnnotationLayer={true}
                    onRenderError={(err) => console.error("PDF page render error:", err)}
                    className="shadow-xl"
                  />
                )}
              </Document>
              )}
            </div>
          </div>
        </>
      )}
    </div>
  );
}