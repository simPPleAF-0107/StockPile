'use client';

import { Bot, Send } from 'lucide-react';
import { useState } from 'react';

export default function AssistantPage() {
  const [query, setQuery] = useState('');
  const [messages, setMessages] = useState<{ role: string; content: string }[]>([
    {
      role: 'assistant',
      content:
        'Welcome to ArthNex AI Research Assistant. I can help you analyse stocks, understand market conditions, and research investment opportunities.\n\nTry asking:\n• "Analyse RELIANCE"\n• "What are the top Nifty 50 stocks by ROE?"\n• "Explain what Piotroski F-Score means"',
    },
  ]);

  async function handleSend() {
    if (!query.trim()) return;
    const userMsg = query;
    setMessages((prev) => [...prev, { role: 'user', content: userMsg }]);
    setQuery('');

    try {
      const res = await fetch('/api/v1/assistant/query', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ query: userMsg }),
      });
      const data = await res.json();
      setMessages((prev) => [
        ...prev,
        { role: 'assistant', content: data.answer || 'No response' },
      ]);
    } catch {
      setMessages((prev) => [
        ...prev,
        { role: 'assistant', content: 'Failed to reach the backend. Is it running?' },
      ]);
    }
  }

  return (
    <div className="flex flex-col h-[calc(100vh-3rem)]">
      <h1 className="text-2xl font-bold text-white mb-4 flex items-center gap-2">
        <Bot className="w-6 h-6 text-brand-400" />
        AI Research Assistant
      </h1>

      <div className="flex-1 overflow-y-auto space-y-4 mb-4">
        {messages.map((msg, i) => (
          <div
            key={i}
            className={`flex ${msg.role === 'user' ? 'justify-end' : 'justify-start'}`}
          >
            <div
              className={`max-w-2xl px-4 py-3 rounded-xl text-sm whitespace-pre-wrap ${
                msg.role === 'user'
                  ? 'bg-brand-600 text-white'
                  : 'bg-surface-1 border border-surface-3 text-gray-300'
              }`}
            >
              {msg.content}
            </div>
          </div>
        ))}
      </div>

      <div className="flex gap-3">
        <input
          type="text"
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          onKeyDown={(e) => e.key === 'Enter' && handleSend()}
          placeholder="Ask about stocks, markets, or investment strategies..."
          className="flex-1 px-4 py-3 bg-surface-1 border border-surface-3 rounded-xl text-white placeholder-gray-500 focus:outline-none focus:border-brand-500"
        />
        <button
          onClick={handleSend}
          className="px-4 py-3 bg-brand-600 hover:bg-brand-500 text-white rounded-xl transition-colors"
        >
          <Send className="w-5 h-5" />
        </button>
      </div>
    </div>
  );
}
