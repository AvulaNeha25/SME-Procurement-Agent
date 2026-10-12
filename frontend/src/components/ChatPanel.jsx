import React, { useState, useRef, useEffect } from 'react';

const SAMPLE_PROMPTS = [
  {
    label: 'Hyderabad (50 Units • Multi-Supplier Match)',
    prompt:
      'Need 50 ergonomic office chairs delivered to Hyderabad within 7 days under ₹8,000 per chair, prioritizing lowest price.',
  },
  {
    label: 'Complete Request (Pune • No-Match Test)',
    prompt:
      'Need 25 ergonomic office chairs in Pune within 7 days under ₹8,000 per chair, prioritizing lowest price.',
  },
  {
    label: 'Missing Quantity & Location',
    prompt:
      'We are looking to buy cheap ergonomic office chairs urgently for our new office.',
  },
  {
    label: 'Total Budget Only (₹2,00,000)',
    prompt:
      'Require 20 ergonomic office chairs delivered to Mumbai within 5 days with a total budget of ₹2,00,000.',
  },
  {
    label: 'Follow-Up Correction',
    prompt:
      'Actually change the quantity to 30 units and delivery location to Bengaluru.',
  },
];

function formatMessageTime(isoString) {
  if (!isoString) return '';
  try {
    return new Date(isoString).toLocaleTimeString('en-IN', {
      hour: '2-digit',
      minute: '2-digit',
    });
  } catch {
    return '';
  }
}

export default function ChatPanel({
  conversation,
  requirementState,
  requestStatus,
  sendingMessage,
  llmErrorBanner,
  onSendMessage,
}) {
  const [inputText, setInputText] = useState('');
  const messagesEndRef = useRef(null);

  const messages = conversation?.messages || [];
  const missingFields = requirementState?.missing_fields || [];
  const clarificationQuestions = requirementState?.clarification_questions || [];
  const isConfirmed = requestStatus === 'CONFIRMED';

  useEffect(() => {
    if (messagesEndRef.current) {
      messagesEndRef.current.scrollIntoView({ behavior: 'smooth', block: 'end' });
    }
  }, [messages.length, sendingMessage]);

  const handleSubmit = async (e) => {
    e.preventDefault();
    const trimmed = inputText.trim();
    if (!trimmed || sendingMessage) return;
    setInputText('');
    await onSendMessage(trimmed);
  };

  const handleKeyDown = (e) => {
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault();
      handleSubmit(e);
    }
  };

  const handleUsePreset = (presetPrompt) => {
    setInputText(presetPrompt);
  };

  return (
    <section className="chat-card" aria-label="Procurement Requirement Conversation">
      <div className="chat-header">
        <div>
          <h2>
            {conversation
              ? conversation.title || 'Procurement Requirement Session'
              : 'Conversational Requirement Intake'}
          </h2>
          <p className="chat-header-sub">
            Describe your SME procurement needs in plain English. Missing required details will be clarified before supplier evaluation.
          </p>
        </div>
        {conversation && (
          <span className="font-mono" style={{ fontSize: '0.73rem', color: 'var(--color-text-secondary)' }}>
            Session ID: {conversation.id.slice(0, 8)}&hellip;
          </span>
        )}
      </div>

      {/* Quick Scenario Presets */}
      <div className="sample-prompts-bar">
        <span className="sample-prompts-label">Quick Test Prompts (Click to Populate):</span>
        <div className="sample-prompts-list">
          {SAMPLE_PROMPTS.map((item) => (
            <button
              key={item.label}
              type="button"
              className="chip-btn"
              disabled={sendingMessage}
              onClick={() => handleUsePreset(item.prompt)}
              title={item.prompt}
            >
              {item.label}
            </button>
          ))}
        </div>
      </div>

      {/* Message Stream */}
      <div className="chat-messages" role="log" aria-live="polite">
        {messages.length === 0 ? (
          <div className="chat-empty-state">
            <h3>Start a Procurement Request</h3>
            <p>
              Enter your requirement below (for example, product name, quantity, target unit price or total budget, delivery city, and timeline), or click one of the Quick Test Prompts above.
            </p>
          </div>
        ) : (
          messages.map((msg) => {
            const roleLower = (msg.role || '').toLowerCase();
            const isUser = roleLower === 'user';
            const isSystem = roleLower === 'system';
            return (
              <div
                key={msg.id}
                className={`message-row ${isUser ? 'message-row-user' : 'message-row-assistant'}`}
              >
                <span className="message-meta">
                  {isUser
                    ? 'Procurement Officer (You)'
                    : isSystem
                    ? 'System Audit Log'
                    : 'Procurement AI Assistant'}{' '}
                  &bull; {formatMessageTime(msg.created_at)}
                </span>
                <div
                  className={`message-bubble ${
                    isUser ? 'message-bubble-user' : 'message-bubble-assistant'
                  }`}
                >
                  {msg.content}
                </div>
              </div>
            );
          })
        )}

        {sendingMessage && (
          <div className="message-row message-row-assistant">
            <span className="message-meta">Procurement AI Assistant</span>
            <div className="message-bubble message-bubble-assistant">
              Analyzing your message and updating structured procurement requirements&hellip;
            </div>
          </div>
        )}
        <div ref={messagesEndRef} />
      </div>

      {/* Targeted Clarification Callout */}
      {missingFields.length > 0 && !isConfirmed && messages.length > 0 && (
        <div className="clarification-callout" role="status">
          <strong>
            Clarification Required ({missingFields.join(', ')})
          </strong>
          {clarificationQuestions.length > 0
            ? clarificationQuestions.join(' ')
            : 'Please provide the missing mandatory fields in chat or via the Edit Form on the right.'}
        </div>
      )}

      {/* Non-blocking LLM fallback notice if last turn had an Ollama error */}
      {llmErrorBanner && (
        <div
          className="alert-banner alert-warn"
          style={{ margin: '0 1.25rem 0.75rem' }}
          role="alert"
        >
          <strong>AI Extraction Fallback:</strong> {llmErrorBanner} Your message was saved safely. You can continue via the manual requirement editor on the right.
        </div>
      )}

      {/* Message Composer */}
      <form className="chat-composer" onSubmit={handleSubmit}>
        <div className="composer-row">
          <textarea
            className="composer-textarea"
            rows={2}
            placeholder={
              isConfirmed
                ? 'Send a follow-up message to revise this requirement (will unlock for re-confirmation)...'
                : 'Type your procurement requirement, clarification answer, or correction...'
            }
            value={inputText}
            onChange={(e) => setInputText(e.target.value)}
            onKeyDown={handleKeyDown}
            disabled={sendingMessage}
            aria-label="Procurement requirement message input"
          />
          <button
            type="submit"
            className="btn-primary"
            style={{ height: '62px', padding: '0 1.35rem' }}
            disabled={sendingMessage || !inputText.trim()}
          >
            {sendingMessage ? 'Sending...' : 'Send Message'}
          </button>
        </div>
        <div className="composer-hint">
          <span>Press Enter to send &bull; Shift+Enter for a new line</span>
          <span>Unit price and total budget are tracked separately</span>
        </div>
      </form>
    </section>
  );
}
