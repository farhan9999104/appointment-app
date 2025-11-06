import { useState, useRef, useEffect } from "react";
import "./App.css";

export default function App() {
  const [sessionId] = useState(() => Math.random().toString(36).slice(2));
  const [text, setText] = useState("");
  const [msgs, setMsgs] = useState([
    {role:"assistant", content:"Hi! I can help you schedule an appointment. What brings you in today?"}
  ]);
  const [loading, setLoading] = useState(false);
  const messagesEndRef = useRef(null);

  const scrollToBottom = () => {
    messagesEndRef.current?.scrollIntoView({ behavior: "smooth" });
  };

  useEffect(() => {
    scrollToBottom();
  }, [msgs]);

  async function send() {
    if (!text.trim() || loading) return;
    const userMsg = {role:"user", content:text};
    setMsgs(m => [...m, userMsg]);
    const payload = {session_id: sessionId, text, timezone: "Asia/Kolkata"};
    setText("");
    setLoading(true);
    
    try {
      const r = await fetch("/api/chat", {
        method: "POST",
        headers: {"Content-Type": "application/json"},
        body: JSON.stringify(payload)
      }).then(r => r.json());
      setMsgs(m => [...m, {role:"assistant", content:r.reply}]);
    } catch (error) {
      setMsgs(m => [...m, {role:"assistant", content:"Server not reachable. Is the backend running on :8000?"}]);
    } finally {
      setLoading(false);
    }
  }

  const handleKeyPress = (e) => {
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault();
      send();
    }
  };

  return (
    <div className="app-container">
      <div className="chat-container">
        <div className="chat-header">
          <h1>🏥 Medical Appointment Scheduler</h1>
          <p>Chat with our AI assistant to book your appointment</p>
        </div>
        
        <div className="messages-container">
          {msgs.map((m, i) => (
            <div key={i} className={`message ${m.role}`}>
              <div className="message-content">
                <span className="message-role">
                  {m.role === "assistant" ? "🤖 Assistant" : "👤 You"}
                </span>
                <div className="message-text">{m.content}</div>
              </div>
            </div>
          ))}
          {loading && (
            <div className="message assistant">
              <div className="message-content">
                <span className="message-role">🤖 Assistant</span>
                <div className="message-text typing">Typing...</div>
              </div>
            </div>
          )}
          <div ref={messagesEndRef} />
        </div>
        
        <div className="input-container">
          <input
            className="message-input"
            value={text}
            onChange={e => setText(e.target.value)}
            onKeyPress={handleKeyPress}
            placeholder="Type your message here..."
            disabled={loading}
          />
          <button 
            className="send-button" 
            onClick={send}
            disabled={loading || !text.trim()}
          >
            {loading ? "⏳" : "📤 Send"}
          </button>
        </div>
      </div>
    </div>
  );
}
