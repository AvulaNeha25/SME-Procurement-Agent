import React, { useState, useEffect } from 'react';

const formatINR = (amount) => {
  if (amount === null || amount === undefined || amount === '') return null;
  const num = Number(amount);
  if (Number.isNaN(num)) return `₹${amount}`;
  return new Intl.NumberFormat('en-IN', {
    style: 'currency',
    currency: 'INR',
    minimumFractionDigits: 2,
  }).format(num);
};

const PRIORITY_LABELS = {
  balanced: 'Balanced (Price, Speed & Quality)',
  price: 'Lowest Unit Price',
  delivery_speed: 'Fastest Delivery Time',
  quality: 'Highest Supplier Quality / Rating',
};

const QUICK_CITIES = ['Hyderabad', 'Pune', 'Mumbai', 'Bengaluru', 'Delhi', 'Ahmedabad', 'Kolkata'];

function renderProvenanceTag(prov, isRequiredMissing) {
  if (isRequiredMissing) {
    return <span className="req-provenance-tag prov-missing">Required &bull; Missing</span>;
  }
  if (prov === 'USER_CONFIRMED') {
    return <span className="req-provenance-tag prov-user">User Edited / Confirmed</span>;
  }
  if (prov === 'EXPLICIT' || prov === 'INFERRED') {
    return <span className="req-provenance-tag prov-llm">AI Extracted</span>;
  }
  return null;
}

function renderStatusBadge(status) {
  switch (status) {
    case 'CONFIRMED':
      return <span className="badge badge-ok">Confirmed &amp; Ready</span>;
    case 'PENDING_CONFIRMATION':
      return <span className="badge badge-info">Ready for Confirmation</span>;
    case 'NEEDS_CLARIFICATION':
      return <span className="badge badge-warn">Clarification Needed</span>;
    case 'DRAFT':
    default:
      return <span className="badge badge-info">Draft</span>;
  }
}

export default function RequirementSummaryCard({
  conversationId,
  requirementState,
  requestStatus,
  savingRequirements,
  confirmingRequirements,
  onSaveManualRequirements,
  onConfirmRequirements,
}) {
  const [isEditing, setIsEditing] = useState(false);
  const [formState, setFormState] = useState({
    item_name: '',
    category: '',
    quantity: '',
    max_unit_price: '',
    total_budget: '',
    delivery_deadline_days: '',
    delivery_location: '',
    priority_focus: 'balanced',
  });
  const [formError, setFormError] = useState(null);

  useEffect(() => {
    setIsEditing(false);
    setFormError(null);
  }, [conversationId]);

  useEffect(() => {
    if (requirementState) {
      setFormState({
        item_name: requirementState.item_name || '',
        category: requirementState.category || '',
        quantity:
          requirementState.quantity !== null && requirementState.quantity !== undefined
            ? String(requirementState.quantity)
            : '',
        max_unit_price:
          requirementState.max_unit_price !== null && requirementState.max_unit_price !== undefined
            ? String(requirementState.max_unit_price)
            : '',
        total_budget:
          requirementState.total_budget !== null && requirementState.total_budget !== undefined
            ? String(requirementState.total_budget)
            : '',
        delivery_deadline_days:
          requirementState.delivery_deadline_days !== null &&
          requirementState.delivery_deadline_days !== undefined
            ? String(requirementState.delivery_deadline_days)
            : '',
        delivery_location: requirementState.delivery_location || '',
        priority_focus: requirementState.priority_focus || 'balanced',
      });
    } else {
      setFormState({
        item_name: '',
        category: '',
        quantity: '',
        max_unit_price: '',
        total_budget: '',
        delivery_deadline_days: '',
        delivery_location: '',
        priority_focus: 'balanced',
      });
    }
  }, [requirementState, conversationId]);

  const provenance = requirementState?.field_provenance || {};
  const missingFields = requirementState?.missing_fields || [];
  const status = requestStatus || 'DRAFT';
  const isReadyToConfirm =
    Boolean(requirementState?.is_complete_for_review) && status !== 'CONFIRMED';
  const isConfirmed = status === 'CONFIRMED';

  const handleInputChange = (field, value) => {
    setFormError(null);
    setFormState((prev) => ({
      ...prev,
      [field]: value,
    }));
  };

  const handleSaveForm = async (e) => {
    e.preventDefault();
    setFormError(null);

    const payload = {
      item_name: formState.item_name.trim() || null,
      category: formState.category.trim() || null,
      quantity: formState.quantity.trim() !== '' ? Number(formState.quantity) : null,
      max_unit_price:
        formState.max_unit_price.trim() !== '' ? Number(formState.max_unit_price) : null,
      total_budget: formState.total_budget.trim() !== '' ? Number(formState.total_budget) : null,
      delivery_deadline_days:
        formState.delivery_deadline_days.trim() !== ''
          ? Number(formState.delivery_deadline_days)
          : null,
      delivery_location: formState.delivery_location.trim() || null,
      priority_focus: formState.priority_focus || 'balanced',
    };

    if (payload.quantity !== null && (!Number.isInteger(payload.quantity) || payload.quantity <= 0)) {
      setFormError('Quantity must be a positive whole number greater than 0.');
      return;
    }
    if (
      payload.max_unit_price !== null &&
      (Number.isNaN(payload.max_unit_price) || payload.max_unit_price <= 0)
    ) {
      setFormError('Max Unit Price must be greater than 0.');
      return;
    }
    if (
      payload.total_budget !== null &&
      (Number.isNaN(payload.total_budget) || payload.total_budget <= 0)
    ) {
      setFormError('Total Budget Cap must be greater than 0.');
      return;
    }
    if (
      payload.delivery_deadline_days !== null &&
      (!Number.isInteger(payload.delivery_deadline_days) || payload.delivery_deadline_days <= 0)
    ) {
      setFormError('Delivery Deadline must be a positive number of days.');
      return;
    }

    try {
      await onSaveManualRequirements(payload);
      setIsEditing(false);
    } catch (err) {
      setFormError(err.message || 'Failed to save manual requirement updates.');
    }
  };

  return (
    <aside className="requirement-card workspace-right-col" aria-label="Structured Requirement Summary">
      <div className="req-card-header">
        <div>
          <h2>Structured Procurement Specification</h2>
          <p className="chat-header-sub">
            Review AI-extracted fields or edit manually before confirming.
          </p>
        </div>
        {renderStatusBadge(status)}
      </div>

      <div className="req-card-body">
        {!conversationId ? (
          <div className="state-box" style={{ padding: '1.35rem' }}>
            Send a message or click <strong>+ New Procurement Request</strong> to initialize the structured specification card.
          </div>
        ) : (
          <>
            {/* Top Action Bar: Toggle Edit Mode */}
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
              <span style={{ fontSize: '0.76rem', fontWeight: 600, color: 'var(--color-text-secondary)' }}>
                Mandatory: Item, Quantity, Delivery City, Deadline (Days)
              </span>
              <button
                type="button"
                className="btn-secondary"
                onClick={() => {
                  setFormError(null);
                  setIsEditing((prev) => !prev);
                }}
                disabled={savingRequirements || confirmingRequirements}
              >
                {isEditing ? 'Cancel Edit' : 'Edit Fields Manually'}
              </button>
            </div>

            {formError && (
              <div className="alert-banner alert-error" style={{ marginTop: 0 }} role="alert">
                {formError}
              </div>
            )}

            {isEditing ? (
              /* Manual Edit Form */
              <form className="req-edit-form" onSubmit={handleSaveForm}>
                <div className="form-group">
                  <label htmlFor="req-item-name">
                    <span>Product / Item Name *</span>
                    <button
                      type="button"
                      className="btn-link-subtle"
                      onClick={() =>
                        handleInputChange('item_name', 'Ergonomic Office Chair')
                      }
                    >
                      Use &ldquo;Ergonomic Office Chair&rdquo;
                    </button>
                  </label>
                  <input
                    id="req-item-name"
                    type="text"
                    className="form-input"
                    placeholder="e.g. Ergonomic Office Chair"
                    value={formState.item_name}
                    onChange={(e) => handleInputChange('item_name', e.target.value)}
                  />
                </div>

                <div className="form-row-2col">
                  <div className="form-group">
                    <label htmlFor="req-category">Category</label>
                    <input
                      id="req-category"
                      type="text"
                      className="form-input"
                      placeholder="e.g. Office Furniture"
                      value={formState.category}
                      onChange={(e) => handleInputChange('category', e.target.value)}
                    />
                  </div>

                  <div className="form-group">
                    <label htmlFor="req-quantity">Quantity (Units) *</label>
                    <input
                      id="req-quantity"
                      type="number"
                      min="1"
                      step="1"
                      className="form-input"
                      placeholder="e.g. 25"
                      value={formState.quantity}
                      onChange={(e) => handleInputChange('quantity', e.target.value)}
                    />
                  </div>
                </div>

                <div className="form-row-2col">
                  <div className="form-group">
                    <label htmlFor="req-unit-price">Max Unit Price (₹ / unit)</label>
                    <input
                      id="req-unit-price"
                      type="number"
                      min="1"
                      step="0.01"
                      className="form-input"
                      placeholder="e.g. 8000"
                      value={formState.max_unit_price}
                      onChange={(e) => handleInputChange('max_unit_price', e.target.value)}
                    />
                  </div>

                  <div className="form-group">
                    <label htmlFor="req-total-budget">Total Budget Cap (₹ overall)</label>
                    <input
                      id="req-total-budget"
                      type="number"
                      min="1"
                      step="0.01"
                      className="form-input"
                      placeholder="e.g. 200000"
                      value={formState.total_budget}
                      onChange={(e) => handleInputChange('total_budget', e.target.value)}
                    />
                  </div>
                </div>

                <div className="form-row-2col">
                  <div className="form-group">
                    <label htmlFor="req-delivery-days">Delivery Deadline (Days) *</label>
                    <input
                      id="req-delivery-days"
                      type="number"
                      min="1"
                      step="1"
                      className="form-input"
                      placeholder="e.g. 7"
                      value={formState.delivery_deadline_days}
                      onChange={(e) => handleInputChange('delivery_deadline_days', e.target.value)}
                    />
                  </div>

                  <div className="form-group">
                    <label htmlFor="req-location">Delivery Location *</label>
                    <input
                      id="req-location"
                      type="text"
                      className="form-input"
                      placeholder="e.g. Pune"
                      value={formState.delivery_location}
                      onChange={(e) => handleInputChange('delivery_location', e.target.value)}
                    />
                  </div>
                </div>

                <div style={{ display: 'flex', flexWrap: 'wrap', gap: '0.35rem' }}>
                  {QUICK_CITIES.map((city) => (
                    <button
                      key={city}
                      type="button"
                      className="chip-btn"
                      onClick={() => handleInputChange('delivery_location', city)}
                    >
                      {city}
                    </button>
                  ))}
                </div>

                <div className="form-group">
                  <label htmlFor="req-priority">Procurement Priority Focus</label>
                  <select
                    id="req-priority"
                    className="form-select"
                    value={formState.priority_focus}
                    onChange={(e) => handleInputChange('priority_focus', e.target.value)}
                  >
                    <option value="balanced">Balanced (Price, Speed &amp; Quality)</option>
                    <option value="price">Lowest Unit Price</option>
                    <option value="delivery_speed">Fastest Delivery Time</option>
                    <option value="quality">Highest Supplier Quality / Rating</option>
                  </select>
                </div>

                <div className="form-actions">
                  <button
                    type="submit"
                    className="btn-primary"
                    style={{ flex: 1 }}
                    disabled={savingRequirements}
                  >
                    {savingRequirements ? 'Saving Specification...' : 'Save Structured Specification'}
                  </button>
                </div>
              </form>
            ) : (
              /* Read / Review Mode */
              <div className="req-field-grid">
                {/* 1. Product / Item Name */}
                <div
                  className={`req-field-box ${
                    missingFields.includes('item_name') ? 'req-field-box-missing' : ''
                  }`}
                >
                  <div className="req-field-top">
                    <span className="req-field-label">Product / Item Name *</span>
                    {renderProvenanceTag(
                      provenance.item_name,
                      missingFields.includes('item_name')
                    )}
                  </div>
                  {requirementState?.item_name ? (
                    <div className="req-field-value">{requirementState.item_name}</div>
                  ) : (
                    <div className="req-field-empty">Not specified yet</div>
                  )}
                  {requirementState?.category && (
                    <div className="req-field-subnote">Category: {requirementState.category}</div>
                  )}
                </div>

                {/* 2. Quantity */}
                <div
                  className={`req-field-box ${
                    missingFields.includes('quantity') ? 'req-field-box-missing' : ''
                  }`}
                >
                  <div className="req-field-top">
                    <span className="req-field-label">Required Quantity *</span>
                    {renderProvenanceTag(
                      provenance.quantity,
                      missingFields.includes('quantity')
                    )}
                  </div>
                  {requirementState?.quantity ? (
                    <div className="req-field-value font-mono">
                      {requirementState.quantity} units
                    </div>
                  ) : (
                    <div className="req-field-empty">Not specified yet</div>
                  )}
                </div>

                {/* 3. Max Unit Price (Strictly separate from Total Budget) */}
                <div className="req-field-box">
                  <div className="req-field-top">
                    <span className="req-field-label">Max Unit Price (Per Item)</span>
                    {renderProvenanceTag(provenance.max_unit_price, false)}
                  </div>
                  {requirementState?.max_unit_price ? (
                    <div className="req-field-value font-mono">
                      {formatINR(requirementState.max_unit_price)} / unit
                    </div>
                  ) : (
                    <div className="req-field-empty">No per-unit cap specified</div>
                  )}
                </div>

                {/* 4. Total Budget Cap (Strictly separate from Max Unit Price) */}
                <div className="req-field-box">
                  <div className="req-field-top">
                    <span className="req-field-label">Total Budget Cap (Overall Order)</span>
                    {renderProvenanceTag(provenance.total_budget, false)}
                  </div>
                  {requirementState?.total_budget ? (
                    <>
                      <div className="req-field-value font-mono">
                        {formatINR(requirementState.total_budget)} total
                      </div>
                      {!requirementState?.max_unit_price && (
                        <div className="req-field-subnote">
                          Kept separate from unit price (never auto-divided).
                        </div>
                      )}
                    </>
                  ) : (
                    <div className="req-field-empty">No overall budget cap specified</div>
                  )}
                </div>

                {/* 5. Delivery Location */}
                <div
                  className={`req-field-box ${
                    missingFields.includes('delivery_location') ? 'req-field-box-missing' : ''
                  }`}
                >
                  <div className="req-field-top">
                    <span className="req-field-label">Delivery Location *</span>
                    {renderProvenanceTag(
                      provenance.delivery_location,
                      missingFields.includes('delivery_location')
                    )}
                  </div>
                  {requirementState?.delivery_location ? (
                    <div className="req-field-value">{requirementState.delivery_location}</div>
                  ) : (
                    <div className="req-field-empty">Not specified yet</div>
                  )}
                </div>

                {/* 6. Delivery Deadline (Days) */}
                <div
                  className={`req-field-box ${
                    missingFields.includes('delivery_deadline_days')
                      ? 'req-field-box-missing'
                      : ''
                  }`}
                >
                  <div className="req-field-top">
                    <span className="req-field-label">Delivery Deadline *</span>
                    {renderProvenanceTag(
                      provenance.delivery_deadline_days,
                      missingFields.includes('delivery_deadline_days')
                    )}
                  </div>
                  {requirementState?.delivery_deadline_days ? (
                    <div className="req-field-value font-mono">
                      Within {requirementState.delivery_deadline_days} days
                    </div>
                  ) : (
                    <div className="req-field-empty">Not specified yet</div>
                  )}
                </div>

                {/* 7. Priority Focus */}
                <div className="req-field-box">
                  <div className="req-field-top">
                    <span className="req-field-label">Optimization Priority</span>
                    {renderProvenanceTag(provenance.priority_focus, false)}
                  </div>
                  <div className="req-field-value">
                    {PRIORITY_LABELS[requirementState?.priority_focus] ||
                      PRIORITY_LABELS.balanced}
                  </div>
                </div>
              </div>
            )}

            {/* Explicit Confirmation Boundary Section */}
            {isConfirmed ? (
              <div className="confirmed-banner" role="status">
                <strong>Requirements Confirmed &amp; Locked</strong>
                Confirmed at{' '}
                {requirementState?.confirmed_at
                  ? new Date(requirementState.confirmed_at).toLocaleString('en-IN')
                  : 'just now'}
                . This structured procurement request is now ready for Supplier Eligibility &amp; Ranking.
              </div>
            ) : (
              <div style={{ marginTop: '0.25rem' }}>
                <button
                  type="button"
                  className="btn-confirm"
                  disabled={!isReadyToConfirm || confirmingRequirements || isEditing}
                  onClick={onConfirmRequirements}
                >
                  {confirmingRequirements
                    ? 'Confirming Specification...'
                    : isReadyToConfirm
                    ? 'Confirm Requirements for Supplier Evaluation'
                    : 'Complete Mandatory Fields to Confirm'}
                </button>
                {!isReadyToConfirm && missingFields.length > 0 && (
                  <p
                    style={{
                      margin: '0.45rem 0 0',
                      fontSize: '0.76rem',
                      color: 'var(--color-text-secondary)',
                      textAlign: 'center',
                    }}
                  >
                    Pending required fields: <strong>{missingFields.join(', ')}</strong>
                  </p>
                )}
              </div>
            )}
          </>
        )}
      </div>
    </aside>
  );
}
