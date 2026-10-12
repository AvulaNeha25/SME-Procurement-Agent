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

const PRIORITY_LABELS = {
  balanced: 'Balanced (40% Price, 30% Delivery, 30% Quality)',
  price: 'Lowest Price (65% Price, 20% Delivery, 15% Quality)',
  delivery_speed: 'Fastest Delivery (65% Delivery, 20% Price, 15% Quality)',
  quality: 'Highest Quality (65% Quality, 20% Price, 15% Delivery)',
};

function renderEligibilityBadge(ev, isStale) {
  if (ev.eligibility_status === 'ELIGIBLE') {
    if (ev.is_recommended && !isStale) {
      return (
        <div style={{ display: 'flex', flexDirection: 'column', gap: '0.25rem', alignItems: 'flex-start' }}>
          <span className="badge badge-ok">#1 Recommended</span>
          <span className="tag tag-active">Eligible</span>
        </div>
      );
    }
    return (
      <div style={{ display: 'flex', flexDirection: 'column', gap: '0.25rem', alignItems: 'flex-start' }}>
        <span className="badge badge-ok">Rank #{ev.rank}</span>
        <span className="tag tag-active">Eligible</span>
      </div>
    );
  }
  if (ev.eligibility_status === 'PARTIALLY_ELIGIBLE') {
    return (
      <div style={{ display: 'flex', flexDirection: 'column', gap: '0.25rem', alignItems: 'flex-start' }}>
        <span className="badge badge-warn">Partially Eligible</span>
        <span style={{ fontSize: '0.72rem', color: 'var(--text-muted)' }}>Not Ranked (Single-Supplier Rule)</span>
      </div>
    );
  }
  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: '0.25rem', alignItems: 'flex-start' }}>
      <span className="badge badge-error">Ineligible</span>
      <span style={{ fontSize: '0.72rem', color: 'var(--text-muted)' }}>Hard Constraint Failed</span>
    </div>
  );
}

function renderDecisionBadge(decision) {
  if (decision === 'APPROVED') {
    return <span className="badge badge-ok">Decision: Approved</span>;
  }
  if (decision === 'REJECTED') {
    return <span className="badge badge-error">Decision: Rejected</span>;
  }
  if (decision === 'MODIFIED') {
    return <span className="badge badge-warn">Decision: Revision Requested</span>;
  }
  return <span className="badge badge-info">Decision: Pending Approval</span>;
}

export default function SupplierComparisonPanel({
  conversationId,
  requestStatus,
  requirementState,
  recommendationSnapshot,
  evaluating,
  evaluationError,
  onEvaluateRecommendations,
  onFocusRequirementCard,
  submittingDecision,
  decisionError,
  onSubmitDecision,
  latestPurchaseOrder,
  onScrollToPurchaseOrder,
}) {
  const snapshotId = recommendationSnapshot?.id || null;
  const defaultRecommendedOfferId = recommendationSnapshot?.recommended_offer_id || '';

  const [selectedOfferId, setSelectedOfferId] = useState(defaultRecommendedOfferId);
  const [decisionNotes, setDecisionNotes] = useState('');

  useEffect(() => {
    setSelectedOfferId(recommendationSnapshot?.recommended_offer_id || '');
    setDecisionNotes('');
  }, [snapshotId, recommendationSnapshot?.recommended_offer_id]);

  if (!conversationId) {
    return null;
  }

  const isConfirmed = requestStatus === 'CONFIRMED';
  const hasSnapshot = Boolean(recommendationSnapshot && recommendationSnapshot.id);
  const isStale = Boolean(
    hasSnapshot && (recommendationSnapshot.is_stale || !isConfirmed)
  );
  const priorityFocus =
    (hasSnapshot ? recommendationSnapshot.priority_focus : requirementState?.priority_focus) ||
    'balanced';
  const evaluations = recommendationSnapshot?.candidate_evaluations || [];
  const eligibleEvaluations = evaluations.filter(
    (ev) => ev.eligibility_status === 'ELIGIBLE' && ev.is_eligible
  );
  const recommendedOffer = !isStale ? recommendationSnapshot?.recommended_offer : null;
  const userDecision = recommendationSnapshot?.user_decision || 'PENDING';
  const canTakeDecision =
    hasSnapshot &&
    !isStale &&
    eligibleEvaluations.length > 0 &&
    userDecision === 'PENDING';

  const selectedEvaluation =
    eligibleEvaluations.find((ev) => ev.offer_id === selectedOfferId) ||
    recommendedOffer ||
    eligibleEvaluations[0] ||
    null;

  const handleDecisionClick = (decisionType) => {
    if (!onSubmitDecision || !snapshotId || submittingDecision) return;
    const payload = {
      decision: decisionType,
      selected_offer_id:
        decisionType === 'APPROVED'
          ? selectedEvaluation?.offer_id || defaultRecommendedOfferId
          : null,
      notes: decisionNotes.trim() || null,
    };
    onSubmitDecision(snapshotId, payload);
  };

  return (
    <section
      className="inventory-card comparison-panel"
      aria-label="Supplier Eligibility, Comparison & Recommendations"
    >
      <div className="inventory-header">
        <div>
          <div style={{ display: 'flex', alignItems: 'center', gap: '0.6rem', flexWrap: 'wrap' }}>
            <h2>Supplier Eligibility, Comparison &amp; Ranked Recommendations</h2>
            <span className="badge badge-info">Eligibility &amp; Ranking</span>
            {hasSnapshot && !isStale && (
              <span className="badge badge-ok">
                {recommendationSnapshot.eligible_count} of{' '}
                {recommendationSnapshot.total_candidates_evaluated} Eligible
              </span>
            )}
            {hasSnapshot && renderDecisionBadge(userDecision)}
            {isStale && (
              <span className="badge badge-warn">Comparison Out of Date</span>
            )}
          </div>
          <p className="subtitle">
            Deterministic single-supplier hard-constraint check and weighted ranking &bull; Priority Mode:{' '}
            <strong>{PRIORITY_LABELS[priorityFocus] || PRIORITY_LABELS.balanced}</strong>
          </p>
        </div>

        <div style={{ display: 'flex', alignItems: 'center', gap: '0.65rem', flexWrap: 'wrap' }}>
          <button
            type="button"
            className="btn-primary"
            disabled={!isConfirmed || evaluating || submittingDecision}
            onClick={onEvaluateRecommendations}
            title={
              isConfirmed
                ? 'Evaluate catalog supplier offers against confirmed requirements'
                : 'Confirm your procurement requirements first to enable supplier evaluation'
            }
          >
            {evaluating
              ? 'Evaluating Supplier Offers...'
              : hasSnapshot
              ? 'Re-Evaluate Suppliers'
              : 'Evaluate Eligible Suppliers & Rank Offers'}
          </button>
        </div>
      </div>

      {/* Error Banners */}
      {evaluationError && (
        <div className="alert-banner alert-error" style={{ marginTop: 0, marginBottom: '1rem' }} role="alert">
          <strong>Supplier Evaluation Error:</strong> {evaluationError}
        </div>
      )}
      {decisionError && (
        <div className="alert-banner alert-error" style={{ marginTop: 0, marginBottom: '1rem' }} role="alert">
          <strong>Recommendation Decision Error:</strong> {decisionError}
        </div>
      )}

      {/* Loading State */}
      {evaluating && (
        <div className="state-box state-loading" style={{ marginBottom: '1rem' }}>
          Evaluating supplier catalog against confirmed hard constraints, calculating INR totals, and ranking eligible offers&hellip;
        </div>
      )}

      {/* State 1: Unconfirmed and No Prior Snapshot */}
      {!evaluating && !hasSnapshot && !isConfirmed && (
        <div className="state-box">
          <strong>Requirements Not Yet Confirmed</strong>
          <p style={{ margin: '0.35rem 0 0', fontSize: '0.86rem' }}>
            Complete all mandatory fields (Item, Quantity, Delivery Location, and Delivery Deadline) and click{' '}
            <strong>Confirm Requirements for Supplier Evaluation</strong> in the specification card above to unlock deterministic supplier comparison.
          </p>
        </div>
      )}

      {/* State 2: Confirmed and Ready to Run First Evaluation */}
      {!evaluating && !hasSnapshot && isConfirmed && (
        <div className="state-box">
          <strong>Requirements Confirmed &amp; Ready for Supplier Evaluation</strong>
          <p style={{ margin: '0.35rem 0 0.85rem', fontSize: '0.86rem' }}>
            Click <strong>Evaluate Eligible Suppliers &amp; Rank Offers</strong> to run hard-constraint checks across all catalog suppliers and generate a persisted comparison snapshot.
          </p>
          <button
            type="button"
            className="btn-primary"
            onClick={onEvaluateRecommendations}
            disabled={evaluating}
          >
            Evaluate Eligible Suppliers &amp; Rank Offers
          </button>
        </div>
      )}

      {/* State 3: Stale Snapshot Warning Banner */}
      {!evaluating && hasSnapshot && isStale && (
        <div className="alert-banner alert-warn" style={{ marginTop: 0, marginBottom: '1rem' }} role="status">
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: '1rem', flexWrap: 'wrap' }}>
            <div>
              <strong>Stale Comparison Snapshot — Not Active Recommendation:</strong>{' '}
              {recommendationSnapshot.stale_reason ||
                'Requirements were modified or unconfirmed after this comparison was generated.'}
            </div>
            {isConfirmed && (
              <button
                type="button"
                className="btn-primary"
                onClick={onEvaluateRecommendations}
                disabled={evaluating}
              >
                Re-Evaluate Current Confirmed Requirements
              </button>
            )}
          </div>
        </div>
      )}

      {/* State 4: Active Winner & Grounded Rationale */}
      {!evaluating && hasSnapshot && !isStale && recommendedOffer && (
        <div className="recommendation-highlight-box" role="region" aria-label="Top Recommended Supplier">
          <div className="rec-highlight-header">
            <div>
              <span className="badge badge-ok" style={{ marginBottom: '0.35rem' }}>
                #1 Recommended Eligible Supplier
              </span>
              <h3 className="rec-supplier-title">{recommendedOffer.supplier_name}</h3>
              <p className="rec-product-sub">
                Matched Product: <strong>{recommendedOffer.product_name}</strong>
                {recommendedOffer.product_brand ? ` • Brand: ${recommendedOffer.product_brand}` : ''}
                {recommendedOffer.product_category ? ` • Category: ${recommendedOffer.product_category}` : ''}
              </p>
            </div>

            <div className="rec-metrics-strip">
              <div className="rec-metric-cell">
                <span className="rec-metric-label">Unit Price</span>
                <span className="rec-metric-value font-mono">
                  {formatINR(recommendedOffer.unit_price)}
                </span>
              </div>
              <div className="rec-metric-cell">
                <span className="rec-metric-label">
                  Total Order ({recommendedOffer.requested_quantity} units)
                </span>
                <span className="rec-metric-value font-mono">
                  {formatINR(recommendedOffer.total_price)}
                </span>
              </div>
              <div className="rec-metric-cell">
                <span className="rec-metric-label">Delivery Time</span>
                <span className="rec-metric-value font-mono">
                  {recommendedOffer.delivery_days} days
                </span>
              </div>
              <div className="rec-metric-cell">
                <span className="rec-metric-label">Supplier Rating</span>
                <span className="rec-metric-value font-mono">
                  {Number(recommendedOffer.supplier_rating).toFixed(2)} / 5.00
                </span>
              </div>
              {recommendedOffer.score_breakdown && (
                <div className="rec-metric-cell">
                  <span className="rec-metric-label">Composite Score</span>
                  <span className="rec-metric-value font-mono">
                    {Number(recommendedOffer.score_breakdown.composite_score).toFixed(2)} / 100
                  </span>
                </div>
              )}
            </div>
          </div>

          <div className="rec-rationale-block">
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: '0.5rem', flexWrap: 'wrap', marginBottom: '0.3rem' }}>
              <strong>Grounded Ranking Rationale</strong>
              <span className="req-provenance-tag prov-llm">
                Source:{' '}
                {recommendationSnapshot.explanation_source === 'ollama_grounded'
                  ? 'Local AI + Backend Fact-Verified'
                  : 'Deterministic Backend Engine'}
              </span>
            </div>
            <p style={{ margin: 0, whiteSpace: 'pre-wrap', fontSize: '0.86rem', lineHeight: 1.5 }}>
              {recommendationSnapshot.ranking_rationale}
            </p>
          </div>

          {/* Module 4: Explicit Recommendation Approval & Decision Gate */}
          {canTakeDecision && (
            <div className="decision-gate-box" role="region" aria-label="Recommendation Approval & Decision Gate">
              <div className="decision-gate-header">
                <div>
                  <div style={{ display: 'flex', alignItems: 'center', gap: '0.5rem', flexWrap: 'wrap' }}>
                    <strong>Procurement Decision &amp; Purchase Order Draft Creation</strong>
                    <span className="badge badge-info">Approval Step 1</span>
                  </div>
                  <p style={{ margin: '0.2rem 0 0', fontSize: '0.82rem', color: 'var(--text-muted)' }}>
                    Select the #1 recommended supplier or any eligible ranked alternative below to create an official Purchase Order Draft. No order is placed until you explicitly confirm placement in the next step.
                  </p>
                </div>
              </div>

              <div className="decision-gate-controls">
                <div className="form-group">
                  <label htmlFor={`select-eligible-offer-${snapshotId}`}>
                    <span>Eligible Supplier Offer to Approve</span>
                    <span className="req-provenance-tag prov-user">
                      {eligibleEvaluations.length} Eligible Option{eligibleEvaluations.length === 1 ? '' : 's'}
                    </span>
                  </label>
                  <select
                    id={`select-eligible-offer-${snapshotId}`}
                    className="form-select"
                    value={selectedEvaluation?.offer_id || ''}
                    onChange={(e) => setSelectedOfferId(e.target.value)}
                    disabled={submittingDecision}
                  >
                    {eligibleEvaluations.map((ev) => (
                      <option key={ev.offer_id} value={ev.offer_id}>
                        {ev.is_recommended ? `[#1 Recommended] ` : `[Rank #${ev.rank} Alternative] `}
                        {ev.supplier_name} — {ev.product_name} ({formatINR(ev.unit_price)}/unit • Total {formatINR(ev.total_price)} • {ev.delivery_days}d delivery • Score {Number(ev.score_breakdown?.composite_score || 0).toFixed(2)})
                      </option>
                    ))}
                  </select>
                </div>

                {selectedEvaluation && !selectedEvaluation.is_recommended && (
                  <div className="alert-banner alert-warn" style={{ margin: 0, padding: '0.6rem 0.85rem', fontSize: '0.82rem' }}>
                    <strong>Eligible Alternative Selected:</strong> You have selected{' '}
                    <strong>{selectedEvaluation.supplier_name}</strong> (Rank #{selectedEvaluation.rank}) instead of the #1 recommended supplier ({recommendedOffer.supplier_name}). All hard constraints are verified.
                  </div>
                )}

                <div className="form-group">
                  <label htmlFor={`decision-notes-${snapshotId}`}>
                    <span>Decision / Audit Note (Optional)</span>
                  </label>
                  <input
                    id={`decision-notes-${snapshotId}`}
                    type="text"
                    className="form-input"
                    placeholder="e.g., Approved #1 recommended supplier within budget, or reason for selecting alternative / requesting revision"
                    value={decisionNotes}
                    onChange={(e) => setDecisionNotes(e.target.value)}
                    disabled={submittingDecision}
                  />
                </div>

                <div className="decision-action-row">
                  <button
                    type="button"
                    className="btn-primary"
                    disabled={submittingDecision || !selectedEvaluation}
                    onClick={() => handleDecisionClick('APPROVED')}
                  >
                    {submittingDecision
                      ? 'Recording Decision...'
                      : selectedEvaluation?.is_recommended
                      ? `Approve #1 Recommended Offer & Create PO Draft`
                      : `Approve Selected Eligible Offer (Rank #${selectedEvaluation?.rank}) & Create PO Draft`}
                  </button>

                  <button
                    type="button"
                    className="btn-secondary"
                    disabled={submittingDecision}
                    onClick={() => handleDecisionClick('MODIFIED')}
                  >
                    Request Revision / Modify Requirements
                  </button>

                  <button
                    type="button"
                    className="btn-danger-outline"
                    disabled={submittingDecision}
                    onClick={() => handleDecisionClick('REJECTED')}
                  >
                    Reject Recommendation
                  </button>
                </div>
              </div>
            </div>
          )}

          {/* Decision Recorded Banner when APPROVED */}
          {!isStale && userDecision === 'APPROVED' && (
            <div className="confirmed-banner" style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: '1rem', flexWrap: 'wrap' }}>
              <div>
                <strong>Recommendation Approved &amp; Purchase Order Draft Generated</strong>
                <span>
                  Decision recorded at{' '}
                  {recommendationSnapshot.decision_at
                    ? new Date(recommendationSnapshot.decision_at).toLocaleString('en-IN')
                    : 'just now'}
                  {latestPurchaseOrder
                    ? ` • Purchase Order ${latestPurchaseOrder.po_number} (${latestPurchaseOrder.status})`
                    : ''}
                </span>
              </div>
              {latestPurchaseOrder && onScrollToPurchaseOrder && (
                <button
                  type="button"
                  className="btn-primary"
                  onClick={onScrollToPurchaseOrder}
                >
                  View Purchase Order ({latestPurchaseOrder.po_number})
                </button>
              )}
            </div>
          )}

          {/* Decision Recorded Banner when REJECTED or MODIFIED */}
          {!isStale && (userDecision === 'REJECTED' || userDecision === 'MODIFIED') && (
            <div className="alert-banner alert-warn" style={{ margin: 0 }}>
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: '1rem', flexWrap: 'wrap' }}>
                <div>
                  <strong>
                    {userDecision === 'REJECTED'
                      ? 'Recommendation Rejected — No Purchase Order Created'
                      : 'Revision Requested — Requirements Unlocked for Modification'}
                  </strong>
                  <p style={{ margin: '0.25rem 0 0', fontSize: '0.84rem' }}>
                    Recorded at{' '}
                    {recommendationSnapshot.decision_at
                      ? new Date(recommendationSnapshot.decision_at).toLocaleString('en-IN')
                      : 'just now'}
                    . Update your requirements in the specification card above or click{' '}
                    <strong>Re-Evaluate Suppliers</strong> after confirming requirements to start a new approval cycle.
                  </p>
                </div>
                {onFocusRequirementCard && (
                  <button
                    type="button"
                    className="btn-secondary"
                    onClick={onFocusRequirementCard}
                  >
                    Edit Requirements
                  </button>
                )}
              </div>
            </div>
          )}
        </div>
      )}

      {/* State 5: Zero Eligible Suppliers Found */}
      {!evaluating && hasSnapshot && !isStale && recommendationSnapshot.eligible_count === 0 && (
        <div className="alert-banner alert-warn" style={{ marginTop: 0, marginBottom: '1rem' }} role="status">
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', gap: '1rem', flexWrap: 'wrap' }}>
            <div style={{ flex: 1 }}>
              <strong>No Eligible Suppliers Found (0 of {recommendationSnapshot.total_candidates_evaluated} Offers Qualified)</strong>
              <p style={{ margin: '0.35rem 0 0', fontSize: '0.86rem' }}>
                {recommendationSnapshot.ranking_rationale}
              </p>
            </div>
            {onFocusRequirementCard && (
              <button
                type="button"
                className="btn-secondary"
                onClick={onFocusRequirementCard}
              >
                Revise Requirements
              </button>
            )}
          </div>
        </div>
      )}

      {/* Summary Counts & Full Candidate Comparison Table */}
      {hasSnapshot && evaluations.length > 0 && (
        <div style={{ opacity: isStale ? 0.78 : 1 }}>
          <div className="comparison-summary-strip">
            <span>
              Total Evaluated: <strong>{recommendationSnapshot.total_candidates_evaluated}</strong>
            </span>
            <span>
              Eligible (Full Order): <strong>{recommendationSnapshot.eligible_count}</strong>
            </span>
            <span>
              Partially Eligible (Excluded from Ranking):{' '}
              <strong>{recommendationSnapshot.partially_eligible_count}</strong>
            </span>
            <span>
              Ineligible (Hard Failure): <strong>{recommendationSnapshot.ineligible_count}</strong>
            </span>
            <span style={{ marginLeft: 'auto', fontSize: '0.75rem', color: 'var(--text-muted)' }}>
              Snapshot ID: <code>{recommendationSnapshot.id.slice(0, 8)}</code> &bull; Saved{' '}
              {new Date(recommendationSnapshot.created_at).toLocaleString('en-IN')}
            </span>
          </div>

          <div className="table-wrapper">
            <table className="offers-table">
              <thead>
                <tr>
                  <th>Rank &amp; Eligibility</th>
                  <th>Supplier &amp; Service Cities</th>
                  <th>Product &amp; Specs</th>
                  <th>Unit Price</th>
                  <th>Total Order Price</th>
                  <th>Stock vs. Req</th>
                  <th>Delivery</th>
                  <th>Rating &amp; Score</th>
                  <th>Constraint Check Details</th>
                </tr>
              </thead>
              <tbody>
                {evaluations.map((ev) => {
                  const isSelectedForApproval =
                    canTakeDecision && selectedEvaluation?.offer_id === ev.offer_id;
                  const rowClass =
                    ev.is_recommended && !isStale
                      ? 'row-recommended'
                      : !ev.is_supplier_active || ev.eligibility_status === 'INELIGIBLE'
                      ? 'row-inactive'
                      : '';
                  return (
                    <tr key={ev.offer_id} className={rowClass}>
                      <td>
                        {renderEligibilityBadge(ev, isStale)}
                        {canTakeDecision && ev.eligibility_status === 'ELIGIBLE' && (
                          <div style={{ marginTop: '0.4rem' }}>
                            <button
                              type="button"
                              className={isSelectedForApproval ? 'btn-xs-selected' : 'btn-xs-outline'}
                              onClick={() => setSelectedOfferId(ev.offer_id)}
                              disabled={submittingDecision}
                            >
                              {isSelectedForApproval ? '✓ Selected for Approval' : 'Select for Approval'}
                            </button>
                          </div>
                        )}
                      </td>
                      <td>
                        <div className="font-medium">{ev.supplier_name}</div>
                        <div style={{ fontSize: '0.76rem', color: 'var(--text-muted)', marginTop: '0.15rem' }}>
                          {ev.is_supplier_active ? (
                            <span className="tag tag-active" style={{ marginRight: '0.35rem' }}>
                              Active
                            </span>
                          ) : (
                            <span className="tag tag-inactive" style={{ marginRight: '0.35rem' }}>
                              Inactive
                            </span>
                          )}
                          Cities: {Array.isArray(ev.supplier_locations) ? ev.supplier_locations.join(', ') : '—'}
                        </div>
                      </td>
                      <td>
                        <div className="font-medium" style={{ fontSize: '0.84rem' }}>
                          {ev.product_name}
                        </div>
                        <div style={{ fontSize: '0.74rem', color: 'var(--text-muted)' }}>
                          {ev.product_category}
                          {ev.product_brand ? ` • ${ev.product_brand}` : ''}
                        </div>
                      </td>
                      <td className="font-mono">{formatINR(ev.unit_price)}</td>
                      <td className="font-mono">
                        <strong>{formatINR(ev.total_price)}</strong>
                        <div style={{ fontSize: '0.72rem', color: 'var(--text-muted)' }}>
                          ({ev.requested_quantity} units)
                        </div>
                      </td>
                      <td className="font-mono">
                        {ev.available_stock} / {ev.requested_quantity} units
                      </td>
                      <td className="font-mono">{ev.delivery_days} days</td>
                      <td>
                        <div className="font-mono">
                          {Number(ev.supplier_rating).toFixed(2)} / 5.00
                        </div>
                        {ev.score_breakdown ? (
                          <div style={{ fontSize: '0.73rem', color: 'var(--ok-text)', fontWeight: 600 }}>
                            Score: {Number(ev.score_breakdown.composite_score).toFixed(2)}
                            <div style={{ fontSize: '0.68rem', color: 'var(--text-muted)', fontWeight: 400 }}>
                              P:{ev.score_breakdown.price_score} D:{ev.score_breakdown.delivery_score} Q:{ev.score_breakdown.quality_score}
                            </div>
                          </div>
                        ) : (
                          <div style={{ fontSize: '0.72rem', color: 'var(--text-muted)' }}>
                            Unranked
                          </div>
                        )}
                      </td>
                      <td style={{ minWidth: '250px', fontSize: '0.8rem' }}>
                        {ev.failure_reasons && ev.failure_reasons.length > 0 ? (
                          <ul className="constraint-reason-list constraint-fail-list">
                            {ev.failure_reasons.map((reason, idx) => (
                              <li key={idx}>{reason}</li>
                            ))}
                          </ul>
                        ) : (
                          <ul className="constraint-reason-list constraint-pass-list">
                            {ev.passed_checks.slice(0, 4).map((chk, idx) => (
                              <li key={idx}>{chk}</li>
                            ))}
                          </ul>
                        )}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </section>
  );
}
