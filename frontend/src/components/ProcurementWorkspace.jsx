import React, { useState, useEffect, useCallback, useRef } from 'react';
import {
  fetchConversations,
  createConversation,
  fetchConversationDetail,
  sendConversationMessage,
  updateConversationRequirements,
  confirmConversationRequirements,
  evaluateConversationRecommendations,
  submitRecommendationDecision,
  placePurchaseOrder,
  submitSimulatedPayment,
  advancePurchaseOrderTracking,
} from '../api/client';
import ConversationSidebar from './ConversationSidebar';
import ChatPanel from './ChatPanel';
import RequirementSummaryCard from './RequirementSummaryCard';
import SupplierComparisonPanel from './SupplierComparisonPanel';
import PurchaseOrderPanel from './PurchaseOrderPanel';

const ACTIVE_CONV_STORAGE_KEY = 'sme_procurement_active_conversation_id';

export default function ProcurementWorkspace({
  backendOnline,
  requestedConversationId = null,
  onConversationOpened = null,
  onOpenHistory = null,
}) {
  const [conversations, setConversations] = useState([]);
  const [loadingList, setLoadingList] = useState(false);
  const [creatingNew, setCreatingNew] = useState(false);

  // Single authoritative conversation detail object to prevent any split-state between ChatPanel, RequirementSummaryCard, SupplierComparisonPanel, and PurchaseOrderPanel
  const [activeConversation, setActiveConversation] = useState(null);

  const [sendingMessage, setSendingMessage] = useState(false);
  const [savingRequirements, setSavingRequirements] = useState(false);
  const [confirmingRequirements, setConfirmingRequirements] = useState(false);
  const [evaluatingRecommendations, setEvaluatingRecommendations] = useState(false);
  const [submittingDecision, setSubmittingDecision] = useState(false);
  const [placingOrder, setPlacingOrder] = useState(false);
  const [simulatingPayment, setSimulatingPayment] = useState(false);
  const [advancingTracking, setAdvancingTracking] = useState(false);
  const [workspaceError, setWorkspaceError] = useState(null);
  const [evaluationError, setEvaluationError] = useState(null);
  const [decisionError, setDecisionError] = useState(null);
  const [orderActionError, setOrderActionError] = useState(null);

  const activeConvIdRef = useRef(null);
  const requestSeqRef = useRef(0);
  const initialLoadDoneRef = useRef(false);
  const requirementCardRef = useRef(null);
  const comparisonPanelRef = useRef(null);
  const purchaseOrderPanelRef = useRef(null);

  const activeConversationId = activeConversation?.id || null;
  const activeProcReq =
    activeConversation?.procurement_request &&
    activeConversation.procurement_request.conversation_id === activeConversation.id
      ? activeConversation.procurement_request
      : null;
  const requirementState = activeProcReq?.structured_data || null;
  const requestStatus = activeProcReq?.status || 'DRAFT';
  const latestRecommendation = activeConversation?.latest_recommendation || null;
  const latestPurchaseOrder = activeConversation?.latest_purchase_order || null;
  const llmErrorBanner = requirementState?.last_llm_error || null;
  const isBusy =
    creatingNew ||
    sendingMessage ||
    savingRequirements ||
    confirmingRequirements ||
    evaluatingRecommendations ||
    submittingDecision ||
    placingOrder ||
    simulatingPayment ||
    advancingTracking;

  const applyConversationDetail = useCallback((detail) => {
    if (!detail || !detail.id) return;
    activeConvIdRef.current = detail.id;
    setActiveConversation(detail);
    try {
      window.sessionStorage.setItem(ACTIVE_CONV_STORAGE_KEY, String(detail.id));
    } catch {
      // Ignore sessionStorage restrictions
    }
  }, []);

  const loadConversationsList = useCallback(async (selectFirstIfNone = false) => {
    setLoadingList(true);
    try {
      const list = await fetchConversations();
      const items = Array.isArray(list) ? list : [];
      setConversations(items);
      if (selectFirstIfNone && items.length > 0) {
        let savedId = null;
        try {
          savedId = window.sessionStorage.getItem(ACTIVE_CONV_STORAGE_KEY);
        } catch {
          savedId = null;
        }
        if (savedId && items.some((c) => String(c.id) === String(savedId))) {
          return savedId;
        }
        return items[0].id;
      }
      return null;
    } catch (err) {
      setWorkspaceError(err.message || 'Could not load saved procurement sessions.');
      return null;
    } finally {
      setLoadingList(false);
    }
  }, []);

  const loadConversationById = useCallback(
    async (convId) => {
      if (!convId) return;
      const reqId = ++requestSeqRef.current;
      activeConvIdRef.current = convId;
      setWorkspaceError(null);
      setEvaluationError(null);
      setDecisionError(null);
      setOrderActionError(null);
      try {
        const detail = await fetchConversationDetail(convId);
        // Ignore stale responses if the user switched conversations while fetch was in flight
        if (requestSeqRef.current !== reqId || activeConvIdRef.current !== detail.id) {
          return;
        }
        applyConversationDetail(detail);
      } catch (err) {
        if (requestSeqRef.current === reqId) {
          setWorkspaceError(err.message || 'Failed to load selected conversation.');
        }
      }
    },
    [applyConversationDetail]
  );

  useEffect(() => {
    if (!backendOnline || initialLoadDoneRef.current) return;
    initialLoadDoneRef.current = true;
    let mounted = true;
    (async () => {
      const firstId = await loadConversationsList(true);
      const targetId = requestedConversationId || firstId;
      if (mounted && targetId && !activeConvIdRef.current) {
        await loadConversationById(targetId);
        if (requestedConversationId && onConversationOpened) {
          onConversationOpened();
        }
      }
    })();
    return () => {
      mounted = false;
    };
  }, [
    backendOnline,
    requestedConversationId,
    onConversationOpened,
    loadConversationsList,
    loadConversationById,
  ]);

  useEffect(() => {
    if (!backendOnline || !requestedConversationId) return;
    let mounted = true;
    (async () => {
      await loadConversationsList(false);
      if (mounted) {
        await loadConversationById(requestedConversationId);
        if (onConversationOpened) {
          onConversationOpened();
        }
      }
    })();
    return () => {
      mounted = false;
    };
  }, [backendOnline, requestedConversationId, onConversationOpened, loadConversationsList, loadConversationById]);

  const handleSelectConversation = async (convId) => {
    if (!convId || isBusy) return;
    await loadConversationById(convId);
  };

  const handleCreateNewConversation = async () => {
    if (isBusy) return;
    const reqId = ++requestSeqRef.current;
    setCreatingNew(true);
    setWorkspaceError(null);
    setEvaluationError(null);
    setDecisionError(null);
    setOrderActionError(null);
    try {
      const created = await createConversation({
        title: 'New Procurement Conversation',
        initial_message: null,
      });
      if (requestSeqRef.current === reqId) {
        applyConversationDetail(created);
      }
      await loadConversationsList(false);
    } catch (err) {
      setWorkspaceError(err.message || 'Unable to create new procurement conversation.');
    } finally {
      setCreatingNew(false);
    }
  };

  const handleSendMessage = async (content) => {
    if (isBusy) return;
    const reqId = ++requestSeqRef.current;
    const targetConvId = activeConversationId;
    setSendingMessage(true);
    setWorkspaceError(null);
    setEvaluationError(null);
    setDecisionError(null);
    setOrderActionError(null);
    try {
      let detail;
      if (!targetConvId) {
        detail = await createConversation({
          title: null,
          initial_message: content,
        });
      } else {
        detail = await sendConversationMessage(targetConvId, content);
      }
      if (requestSeqRef.current === reqId) {
        applyConversationDetail(detail);
      }
      await loadConversationsList(false);
    } catch (err) {
      setWorkspaceError(err.message || 'Failed to process procurement message.');
    } finally {
      setSendingMessage(false);
    }
  };

  const handleSaveManualRequirements = async (payload) => {
    if (!activeConversationId || isBusy) return;
    const reqId = ++requestSeqRef.current;
    const targetConvId = activeConversationId;
    setSavingRequirements(true);
    setWorkspaceError(null);
    setEvaluationError(null);
    setDecisionError(null);
    setOrderActionError(null);
    try {
      const detail = await updateConversationRequirements(targetConvId, payload);
      if (requestSeqRef.current === reqId && detail.id === targetConvId) {
        applyConversationDetail(detail);
      }
      await loadConversationsList(false);
    } finally {
      setSavingRequirements(false);
    }
  };

  const handleConfirmRequirements = async () => {
    if (!activeConversationId || isBusy) return;
    const reqId = ++requestSeqRef.current;
    const targetConvId = activeConversationId;
    setConfirmingRequirements(true);
    setWorkspaceError(null);
    setEvaluationError(null);
    setDecisionError(null);
    setOrderActionError(null);
    try {
      const detail = await confirmConversationRequirements(targetConvId);
      if (requestSeqRef.current === reqId && detail.id === targetConvId) {
        applyConversationDetail(detail);
      }
      await loadConversationsList(false);
    } catch (err) {
      setWorkspaceError(err.message || 'Unable to confirm procurement requirements.');
    } finally {
      setConfirmingRequirements(false);
    }
  };

  const handleEvaluateRecommendations = async () => {
    if (!activeConversationId || isBusy) return;
    const reqId = ++requestSeqRef.current;
    const targetConvId = activeConversationId;
    setEvaluatingRecommendations(true);
    setEvaluationError(null);
    setDecisionError(null);
    setOrderActionError(null);
    setWorkspaceError(null);
    try {
      const snapshot = await evaluateConversationRecommendations(targetConvId, {
        use_llm_explanation: true,
      });
      if (requestSeqRef.current === reqId && activeConvIdRef.current === targetConvId) {
        setActiveConversation((prev) =>
          prev && prev.id === targetConvId
            ? { ...prev, latest_recommendation: snapshot }
            : prev
        );
      }
    } catch (err) {
      if (requestSeqRef.current === reqId) {
        setEvaluationError(
          err.message || 'Failed to evaluate supplier offers against confirmed requirements.'
        );
      }
    } finally {
      setEvaluatingRecommendations(false);
    }
  };

  const handleSubmitDecision = async (snapshotId, payload) => {
    if (!activeConversationId || !snapshotId || isBusy) return;
    const reqId = ++requestSeqRef.current;
    const targetConvId = activeConversationId;
    setSubmittingDecision(true);
    setDecisionError(null);
    setOrderActionError(null);
    setWorkspaceError(null);
    try {
      const detail = await submitRecommendationDecision(targetConvId, snapshotId, payload);
      if (requestSeqRef.current === reqId && detail.id === targetConvId) {
        applyConversationDetail(detail);
      }
      await loadConversationsList(false);
      if (payload.decision === 'APPROVED') {
        setTimeout(() => {
          if (purchaseOrderPanelRef.current) {
            purchaseOrderPanelRef.current.scrollIntoView({ behavior: 'smooth', block: 'start' });
          }
        }, 120);
      }
    } catch (err) {
      if (requestSeqRef.current === reqId) {
        setDecisionError(err.message || 'Unable to record recommendation decision.');
      }
    } finally {
      setSubmittingDecision(false);
    }
  };

  const handlePlaceOrder = async (poId, payload) => {
    if (!activeConversationId || !poId || isBusy) return;
    const reqId = ++requestSeqRef.current;
    const targetConvId = activeConversationId;
    setPlacingOrder(true);
    setOrderActionError(null);
    setWorkspaceError(null);
    try {
      const poResponse = await placePurchaseOrder(targetConvId, poId, payload);
      if (requestSeqRef.current === reqId && activeConvIdRef.current === targetConvId) {
        setActiveConversation((prev) =>
          prev && prev.id === targetConvId
            ? { ...prev, latest_purchase_order: poResponse }
            : prev
        );
      }
      const detail = await fetchConversationDetail(targetConvId);
      if (requestSeqRef.current === reqId && detail.id === targetConvId) {
        applyConversationDetail(detail);
      }
      await loadConversationsList(false);
    } catch (err) {
      if (requestSeqRef.current === reqId) {
        setOrderActionError(err.message || 'Failed to place official Purchase Order.');
      }
    } finally {
      setPlacingOrder(false);
    }
  };

  const handleSimulatePayment = async (poId, payload) => {
    if (!activeConversationId || !poId || isBusy) return;
    const reqId = ++requestSeqRef.current;
    const targetConvId = activeConversationId;
    setSimulatingPayment(true);
    setOrderActionError(null);
    setWorkspaceError(null);
    try {
      const poResponse = await submitSimulatedPayment(targetConvId, poId, payload);
      if (requestSeqRef.current === reqId && activeConvIdRef.current === targetConvId) {
        setActiveConversation((prev) =>
          prev && prev.id === targetConvId
            ? { ...prev, latest_purchase_order: poResponse }
            : prev
        );
      }
      const detail = await fetchConversationDetail(targetConvId);
      if (requestSeqRef.current === reqId && detail.id === targetConvId) {
        applyConversationDetail(detail);
      }
      await loadConversationsList(false);
    } catch (err) {
      if (requestSeqRef.current === reqId) {
        setOrderActionError(err.message || 'Failed to execute simulated payment.');
      }
    } finally {
      setSimulatingPayment(false);
    }
  };

  const handleAdvanceOrderTracking = async (poId, payload) => {
    if (!activeConversationId || !poId || isBusy) return;
    const reqId = ++requestSeqRef.current;
    const targetConvId = activeConversationId;
    setAdvancingTracking(true);
    setOrderActionError(null);
    setWorkspaceError(null);
    try {
      const poResponse = await advancePurchaseOrderTracking(targetConvId, poId, payload);
      if (requestSeqRef.current === reqId && activeConvIdRef.current === targetConvId) {
        setActiveConversation((prev) =>
          prev && prev.id === targetConvId
            ? { ...prev, latest_purchase_order: poResponse }
            : prev
        );
      }
      const detail = await fetchConversationDetail(targetConvId);
      if (requestSeqRef.current === reqId && detail.id === targetConvId) {
        applyConversationDetail(detail);
      }
      await loadConversationsList(false);
    } catch (err) {
      if (requestSeqRef.current === reqId) {
        setOrderActionError(err.message || 'Failed to advance simulated order tracking.');
      }
    } finally {
      setAdvancingTracking(false);
    }
  };

  const handleFocusRequirementCard = () => {
    if (requirementCardRef.current) {
      requirementCardRef.current.scrollIntoView({ behavior: 'smooth', block: 'start' });
    }
  };

  const handleScrollToComparison = () => {
    if (comparisonPanelRef.current) {
      comparisonPanelRef.current.scrollIntoView({ behavior: 'smooth', block: 'start' });
    }
  };

  const handleScrollToPurchaseOrder = () => {
    if (purchaseOrderPanelRef.current) {
      purchaseOrderPanelRef.current.scrollIntoView({ behavior: 'smooth', block: 'start' });
    }
  };

  const handleScrollToTracking = () => {
    const trackingEl = document.getElementById('po-tracking-section');
    if (trackingEl) {
      trackingEl.scrollIntoView({ behavior: 'smooth', block: 'start' });
      return;
    }
    if (purchaseOrderPanelRef.current) {
      purchaseOrderPanelRef.current.scrollIntoView({ behavior: 'smooth', block: 'start' });
    }
  };

  const formatWorkspaceINR = (amount) => {
    if (amount === null || amount === undefined || amount === '') return '—';
    const num = Number(amount);
    if (Number.isNaN(num)) return `₹${amount}`;
    return new Intl.NumberFormat('en-IN', {
      style: 'currency',
      currency: 'INR',
      minimumFractionDigits: 2,
    }).format(num);
  };

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: '1.5rem' }}>
      {workspaceError && (
        <div
          className="alert-banner alert-error"
          style={{ marginBottom: 0, marginTop: 0 }}
          role="alert"
        >
          <strong>Workspace Notice:</strong> {workspaceError}
        </div>
      )}

      {/* Compact 4-Stage Workflow Status & Quick-Navigation Bar */}
      <section
        className="workspace-stage-bar"
        aria-label="Workflow Status and Quick Navigation"
      >
        {/* Stage 1: Requirement Specification */}
        <div className="stage-bar-card">
          <div className="stage-bar-top">
            <span className="stage-bar-step">1. Requirements</span>
            {requestStatus === 'CONFIRMED' ? (
              <span className="badge badge-ok">Confirmed</span>
            ) : requestStatus === 'PENDING_CONFIRMATION' ? (
              <span className="badge badge-info">Ready to Confirm</span>
            ) : requestStatus === 'NEEDS_CLARIFICATION' ? (
              <span className="badge badge-warn">Clarification Needed</span>
            ) : (
              <span className="badge badge-info">Draft</span>
            )}
          </div>
          <div className="stage-bar-summary">
            {requirementState?.item_name ? (
              <>
                <strong>{requirementState.item_name}</strong>
                {requirementState.quantity ? ` (${requirementState.quantity} units)` : ''}
                {requirementState.delivery_location ? ` • ${requirementState.delivery_location}` : ''}
              </>
            ) : (
              'No item specification confirmed yet'
            )}
          </div>
          <div className="stage-bar-actions">
            <button
              type="button"
              className="btn-xs-outline"
              onClick={handleFocusRequirementCard}
            >
              View Specification
            </button>
          </div>
        </div>

        {/* Stage 2: Supplier Comparison & Approval */}
        <div className="stage-bar-card">
          <div className="stage-bar-top">
            <span className="stage-bar-step">2. Supplier Comparison</span>
            {latestRecommendation ? (
              latestRecommendation.is_stale ? (
                <span className="badge badge-warn">Out of Date</span>
              ) : latestRecommendation.user_decision === 'APPROVED' ? (
                <span className="badge badge-ok">Approved</span>
              ) : latestRecommendation.user_decision === 'REJECTED' ? (
                <span className="badge badge-error">Rejected</span>
              ) : latestRecommendation.user_decision === 'MODIFIED' ? (
                <span className="badge badge-warn">Revision Requested</span>
              ) : (
                <span className="badge badge-info">
                  {latestRecommendation.eligible_count} of{' '}
                  {latestRecommendation.total_candidates_evaluated} Eligible
                </span>
              )
            ) : requestStatus === 'CONFIRMED' ? (
              <span className="badge badge-info">Ready to Evaluate</span>
            ) : (
              <span className="badge badge-info">Awaiting Confirmation</span>
            )}
          </div>
          <div className="stage-bar-summary">
            {latestRecommendation?.recommended_offer ? (
              <>
                Top: <strong>{latestRecommendation.recommended_offer.supplier_name}</strong>
              </>
            ) : latestRecommendation ? (
              `${latestRecommendation.eligible_count} eligible supplier offer(s) evaluated`
            ) : (
              'Confirm requirements to compare suppliers'
            )}
          </div>
          <div className="stage-bar-actions">
            <button
              type="button"
              className="btn-xs-outline"
              onClick={handleScrollToComparison}
            >
              Jump to Supplier Comparison
            </button>
          </div>
        </div>

        {/* Stage 3: Purchase Order & Payment */}
        <div className="stage-bar-card">
          <div className="stage-bar-top">
            <span className="stage-bar-step">3. Order &amp; Payment</span>
            {latestPurchaseOrder ? (
              latestPurchaseOrder.status === 'DRAFT' ? (
                <span className="badge badge-warn">PO Draft</span>
              ) : latestPurchaseOrder.status === 'PLACED' ? (
                <span className="badge badge-info">Placed (Unpaid)</span>
              ) : latestPurchaseOrder.status === 'PAYMENT_FAILED' ? (
                <span className="badge badge-error">Payment Retry</span>
              ) : (
                <span className="badge badge-ok">Paid &amp; Confirmed</span>
              )
            ) : (
              <span className="badge badge-info">No PO Yet</span>
            )}
          </div>
          <div className="stage-bar-summary">
            {latestPurchaseOrder ? (
              <>
                <strong className="font-mono">{latestPurchaseOrder.po_number}</strong> &bull;{' '}
                <span className="font-mono">{formatWorkspaceINR(latestPurchaseOrder.total_amount)}</span>
              </>
            ) : (
              'Created upon supplier offer approval'
            )}
          </div>
          <div className="stage-bar-actions">
            <button
              type="button"
              className="btn-xs-outline"
              onClick={handleScrollToPurchaseOrder}
              disabled={!latestPurchaseOrder}
            >
              Jump to Purchase Order &amp; Payment
            </button>
          </div>
        </div>

        {/* Stage 4: Delivery Tracking & History */}
        <div className="stage-bar-card">
          <div className="stage-bar-top">
            <span className="stage-bar-step">4. Delivery Tracking</span>
            {latestPurchaseOrder?.status === 'DELIVERED' ? (
              <span className="badge badge-ok">Delivered</span>
            ) : latestPurchaseOrder?.status === 'SHIPPED' ? (
              <span className="badge badge-info">Shipped</span>
            ) : latestPurchaseOrder?.status === 'CONFIRMED' ? (
              <span className="badge badge-info">Ready to Ship</span>
            ) : (
              <span className="badge badge-info">Pending Payment</span>
            )}
          </div>
          <div className="stage-bar-summary">
            {latestPurchaseOrder?.status === 'DELIVERED'
              ? 'Order fulfilled & recorded in history'
              : latestPurchaseOrder?.status === 'SHIPPED'
              ? 'Simulated shipment in transit'
              : latestPurchaseOrder?.status === 'CONFIRMED'
              ? 'Ready for simulated shipment dispatch'
              : 'Tracks delivery after payment confirmation'}
          </div>
          <div className="stage-bar-actions">
            <button
              type="button"
              className="btn-xs-outline"
              onClick={handleScrollToTracking}
              disabled={!latestPurchaseOrder}
            >
              Jump to Tracking
            </button>
            {onOpenHistory && (
              <button
                type="button"
                className="btn-xs-outline"
                onClick={onOpenHistory}
              >
                Order History
              </button>
            )}
          </div>
        </div>
      </section>

      <div className="workspace-grid">
        <ConversationSidebar
          conversations={conversations}
          activeConversationId={activeConversationId}
          loadingList={loadingList}
          creatingNew={creatingNew}
          isBusy={isBusy}
          onSelectConversation={handleSelectConversation}
          onCreateConversation={handleCreateNewConversation}
          onRefreshList={() => loadConversationsList(false)}
          onOpenHistory={onOpenHistory}
        />

        <ChatPanel
          key={`chat-${activeConversationId || 'empty'}`}
          conversation={activeConversation}
          requirementState={requirementState}
          requestStatus={requestStatus}
          sendingMessage={sendingMessage}
          llmErrorBanner={llmErrorBanner}
          onSendMessage={handleSendMessage}
        />

        <div ref={requirementCardRef} className="workspace-right-col">
          <RequirementSummaryCard
            key={`req-${activeConversationId || 'empty'}`}
            conversationId={activeConversationId}
            requirementState={requirementState}
            requestStatus={requestStatus}
            savingRequirements={savingRequirements}
            confirmingRequirements={confirmingRequirements}
            onSaveManualRequirements={handleSaveManualRequirements}
            onConfirmRequirements={handleConfirmRequirements}
          />
        </div>
      </div>

      <div ref={comparisonPanelRef}>
        <SupplierComparisonPanel
          key={`comp-${activeConversationId || 'empty'}`}
          conversationId={activeConversationId}
          requestStatus={requestStatus}
          requirementState={requirementState}
          recommendationSnapshot={latestRecommendation}
          evaluating={evaluatingRecommendations}
          evaluationError={evaluationError}
          onEvaluateRecommendations={handleEvaluateRecommendations}
          onFocusRequirementCard={handleFocusRequirementCard}
          submittingDecision={submittingDecision}
          decisionError={decisionError}
          onSubmitDecision={handleSubmitDecision}
          latestPurchaseOrder={latestPurchaseOrder}
          onScrollToPurchaseOrder={handleScrollToPurchaseOrder}
        />
      </div>

      {latestPurchaseOrder && (
        <div ref={purchaseOrderPanelRef}>
          <PurchaseOrderPanel
            key={`po-${latestPurchaseOrder.id}`}
            conversationId={activeConversationId}
            purchaseOrder={latestPurchaseOrder}
            placingOrder={placingOrder}
            simulatingPayment={simulatingPayment}
            advancingTracking={advancingTracking}
            orderActionError={orderActionError}
            onPlaceOrder={handlePlaceOrder}
            onSimulatePayment={handleSimulatePayment}
            onAdvanceTracking={handleAdvanceOrderTracking}
          />
        </div>
      )}
    </div>
  );
}


