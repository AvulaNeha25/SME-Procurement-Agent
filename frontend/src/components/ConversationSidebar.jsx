import React from 'react';

function renderStatusBadge(status) {
  switch (status) {
    case 'CONFIRMED':
      return <span className="badge badge-ok">Confirmed</span>;
    case 'PENDING_CONFIRMATION':
      return <span className="badge badge-info">Ready to Confirm</span>;
    case 'NEEDS_CLARIFICATION':
      return <span className="badge badge-warn">Clarifying</span>;
    case 'DRAFT':
    default:
      return <span className="badge badge-info">Draft</span>;
  }
}

function renderPoBadge(poStatus) {
  if (!poStatus) return null;
  switch (poStatus) {
    case 'DELIVERED':
      return <span className="badge badge-ok">PO: Delivered</span>;
    case 'SHIPPED':
      return <span className="badge badge-info">PO: Shipped</span>;
    case 'CONFIRMED':
      return <span className="badge badge-ok">PO: Confirmed</span>;
    case 'PAYMENT_FAILED':
      return <span className="badge badge-error">PO: Pay Failed</span>;
    case 'PLACED':
      return <span className="badge badge-info">PO: Placed</span>;
    case 'DRAFT':
    default:
      return <span className="badge badge-warn">PO: Draft</span>;
  }
}

function formatShortTime(isoString) {
  if (!isoString) return '';
  try {
    const dt = new Date(isoString);
    return dt.toLocaleString('en-IN', {
      month: 'short',
      day: 'numeric',
      hour: '2-digit',
      minute: '2-digit',
    });
  } catch {
    return '';
  }
}

export default function ConversationSidebar({
  conversations,
  activeConversationId,
  loadingList,
  creatingNew,
  isBusy = false,
  onSelectConversation,
  onCreateConversation,
  onRefreshList,
  onOpenHistory,
}) {
  return (
    <aside className="sidebar-card" aria-label="Saved Procurement Sessions">
      <div className="sidebar-header">
        <div className="sidebar-title-row">
          <h2>Procurement Sessions</h2>
          <button
            type="button"
            className="btn-link-subtle"
            onClick={onRefreshList}
            disabled={loadingList || isBusy}
            title="Refresh saved conversations"
          >
            {loadingList ? 'Syncing...' : 'Refresh'}
          </button>
        </div>

        <button
          type="button"
          className="btn-primary"
          onClick={onCreateConversation}
          disabled={creatingNew || isBusy}
        >
          {creatingNew ? 'Creating Session...' : '+ New Procurement Request'}
        </button>

        {onOpenHistory && (
          <button
            type="button"
            className="btn-secondary"
            style={{ width: '100%' }}
            onClick={onOpenHistory}
            disabled={isBusy}
          >
            View Procurement History &amp; Orders
          </button>
        )}
      </div>

      {loadingList && conversations.length === 0 ? (
        <div style={{ padding: '1.25rem', fontSize: '0.84rem', color: 'var(--color-text-secondary)' }}>
          Loading saved procurement sessions...
        </div>
      ) : conversations.length === 0 ? (
        <div style={{ padding: '1.25rem', fontSize: '0.84rem', color: 'var(--color-text-secondary)' }}>
          No procurement sessions yet. Click <strong>+ New Procurement Request</strong> or enter a prompt to begin.
        </div>
      ) : (
        <ul className="conversation-list">
          {conversations.map((conv) => {
            const isActive = conv.id === activeConversationId;
            return (
              <li key={conv.id}>
                <button
                  type="button"
                  className={`conversation-item ${isActive ? 'conversation-item-active' : ''}`}
                  onClick={() => onSelectConversation(conv.id)}
                  disabled={isBusy}
                >
                  <div className="conv-item-title" title={conv.title}>
                    {conv.title || 'New Procurement Conversation'}
                  </div>
                  <div className="conv-item-meta">
                    {renderStatusBadge(conv.latest_request_status)}
                    {conv.has_purchase_order && renderPoBadge(conv.latest_po_status)}
                    {conv.item_summary && (
                      <span
                        style={{
                          maxWidth: '110px',
                          overflow: 'hidden',
                          textOverflow: 'ellipsis',
                          whiteSpace: 'nowrap',
                          fontWeight: 600,
                        }}
                        title={conv.item_summary}
                      >
                        {conv.item_summary}
                      </span>
                    )}
                  </div>
                  {conv.has_purchase_order && conv.latest_po_number && (
                    <div
                      className="font-mono"
                      style={{
                        fontSize: '0.7rem',
                        color: 'var(--primary)',
                        fontWeight: 600,
                        marginTop: '0.1rem',
                      }}
                    >
                      {conv.latest_po_number}
                    </div>
                  )}
                  <div
                    style={{
                      fontSize: '0.7rem',
                      color: 'var(--color-text-secondary)',
                      marginTop: '0.1rem',
                    }}
                  >
                    Updated {formatShortTime(conv.updated_at)}
                  </div>
                </button>
              </li>
            );
          })}
        </ul>
      )}
    </aside>
  );
}
