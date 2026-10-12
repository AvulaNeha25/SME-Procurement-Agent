import React, { useState, useEffect } from 'react';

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

function renderOrderStatusBadge(status) {
  switch (status) {
    case 'DELIVERED':
      return <span className="badge badge-ok">DELIVERED (Fulfilled)</span>;
    case 'SHIPPED':
      return <span className="badge badge-info">SHIPPED (In Transit)</span>;
    case 'CONFIRMED':
      return <span className="badge badge-ok">CONFIRMED (Paid)</span>;
    case 'PLACED':
      return <span className="badge badge-info">PLACED (Awaiting Payment)</span>;
    case 'PAYMENT_FAILED':
      return <span className="badge badge-error">PAYMENT FAILED (Retry Available)</span>;
    case 'DRAFT':
    default:
      return <span className="badge badge-warn">DRAFT (Awaiting Placement Confirmation)</span>;
  }
}

const LIFECYCLE_STEPS = [
  { key: 'DRAFT', label: '1. PO Draft' },
  { key: 'PLACED', label: '2. Order Placed' },
  { key: 'CONFIRMED', label: '3. Paid & Confirmed' },
  { key: 'SHIPPED', label: '4. Shipped (Simulated)' },
  { key: 'DELIVERED', label: '5. Delivered (Fulfilled)' },
];

function getStepIndex(status) {
  switch (status) {
    case 'DRAFT':
      return 0;
    case 'PLACED':
    case 'PAYMENT_FAILED':
      return 1;
    case 'CONFIRMED':
      return 2;
    case 'SHIPPED':
      return 3;
    case 'DELIVERED':
      return 4;
    default:
      return 0;
  }
}

function renderPaymentStatusBadge(status) {
  if (status === 'SUCCESS') {
    return <span className="badge badge-ok">SUCCESS</span>;
  }
  if (status === 'FAILED') {
    return <span className="badge badge-error">FAILED</span>;
  }
  return <span className="badge badge-warn">{status}</span>;
}

export default function PurchaseOrderPanel({
  conversationId,
  purchaseOrder,
  placingOrder,
  simulatingPayment,
  advancingTracking = false,
  orderActionError,
  onPlaceOrder,
  onSimulatePayment,
  onAdvanceTracking,
}) {
  const poId = purchaseOrder?.id || null;
  const [confirmPlacementChecked, setConfirmPlacementChecked] = useState(false);
  const [placementNotes, setPlacementNotes] = useState('');
  const [paymentMethod, setPaymentMethod] = useState(
    'Simulated NEFT / Corporate Bank Transfer'
  );
  const [failureReasonInput, setFailureReasonInput] = useState(
    'Simulated bank gateway timeout during prototype test'
  );
  const [trackingNotes, setTrackingNotes] = useState('');

  useEffect(() => {
    setConfirmPlacementChecked(false);
    setPlacementNotes('');
    setTrackingNotes('');
  }, [poId, purchaseOrder?.status]);

  if (!conversationId || !purchaseOrder || !purchaseOrder.id) {
    return null;
  }

  const snapData = purchaseOrder.snapshot_data || purchaseOrder.order_details || {};
  const lineItems = Array.isArray(snapData.line_items) ? snapData.line_items : [];
  const payments = Array.isArray(purchaseOrder.payments) ? purchaseOrder.payments : [];
  const statusHistory = Array.isArray(purchaseOrder.status_history)
    ? purchaseOrder.status_history
    : [];

  const isDraft = purchaseOrder.status === 'DRAFT';
  const canSimulatePayment =
    purchaseOrder.status === 'PLACED' || purchaseOrder.status === 'PAYMENT_FAILED';
  const isConfirmed = purchaseOrder.status === 'CONFIRMED';
  const isShipped = purchaseOrder.status === 'SHIPPED';
  const isDelivered = purchaseOrder.status === 'DELIVERED';
  const isPostPaymentLifecycle = isConfirmed || isShipped || isDelivered;
  const activeStepIdx = getStepIndex(purchaseOrder.status);

  const successfulPayment = payments.find((p) => p.status === 'SUCCESS') || null;

  const handlePlaceSubmit = (e) => {
    e.preventDefault();
    if (!isDraft || !confirmPlacementChecked || placingOrder || !onPlaceOrder) return;
    onPlaceOrder(purchaseOrder.id, {
      confirm_order_placement: true,
      placement_notes: placementNotes.trim() || null,
    });
  };

  const handleSimulateOutcome = (outcome) => {
    if (!canSimulatePayment || simulatingPayment || !onSimulatePayment) return;
    onSimulatePayment(purchaseOrder.id, {
      payment_method: paymentMethod,
      simulated_outcome: outcome,
      failure_reason:
        outcome === 'FAILED'
          ? failureReasonInput.trim() || 'Simulated payment gateway decline'
          : null,
    });
  };

  const handleAdvanceTrackingClick = (targetStatus) => {
    if (advancingTracking || !onAdvanceTracking) return;
    onAdvanceTracking(purchaseOrder.id, {
      target_status: targetStatus,
      tracking_notes: trackingNotes.trim() || null,
    });
  };

  return (
    <section
      className="inventory-card po-panel"
      aria-label="Purchase Order Management & Simulated Payment"
    >
      <div className="inventory-header">
        <div>
          <div style={{ display: 'flex', alignItems: 'center', gap: '0.6rem', flexWrap: 'wrap' }}>
            <h2>Purchase Order Management, Simulated Payment &amp; Order Tracking</h2>
            <span className="badge badge-info">Order &amp; Fulfillment</span>
            {renderOrderStatusBadge(purchaseOrder.status)}
            <span className="tag tag-active font-mono">{purchaseOrder.po_number}</span>
          </div>
          <p className="subtitle">
            Explicit two-step order placement, simulated payment verification, simulated fulfillment tracking, and persistent PostgreSQL audit trail
          </p>
        </div>

        <div style={{ fontSize: '0.78rem', color: 'var(--text-muted)', textAlign: 'right' }}>
          <div>
            Created: <strong>{new Date(purchaseOrder.created_at).toLocaleString('en-IN')}</strong>
          </div>
          {snapData.placed_at && (
            <div>
              Placed: <strong>{new Date(snapData.placed_at).toLocaleString('en-IN')}</strong>
            </div>
          )}
          {snapData.confirmed_at && (
            <div>
              Confirmed: <strong>{new Date(snapData.confirmed_at).toLocaleString('en-IN')}</strong>
            </div>
          )}
          {snapData.shipped_at && (
            <div>
              Shipped: <strong>{new Date(snapData.shipped_at).toLocaleString('en-IN')}</strong>
            </div>
          )}
          {snapData.delivered_at && (
            <div>
              Delivered: <strong>{new Date(snapData.delivered_at).toLocaleString('en-IN')}</strong>
            </div>
          )}
        </div>
      </div>

      {/* Visual 5-Step Order Lifecycle Progress Stepper */}
      <div className="po-lifecycle-stepper" aria-label="Purchase Order Lifecycle Progress">
        {LIFECYCLE_STEPS.map((step, idx) => {
          const isCompleted = idx < activeStepIdx || isDelivered;
          const isCurrent = idx === activeStepIdx && !isDelivered;
          const isPaymentFailedStep =
            idx === 1 && purchaseOrder.status === 'PAYMENT_FAILED';
          return (
            <div
              key={step.key}
              className={`po-stepper-item ${
                isCompleted
                  ? 'po-stepper-completed'
                  : isPaymentFailedStep
                  ? 'po-stepper-failed'
                  : isCurrent
                  ? 'po-stepper-current'
                  : ''
              }`}
            >
              <span className="po-stepper-dot">
                {isCompleted ? '✓' : isPaymentFailedStep ? '!' : idx + 1}
              </span>
              <span className="po-stepper-label">
                {isPaymentFailedStep ? '2. Payment Retry Required' : step.label}
              </span>
            </div>
          );
        })}
      </div>

      {orderActionError && (
        <div
          className="alert-banner alert-error"
          style={{ marginTop: 0, marginBottom: '1rem' }}
          role="alert"
        >
          <strong>Purchase Order / Payment Notice:</strong> {orderActionError}
        </div>
      )}

      {/* Top Metadata Grid */}
      <div className="po-summary-grid">
        <div className="po-meta-card">
          <span className="rec-metric-label">Purchase Order Reference</span>
          <div className="font-mono" style={{ fontSize: '1.05rem', fontWeight: 600, marginTop: '0.2rem' }}>
            {purchaseOrder.po_number}
          </div>
          <div style={{ fontSize: '0.76rem', color: 'var(--text-muted)', marginTop: '0.25rem' }}>
            {snapData.is_top_recommended === false
              ? `Approved Eligible Alternative (Rank #${snapData.selected_offer_rank || '—'})`
              : 'Approved #1 Recommended Supplier Offer'}
          </div>
        </div>

        <div className="po-meta-card">
          <span className="rec-metric-label">Approved Supplier</span>
          <div style={{ fontSize: '0.96rem', fontWeight: 600, marginTop: '0.2rem' }}>
            {purchaseOrder.supplier_name || snapData.supplier_name}
          </div>
          <div style={{ fontSize: '0.76rem', color: 'var(--text-muted)', marginTop: '0.2rem' }}>
            {snapData.supplier_contact_email
              ? `${snapData.supplier_contact_email} • `
              : ''}
            Rating: {snapData.supplier_rating || '—'} / 5.00
          </div>
        </div>

        <div className="po-meta-card">
          <span className="rec-metric-label">Buyer &amp; Delivery Destination</span>
          <div style={{ fontSize: '0.92rem', fontWeight: 600, marginTop: '0.2rem' }}>
            {snapData.delivery_location || '—'}
          </div>
          <div style={{ fontSize: '0.76rem', color: 'var(--text-muted)', marginTop: '0.2rem' }}>
            {snapData.buyer_name || 'SME Procurement Buyer'} ({snapData.buyer_email || 'procurement@sme.local'})
          </div>
        </div>

        <div className="po-meta-card">
          <span className="rec-metric-label">Delivery Schedule &amp; Lead Time</span>
          <div className="font-mono" style={{ fontSize: '0.95rem', fontWeight: 600, marginTop: '0.2rem' }}>
            {snapData.delivery_days ?? '—'} days (Target: {snapData.requested_deadline_days ?? '—'} days)
          </div>
          <div style={{ fontSize: '0.76rem', color: 'var(--text-muted)', marginTop: '0.2rem' }}>
            Simulated Stock Verified: {snapData.available_stock_at_approval ?? '—'} units available
          </div>
        </div>

        <div className="po-meta-card po-meta-card-highlight">
          <span className="rec-metric-label">Total Purchase Order Value (INR)</span>
          <div className="font-mono" style={{ fontSize: '1.15rem', fontWeight: 700, color: 'var(--ok-text)', marginTop: '0.2rem' }}>
            {formatINR(purchaseOrder.total_amount)}
          </div>
          <div style={{ fontSize: '0.75rem', color: 'var(--text-muted)', marginTop: '0.2rem' }}>
            Currency: {purchaseOrder.currency || 'INR'} &bull; Zero Hidden Fees
          </div>
        </div>
      </div>

      {/* Line Items Table */}
      <div className="table-wrapper" style={{ marginTop: '1rem', marginBottom: '1rem' }}>
        <table className="offers-table">
          <thead>
            <tr>
              <th>Line #</th>
              <th>Product &amp; Brand</th>
              <th>Category</th>
              <th>Unit Price (INR)</th>
              <th>Ordered Quantity</th>
              <th>Delivery Lead Time</th>
              <th>Line Total (INR)</th>
            </tr>
          </thead>
          <tbody>
            {lineItems.map((item, idx) => (
              <tr key={item.product_id || idx}>
                <td className="font-mono">{item.line_number || idx + 1}</td>
                <td>
                  <div className="font-medium">
                    {item.item_description || item.product_name || snapData.product_name}
                  </div>
                  {(item.brand || item.product_brand || snapData.product_brand) && (
                    <div style={{ fontSize: '0.75rem', color: 'var(--text-muted)' }}>
                      Brand: {item.brand || item.product_brand || snapData.product_brand}
                    </div>
                  )}
                </td>
                <td>{item.category || item.product_category || snapData.product_category || '—'}</td>
                <td className="font-mono">{formatINR(item.unit_price)}</td>
                <td className="font-mono">
                  <strong>{item.quantity}</strong> units
                </td>
                <td className="font-mono">
                  {item.delivery_days ?? snapData.delivery_days ?? '—'} days
                </td>
                <td className="font-mono">
                  <strong>{formatINR(item.line_total)}</strong>
                </td>
              </tr>
            ))}
          </tbody>
          <tfoot>
            <tr style={{ backgroundColor: '#f8fafc' }}>
              <td colSpan={6} style={{ textAlign: 'right', fontWeight: 600 }}>
                Subtotal ({lineItems.reduce((acc, it) => acc + (Number(it.quantity) || 0), 0)} units):
              </td>
              <td className="font-mono" style={{ fontWeight: 600 }}>
                {formatINR(snapData.subtotal_amount || purchaseOrder.total_amount)}
              </td>
            </tr>
            <tr style={{ backgroundColor: '#f8fafc' }}>
              <td colSpan={6} style={{ textAlign: 'right', fontSize: '0.82rem', color: 'var(--text-muted)' }}>
                Platform / Processing Fees (Prototype):
              </td>
              <td className="font-mono" style={{ fontSize: '0.82rem', color: 'var(--text-muted)' }}>
                {formatINR(snapData.fees_amount || '0.00')}
              </td>
            </tr>
            <tr style={{ backgroundColor: '#f0fdf4' }}>
              <td colSpan={6} style={{ textAlign: 'right', fontWeight: 700 }}>
                Total Payable Purchase Order Amount (INR):
              </td>
              <td className="font-mono" style={{ fontWeight: 700, color: 'var(--ok-text)', fontSize: '1rem' }}>
                {formatINR(purchaseOrder.total_amount)}
              </td>
            </tr>
          </tfoot>
        </table>
      </div>

      {/* Simulated Inventory Notice */}
      <div className="po-disclaimer-strip">
        <strong>Simulated Prototype Inventory Policy:</strong> Supplier active status and catalog stock (
        {snapData.available_stock_at_approval ?? '—'} units) are verified live at both recommendation approval and official order placement, while catalog quantities remain preserved for repeatable prototype demonstrations.
      </div>

      {/* GATE 2: Separate Explicit Order Placement Confirmation (Only when status === DRAFT) */}
      {isDraft && (
        <form
          className="po-stage-card po-stage-draft"
          onSubmit={handlePlaceSubmit}
          aria-label="Official Purchase Order Placement Gate"
        >
          <div className="po-stage-header">
            <div>
              <div style={{ display: 'flex', alignItems: 'center', gap: '0.5rem', flexWrap: 'wrap' }}>
                <h3 style={{ margin: 0, fontSize: '1rem' }}>
                  Step 2: Explicit Purchase Order Placement Confirmation
                </h3>
                <span className="badge badge-warn">Placement Confirmation — Action Required</span>
              </div>
              <p style={{ margin: '0.25rem 0 0', fontSize: '0.84rem', color: 'var(--text-muted)' }}>
                Your Purchase Order is currently in <strong>DRAFT</strong> status. Review the line items and total INR value above, then explicitly confirm order placement to transition the PO to <strong>PLACED</strong> and unlock simulated payment.
              </p>
            </div>
          </div>

          <label className="po-checkbox-row" htmlFor={`confirm-place-${purchaseOrder.id}`}>
            <input
              id={`confirm-place-${purchaseOrder.id}`}
              type="checkbox"
              checked={confirmPlacementChecked}
              onChange={(e) => setConfirmPlacementChecked(e.target.checked)}
              disabled={placingOrder}
            />
            <span>
              I explicitly confirm placement of Purchase Order{' '}
              <strong>{purchaseOrder.po_number}</strong> with{' '}
              <strong>{purchaseOrder.supplier_name || snapData.supplier_name}</strong> for a total of{' '}
              <strong>{formatINR(purchaseOrder.total_amount)}</strong>.
            </span>
          </label>

          <div className="form-group">
            <label htmlFor={`place-notes-${purchaseOrder.id}`}>
              <span>Order Placement Instruction / Audit Note (Optional)</span>
            </label>
            <input
              id={`place-notes-${purchaseOrder.id}`}
              type="text"
              className="form-input"
              placeholder="e.g., Deliver to reception desk during business hours"
              value={placementNotes}
              onChange={(e) => setPlacementNotes(e.target.value)}
              disabled={placingOrder}
            />
          </div>

          <div>
            <button
              type="submit"
              className="btn-primary"
              disabled={!confirmPlacementChecked || placingOrder}
            >
              {placingOrder
                ? 'Placing Official Purchase Order...'
                : `Place Official Purchase Order (${purchaseOrder.po_number})`}
            </button>
          </div>
        </form>
      )}

      {/* GATE 3: Simulated Payment Console (Only when status === PLACED or PAYMENT_FAILED) */}
      {canSimulatePayment && (
        <div
          className="po-stage-card po-stage-payment"
          role="region"
          aria-label="Simulated Payment Execution Console"
        >
          <div className="po-stage-header">
            <div>
              <div style={{ display: 'flex', alignItems: 'center', gap: '0.5rem', flexWrap: 'wrap' }}>
                <h3 style={{ margin: 0, fontSize: '1rem' }}>
                  Step 3: Simulated Payment Execution Console
                </h3>
                <span className="badge badge-info">
                  SIMULATED PAYMENT — PROTOTYPE ONLY (NO REAL MONEY)
                </span>
              </div>
              <p style={{ margin: '0.25rem 0 0', fontSize: '0.84rem', color: 'var(--text-muted)' }}>
                This console simulates payment settlement for Purchase Order{' '}
                <strong>{purchaseOrder.po_number}</strong> ({formatINR(purchaseOrder.total_amount)}). No real bank, UPI, or card gateway is contacted.
              </p>
            </div>
          </div>

          {purchaseOrder.status === 'PAYMENT_FAILED' && (
            <div className="alert-banner alert-error" style={{ margin: 0 }}>
              <strong>Previous Simulated Payment Failed — Retry Enabled:</strong> The Purchase Order is currently in{' '}
              <code>PAYMENT_FAILED</code> status. You may retry and simulate a successful payment below to confirm the order.
            </div>
          )}

          <div className="form-row-2col">
            <div className="form-group">
              <label htmlFor={`sim-pay-method-${purchaseOrder.id}`}>
                <span>Simulated Payment Method</span>
              </label>
              <select
                id={`sim-pay-method-${purchaseOrder.id}`}
                className="form-select"
                value={paymentMethod}
                onChange={(e) => setPaymentMethod(e.target.value)}
                disabled={simulatingPayment}
              >
                <option value="Simulated NEFT / Corporate Bank Transfer">
                  Simulated NEFT / Corporate Bank Transfer
                </option>
                <option value="Simulated Instant B2B UPI">
                  Simulated Instant B2B UPI
                </option>
                <option value="Simulated Corporate Procurement Card">
                  Simulated Corporate Procurement Card
                </option>
              </select>
            </div>

            <div className="form-group">
              <label htmlFor={`sim-fail-reason-${purchaseOrder.id}`}>
                <span>Simulated Failure Reason (Used only when clicking Simulate Payment Failure)</span>
              </label>
              <input
                id={`sim-fail-reason-${purchaseOrder.id}`}
                type="text"
                className="form-input"
                value={failureReasonInput}
                onChange={(e) => setFailureReasonInput(e.target.value)}
                disabled={simulatingPayment}
              />
            </div>
          </div>

          <div className="decision-action-row">
            <button
              type="button"
              className="btn-primary"
              disabled={simulatingPayment}
              onClick={() => handleSimulateOutcome('SUCCESS')}
            >
              {simulatingPayment
                ? 'Processing Simulated Payment...'
                : `Simulate Payment Success (${formatINR(purchaseOrder.total_amount)}) & Confirm Order`}
            </button>

            <button
              type="button"
              className="btn-danger-outline"
              disabled={simulatingPayment}
              onClick={() => handleSimulateOutcome('FAILED')}
            >
              Simulate Payment Failure (Test Error &amp; Retry)
            </button>
          </div>
        </div>
      )}

      {/* Confirmed / Shipped / Delivered Order Banner */}
      {isPostPaymentLifecycle && (
        <div
          className="confirmed-banner"
          style={{ marginTop: '1rem', marginBottom: '1rem' }}
          role="status"
          aria-label="Purchase Order Confirmed"
        >
          <strong>
            {isDelivered
              ? `Purchase Order ${purchaseOrder.po_number} Fulfilled & Delivered`
              : isShipped
              ? `Purchase Order ${purchaseOrder.po_number} Confirmed & In Simulated Transit (SHIPPED)`
              : `Purchase Order ${purchaseOrder.po_number} Confirmed & Simulated Payment Settled`}
          </strong>
          <div>
            Current Status: <code>{purchaseOrder.status}</code> &bull; Amount Settled:{' '}
            <strong>{formatINR(purchaseOrder.total_amount)}</strong>
            {successfulPayment ? (
              <>
                {' '}
                &bull; Demo Transaction Ref: <code>{successfulPayment.demo_reference}</code> &bull; Paid At:{' '}
                {new Date(successfulPayment.created_at).toLocaleString('en-IN')}
              </>
            ) : null}
          </div>
        </div>
      )}

      {/* GATE 4 (Module 6): Simulated Fulfillment & Order Tracking Console */}
      {isPostPaymentLifecycle && (
        <div
          id="po-tracking-section"
          className="po-stage-card po-stage-tracking"
          role="region"
          aria-label="Simulated Order Fulfillment and Tracking Console"
        >
          <div className="po-stage-header">
            <div>
              <div style={{ display: 'flex', alignItems: 'center', gap: '0.5rem', flexWrap: 'wrap' }}>
                <h3 style={{ margin: 0, fontSize: '1rem' }}>
                  Step 4: Simulated Order Fulfillment &amp; Delivery Tracking
                </h3>
                <span className="badge badge-info">
                  SIMULATED TRACKING — PROTOTYPE ONLY (NO EXTERNAL CARRIER)
                </span>
              </div>
              <p style={{ margin: '0.25rem 0 0', fontSize: '0.84rem', color: 'var(--text-muted)' }}>
                Advance post-payment fulfillment strictly one stage at a time (
                <code>CONFIRMED &rarr; SHIPPED &rarr; DELIVERED</code>) to verify chronological status persistence in PostgreSQL.
              </p>
            </div>
          </div>

          <div className="po-tracking-milestones">
            <div className="po-tracking-milestone">
              <span className="rec-metric-label">1. Payment Confirmed</span>
              <div className="font-mono" style={{ fontSize: '0.84rem', fontWeight: 600 }}>
                {snapData.confirmed_at
                  ? new Date(snapData.confirmed_at).toLocaleString('en-IN')
                  : 'Confirmed'}
              </div>
            </div>
            <div className="po-tracking-milestone">
              <span className="rec-metric-label">2. Simulated Dispatch (SHIPPED)</span>
              <div className="font-mono" style={{ fontSize: '0.84rem', fontWeight: 600 }}>
                {snapData.shipped_at
                  ? new Date(snapData.shipped_at).toLocaleString('en-IN')
                  : 'Pending Dispatch'}
              </div>
            </div>
            <div className="po-tracking-milestone">
              <span className="rec-metric-label">3. Simulated Receipt (DELIVERED)</span>
              <div className="font-mono" style={{ fontSize: '0.84rem', fontWeight: 600 }}>
                {snapData.delivered_at
                  ? new Date(snapData.delivered_at).toLocaleString('en-IN')
                  : 'Pending Delivery'}
              </div>
            </div>
          </div>

          {snapData.tracking_notes && (
            <div style={{ fontSize: '0.82rem', color: 'var(--text-main)' }}>
              <strong>Latest Tracking Note:</strong> {snapData.tracking_notes}
            </div>
          )}

          {!isDelivered ? (
            <>
              <div className="form-group">
                <label htmlFor={`tracking-notes-${purchaseOrder.id}`}>
                  <span>
                    {isConfirmed
                      ? 'Simulated Shipment / Dispatch Note (Optional)'
                      : 'Simulated Delivery Receipt Note (Optional)'}
                  </span>
                </label>
                <input
                  id={`tracking-notes-${purchaseOrder.id}`}
                  type="text"
                  className="form-input"
                  placeholder={
                    isConfirmed
                      ? `e.g., Dispatched from ${purchaseOrder.supplier_name || 'supplier'} warehouse toward ${snapData.delivery_location || 'destination'}`
                      : `e.g., Received and inspected all ${lineItems[0]?.quantity || ''} units at ${snapData.delivery_location || 'buyer site'}`
                  }
                  value={trackingNotes}
                  onChange={(e) => setTrackingNotes(e.target.value)}
                  disabled={advancingTracking}
                />
              </div>

              <div className="decision-action-row">
                {isConfirmed && (
                  <button
                    type="button"
                    className="btn-primary"
                    disabled={advancingTracking}
                    onClick={() => handleAdvanceTrackingClick('SHIPPED')}
                  >
                    {advancingTracking
                      ? 'Updating Tracking to SHIPPED...'
                      : `Advance Simulated Order to SHIPPED (${purchaseOrder.po_number})`}
                  </button>
                )}

                {isShipped && (
                  <button
                    type="button"
                    className="btn-primary"
                    disabled={advancingTracking}
                    onClick={() => handleAdvanceTrackingClick('DELIVERED')}
                  >
                    {advancingTracking
                      ? 'Updating Tracking to DELIVERED...'
                      : `Advance Simulated Order to DELIVERED (${purchaseOrder.po_number})`}
                  </button>
                )}
              </div>
            </>
          ) : (
            <div
              style={{
                fontSize: '0.84rem',
                color: 'var(--ok-text)',
                fontWeight: 600,
              }}
            >
              Order fulfillment lifecycle is complete (<code>DELIVERED</code>). All status transitions are permanently recorded in the audit trail below.
            </div>
          )}
        </div>
      )}

      {/* Audit Panels: Payment Attempts & Order Status History */}
      <div className="po-audit-grid">
        <div className="po-audit-box">
          <div className="po-audit-header">
            <strong>Simulated Payment Attempts ({payments.length})</strong>
            <span className="req-provenance-tag prov-llm">PostgreSQL Persisted</span>
          </div>
          {payments.length === 0 ? (
            <p className="req-field-empty" style={{ margin: 0 }}>
              No simulated payment attempts recorded yet.
            </p>
          ) : (
            <ul className="po-audit-list">
              {payments.map((pay) => (
                <li key={pay.id} className="po-audit-item">
                  <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: '0.5rem', flexWrap: 'wrap' }}>
                    <span className="font-mono" style={{ fontWeight: 600, fontSize: '0.82rem' }}>
                      {pay.demo_reference || pay.id.slice(0, 8)}
                    </span>
                    {renderPaymentStatusBadge(pay.status)}
                  </div>
                  <div style={{ fontSize: '0.8rem', marginTop: '0.2rem' }}>
                    Amount: <strong className="font-mono">{formatINR(pay.amount)}</strong> ({pay.currency || 'INR'})
                  </div>
                  <div style={{ fontSize: '0.73rem', color: 'var(--text-muted)', marginTop: '0.15rem' }}>
                    {new Date(pay.created_at).toLocaleString('en-IN')}
                  </div>
                </li>
              ))}
            </ul>
          )}
        </div>

        <div className="po-audit-box">
          <div className="po-audit-header">
            <strong>Order Lifecycle Status History ({statusHistory.length})</strong>
            <span className="req-provenance-tag prov-llm">Chronological Audit Trail</span>
          </div>
          {statusHistory.length === 0 ? (
            <p className="req-field-empty" style={{ margin: 0 }}>
              No status transitions recorded.
            </p>
          ) : (
            <ul className="po-audit-list">
              {statusHistory.map((entry, idx) => {
                const prevStatus = idx > 0 ? statusHistory[idx - 1].status : null;
                return (
                  <li key={entry.id} className="po-audit-item">
                    <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: '0.5rem', flexWrap: 'wrap' }}>
                      <span className="font-mono" style={{ fontWeight: 600, fontSize: '0.82rem' }}>
                        {prevStatus ? `${prevStatus} → ${entry.status}` : `INITIAL → ${entry.status}`}
                      </span>
                      <span style={{ fontSize: '0.73rem', color: 'var(--text-muted)' }}>
                        {new Date(entry.created_at).toLocaleString('en-IN')}
                      </span>
                    </div>
                    {entry.transition_reason && (
                      <div style={{ fontSize: '0.8rem', color: 'var(--text-main)', marginTop: '0.2rem' }}>
                        {entry.transition_reason}
                      </div>
                    )}
                  </li>
                );
              })}
            </ul>
          )}
        </div>
      </div>
    </section>
  );
}
