'use client';

import { useState } from 'react';
import { Bot, Send } from 'lucide-react';
import { ErrorBanner, PaperDisclaimerBanner } from '@/components/ui/StateBanner';
import { api } from '@/services/api';

interface ChatMessage {
  role: 'assistant' | 'user';
  content: string;
  sources?: string[];
  confidence?: string;
}

export default function AssistantPage() {
  const [query, setQuery] = useState('');
  const [sending, setSending] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const [messages, setMessages] = useState<ChatMessage[]>([
    {
      role: 'assistant',
      content:
        'StockPile Research Assistant. Queries are authenticated and routed to backend research guidance. Use Stock Analysis or Market Scanner for evidence-backed scoring.',
    },
  ]);

  async function handleSend() {
    const trimmed = query.trim();
    if (!trimmed || sending) return;
    setMessages((prev) => [...prev, { role: 'user', content: trimmed }]);
    setQuery('');
    setSending(true);
    setError(null);

    try {
      const data = await api.askAssistant(trimmed);
      setMessages((prev) => [
        ...prev,
        {
          role: 'assistant',
          content: data.answer || 'No response returned.',
          sources: data.sources,
          confidence: data.confidence,
        },
      ]);
    } catch (err) {
      setError(err);
    } finally {
      setSending(false);
    }
  }

  return (
    <div className="flex h-[calc(100vh-3rem)] flex-col gap-4">
      <div>
        <h1 className="flex items-center gap-2 text-2xl font-bold text-white">
          <Bot className="h-6 w-6 text-brand-400" />
          Research Assistant
        </h1>
        <p className="mt-1 text-xs text-gray-400">
          Informational guidance only — never places orders or computes trade sizes.
        </p>
      </div>

      <PaperDisclaimerBanner />
      <ErrorBanner error={error} />

      <div className="flex-1 space-y-4 overflow-y-auto pr-1">
        {messages.map((msg, i) => (
          <div key={i} className={`flex ${msg.role === 'user' ? 'justify-end' : 'justify-start'}`}>
            <div
              className={`max-w-2xl whitespace-pre-wrap rounded-xl px-4 py-3 text-sm ${
                msg.role === 'user'
                  ? 'bg-brand-600 text-white'
                  : 'border border-surface-3 bg-surface-1 text-gray-200'
              }`}
            >
              <p>{msg.content}</p>
              {msg.sources && msg.sources.length > 0 && (
                <p className="mt-2 border-t border-surface-3 pt-1.5 text-[11px] text-gray-400">
                  Sources: {msg.sources.join(', ')}
                  {msg.confidence ? ` · Confidence: ${msg.confidence}` : ''}
                </p>
              )}
            </div>
          </div>
        ))}
      </div>

      <div className="flex gap-3">
        <input
          type="text"
          value={query}
          maxLength={2000}
          onChange={(e) => setQuery(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === 'Enter') void handleSend();
          }}
          placeholder="Ask about StockPile endpoints, analysis dimensions, or workflow..."
          className="flex-1 rounded-xl border border-surface-3 bg-surface-1 px-4 py-3 text-sm text-white placeholder-gray-500 focus:border-brand-500 focus:outline-none"
        />
        <button
          type="button"
          onClick={() => void handleSend()}
          disabled={sending || !query.trim()}
          className="rounded-xl bg-brand-600 px-4 py-3 text-white transition-colors hover:bg-brand-500 disabled:opacity-50"
        >
          <Send className="h-5 w-5" />
        </button>
      </div>
    </div>
  );
}
