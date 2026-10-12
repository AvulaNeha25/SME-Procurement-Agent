import React, { useState, useEffect, useCallback } from 'react';
import { fetchProcurementHistory } from '../api/client';

const formatINR = (amount) => {
  if (amount === null || amount === undefined || amount === '') return '—';
  const num = Number(amount);
  if (Number.isNaN(num)) return `₹${amount}`;
  return new Intl.NumberFormat('en-IN', {
    style: 'currency',
    currency: 'INR',
    minimumFractionDigits: 2,
  }).format(num);
};

function renderPoStatusBadge(status) {
  if (!status) {
    return <span className="tag tag-inactive">No PO Created</span>;
  }
  switch (status) {
    case 'DELIVERED':
      return <span className="badge badge-ok">DELIVERED</span>;
    case 'SHIPPED':
      return <span className="badge badge-info">SHIPPED</span>;
    case 'CONFIRMED':
      return <span className="badge badge-ok">CONFIRMED</span>;
    case 'PAYMENT_FAILED':
      return <span className="badge badge-error">PAYMENT FAILED</span>;
    case 'PLACED':
      return <span className="badge badge-info">PLACED</span>;
    case 'DRAFT':
    default:
      return <span className="badge badge-warn">DRAFT</span>;
  }
}

function renderReqStatusBadge(status) {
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

export default function ProcurementHistoryPanel({
  backendOnline,
  onReopenConversation,
}) {
  const [historyData, setHistoryData] = useState({
    total_conversations: 0,
    total_purchase_orders: 0,
    entries: [],
  });
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState(null);

  const loadHistory = useCallback(async () => {
    if (!backendOnline) return;
    setLoading(true);
    setError(null);
    try {
      const res = await fetchProcurementHistory();
      setHistoryData({
        total_conversations: res?.total_conversations || 0,
        total_purchase_orders: res?.total_purchase_orders || 0,
        entries: Array.isArray(res?.entries) ? res.entries : [],
      });
    } catch (err) {
      setError(err.message || 'Failed to load procurement history from PostgreSQL.');
    } finally {
      setLoading(false);
    }
  }, [backendOnline]);

  useEffect(() => {
    loadHistory();
  }, [loadHistory]);

  const entries = historyData.entries || [];
  const deliveredCount = entries.filter((e) => e.po_status === 'DELIVERED').length;
  const shippedCount = entries.filter((e) => e.po_status === 'SHIPPED').length;
  const confirmedCount = entries.filter(
    (e) =>
      e.po_status === 'CONFIRMED' ||
      e.po_status === 'SHIPPED' ||
      e.po_status === 'DELIVERED'
  ).length;

  return (
    <section
      className="inventory-card"
      aria-label="Procurement History & Order Tracking Summary"
    >
      <div className="inventory-header">
        <div>
          <div style={{ display: 'flex', alignItems: 'center', gap: '0.6rem', flexWrap: 'wrap' }}>
            <h2>Procurement History &amp; Order Lifecycle Registry</h2>
            <span className="badge badge-info">Audit Registry</span>
          </div>
          <p className="subtitle">
            Read-only PostgreSQL registry of saved procurement conversations, purchase orders, simulated payments, and fulfillment timelines
          </p>
        </div>

        <div>
          <button
            type="button"
            className="btn-secondary"
            onClick={loadHistory}
            disabled={loading || !backendOnline}
          >
            {loading ? 'Refreshing History...' : 'Refresh History'}
          </button>
        </div>
      </div>

      {error && (
        <div
          className="alert-banner alert-error"
          style={{ marginTop: 0, marginBottom: '1rem' }}
          role="alert"
        >
          <strong>History Notice:</strong> {error}
        </div>
      )}

      <div className="po-summary-grid" style={{ marginBottom: '1.25rem' }}>
        <div className="po-meta-card">
          <span className="rec-metric-label">Saved Procurement Sessions</span>
          <div className="font-mono" style={{ fontSize: '1.2rem', fontWeight: 700, marginTop: '0.2rem' }}>
            {historyData.total_conversations}
          </div>
          <div style={{ fontSize: '0.75rem', color: 'var(--text-muted)', marginTop: '0.15rem' }}>
            Persisted in PostgreSQL
          </div>
        </div>

        <div className="po-meta-card">
          <span className="rec-metric-label">Total Purchase Orders</span>
          <div className="font-mono" style={{ fontSize: '1.2rem', fontWeight: 700, marginTop: '0.2rem' }}>
            {historyData.total_purchase_orders}
          </div>
          <div style={{ fontSize: '0.75rem', color: 'var(--text-muted)', marginTop: '0.15rem' }}>
            Approved POs across sessions
          </div>
        </div>

        <div className="po-meta-card">
          <span className="rec-metric-label">Paid &amp; Confirmed Orders</span>
          <div
            className="font-mono"
            style={{ fontSize: '1.2rem', fontWeight: 700, color: 'var(--primary)', marginTop: '0.2rem' }}
          >
            {confirmedCount}
          </div>
          <div style={{ fontSize: '0.75rem', color: 'var(--text-muted)', marginTop: '0.15rem' }}>
            In Transit (SHIPPED): {shippedCount}
          </div>
        </div>

        <div className="po-meta-card po-meta-card-highlight">
          <span className="rec-metric-label">Delivered &amp; Fulfilled Orders</span>
          <div
            className="font-mono"
            style={{ fontSize: '1.2rem', fontWeight: 700, color: 'var(--ok-text)', marginTop: '0.2rem' }}
          >
            {deliveredCount}
          </div>
          <div style={{ fontSize: '0.75rem', color: 'var(--text-muted)', marginTop: '0.15rem' }}>
            Completed end-to-end lifecycle
          </div>
        </div>
      </div>

      {loading && entries.length === 0 ? (
        <div className="state-box">Loading procurement history from PostgreSQL...</div>
      ) : entries.length === 0 ? (
        <div className="state-box">
          No procurement conversations recorded yet. Start a procurement session in the Workspace tab.
        </div>
      ) : (
        <div className="table-wrapper">
          <table className="offers-table">
            <thead>
              <tr>
                <th>Session &amp; Updated</th>
                <th>Requested Item &amp; Destination</th>
                <th>Req. Status</th>
                <th>Purchase Order &amp; Supplier</th>
                <th>Order Value (INR)</th>
                <th>PO Status &amp; Timeline</th>
                <th>Simulated Payment</th>
                <th>Workspace Action</th>
              </tr>
            </thead>
            <tbody>
              {entries.map((entry) => {
                const timelineText =
                  Array.isArray(entry.status_timeline_summary) &&
                  entry.status_timeline_summary.length > 0
                    ? entry.status_timeline_summary.join(' → ')
                    : '—';
                return (
                  <tr key={entry.conversation_id}>
                    <td>
                      <div className="font-medium" style={{ maxWidth: '220px' }}>
                        {entry.conversation_title || 'Procurement Session'}
                      </div>
                      <div style={{ fontSize: '0.73rem', color: 'var(--text-muted)', marginTop: '0.15rem' }}>
                        Updated:{' '}
                        {entry.conversation_updated_at
                          ? new Date(entry.conversation_updated_at).toLocaleString('en-IN')
                          : '—'}
                      </div>
                    </td>
                    <td>
                      {entry.item_name ? (
                        <div>
                          <strong>
                            {entry.quantity ? `${entry.quantity} × ` : ''}
                            {entry.item_name}
                          </strong>
                          <div style={{ fontSize: '0.75rem', color: 'var(--text-muted)' }}>
                            {entry.delivery_location
                              ? `Dest: ${entry.delivery_location}`
                              : 'Location pending'}
                            {entry.delivery_deadline_days
                              ? ` • ≤ ${entry.delivery_deadline_days} days`
                              : ''}
                          </div>
                        </div>
                      ) : (
                        <span className="req-field-empty">Draft / Unspecified</span>
                      )}
                    </td>
                    <td>{renderReqStatusBadge(entry.request_status)}</td>
                    <td>
                      {entry.po_number ? (
                        <div>
                          <span className="tag tag-active font-mono">{entry.po_number}</span>
                          <div style={{ fontSize: '0.8rem', fontWeight: 600, marginTop: '0.2rem' }}>
                            {entry.supplier_name || 'Approved Supplier'}
                          </div>
                        </div>
                      ) : (
                        <span style={{ fontSize: '0.8rem', color: 'var(--text-muted)' }}>
                          {entry.recommendation_decision === 'REJECTED'
                            ? 'Recommendations Rejected (No PO)'
                            : 'No PO Generated'}
                        </span>
                      )}
                    </td>
                    <td className="font-mono">
                      {entry.total_amount !== null && entry.total_amount !== undefined ? (
                        <strong>{formatINR(entry.total_amount)}</strong>
                      ) : (
                        '—'
                      )}
                    </td>
                    <td>
                      <div>{renderPoStatusBadge(entry.po_status)}</div>
                      {entry.po_number && (
                        <div
                          className="font-mono"
                          style={{
                            fontSize: '0.71rem',
                            color: 'var(--text-muted)',
                            marginTop: '0.25rem',
                            maxWidth: '210px',
                          }}
                        >
                          {timelineText}
                        </div>
                      )}
                    </td>
                    <td>
                      {entry.latest_payment_status ? (
                        <div>
                          <span
                            className={`badge ${
                              entry.latest_payment_status === 'SUCCESS'
                                ? 'badge-ok'
                                : 'badge-error'
                            }`}
                          >
                            {entry.latest_payment_status} ({entry.payment_attempts_count} attempt
                            {entry.payment_attempts_count === 1 ? '' : 's'})
                          </span>
                          {entry.latest_payment_reference && (
                            <div
                              className="font-mono"
                              style={{
                                fontSize: '0.71rem',
                                color: 'var(--text-muted)',
                                marginTop: '0.2rem',
                              }}
                            >
                              {entry.latest_payment_reference}
                            </div>
                          )}
                        </div>
                      ) : (
                        <span style={{ fontSize: '0.78rem', color: 'var(--text-muted)' }}>—</span>
                      )}
                    </td>
                    <td>
                      <button
                        type="button"
                        className="btn-xs-selected"
                        onClick={() =>
                          onReopenConversation && onReopenConversation(entry.conversation_id)
                        }
                      >
                        Reopen in Workspace
                      </button>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}
