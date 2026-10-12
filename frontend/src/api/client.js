const API_BASE_URL = import.meta.env.VITE_API_BASE_URL || 'http://127.0.0.1:8000/api/v1';

async function parseJsonOrThrow(response, defaultErrorMessage) {
  const data = await response.json().catch(() => null);
  if (!response.ok) {
    const detail =
      (data && (typeof data.detail === 'string' ? data.detail : JSON.stringify(data.detail))) ||
      defaultErrorMessage ||
      `Request failed with status ${response.status}`;
    throw new Error(detail);
  }
  return data;
}

export async function fetchHealth() {
  const response = await fetch(`${API_BASE_URL}/health`, {
    method: 'GET',
    headers: { Accept: 'application/json' },
  });
  if (!response.ok) {
    throw new Error(`Health check failed with status ${response.status}`);
  }
  return response.json();
}

export async function fetchReadiness() {
  const response = await fetch(`${API_BASE_URL}/ready`, {
    method: 'GET',
    headers: { Accept: 'application/json' },
  });
  const data = await response.json().catch(() => null);
  return {
    ok: response.ok,
    status: response.status,
    data,
  };
}

export async function fetchOffers() {
  const response = await fetch(`${API_BASE_URL}/offers`, {
    method: 'GET',
    headers: { Accept: 'application/json' },
  });
  if (!response.ok) {
    throw new Error(`Failed to load supplier offers (HTTP ${response.status})`);
  }
  return response.json();
}

export async function fetchOllamaStatus() {
  const response = await fetch(`${API_BASE_URL}/ollama/status`, {
    method: 'GET',
    headers: { Accept: 'application/json' },
  });
  return parseJsonOrThrow(response, 'Failed to check local Ollama status');
}

export async function fetchConversations() {
  const response = await fetch(`${API_BASE_URL}/conversations`, {
    method: 'GET',
    headers: { Accept: 'application/json' },
  });
  return parseJsonOrThrow(response, 'Failed to load saved conversations');
}

export async function createConversation({ title = null, initial_message = null } = {}) {
  const response = await fetch(`${API_BASE_URL}/conversations`, {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      Accept: 'application/json',
    },
    body: JSON.stringify({ title, initial_message }),
  });
  return parseJsonOrThrow(response, 'Failed to create procurement conversation');
}

export async function fetchConversationDetail(conversationId) {
  const response = await fetch(`${API_BASE_URL}/conversations/${conversationId}`, {
    method: 'GET',
    headers: { Accept: 'application/json' },
  });
  return parseJsonOrThrow(response, 'Failed to load conversation details');
}

export async function sendConversationMessage(conversationId, content) {
  const response = await fetch(`${API_BASE_URL}/conversations/${conversationId}/messages`, {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      Accept: 'application/json',
    },
    body: JSON.stringify({ content }),
  });
  return parseJsonOrThrow(response, 'Failed to send procurement message');
}

export async function updateConversationRequirements(conversationId, requirementPayload) {
  const response = await fetch(`${API_BASE_URL}/conversations/${conversationId}/requirements`, {
    method: 'PUT',
    headers: {
      'Content-Type': 'application/json',
      Accept: 'application/json',
    },
    body: JSON.stringify(requirementPayload),
  });
  return parseJsonOrThrow(response, 'Failed to update structured requirements');
}

export async function confirmConversationRequirements(conversationId) {
  const response = await fetch(`${API_BASE_URL}/conversations/${conversationId}/confirm`, {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      Accept: 'application/json',
    },
  });
  return parseJsonOrThrow(response, 'Failed to confirm procurement requirements');
}

export async function evaluateConversationRecommendations(
  conversationId,
  { use_llm_explanation = true } = {}
) {
  const response = await fetch(
    `${API_BASE_URL}/conversations/${conversationId}/recommendations/evaluate`,
    {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        Accept: 'application/json',
      },
      body: JSON.stringify({ use_llm_explanation }),
    }
  );
  return parseJsonOrThrow(response, 'Failed to evaluate supplier recommendations');
}

export async function fetchLatestRecommendations(conversationId) {
  const response = await fetch(
    `${API_BASE_URL}/conversations/${conversationId}/recommendations/latest`,
    {
      method: 'GET',
      headers: { Accept: 'application/json' },
    }
  );
  return parseJsonOrThrow(response, 'Failed to load latest supplier recommendations');
}

export async function submitRecommendationDecision(
  conversationId,
  snapshotId,
  { decision, selected_offer_id = null, notes = null }
) {
  const response = await fetch(
    `${API_BASE_URL}/conversations/${conversationId}/recommendations/${snapshotId}/decision`,
    {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        Accept: 'application/json',
      },
      body: JSON.stringify({
        decision,
        selected_offer_id,
        notes,
      }),
    }
  );
  return parseJsonOrThrow(response, 'Failed to record supplier recommendation decision');
}

export async function fetchLatestPurchaseOrder(conversationId) {
  const response = await fetch(
    `${API_BASE_URL}/conversations/${conversationId}/purchase-orders/latest`,
    {
      method: 'GET',
      headers: { Accept: 'application/json' },
    }
  );
  return parseJsonOrThrow(response, 'Failed to load latest purchase order');
}

export async function placePurchaseOrder(
  conversationId,
  poId,
  { confirm_order_placement = false, placement_notes = null } = {}
) {
  const response = await fetch(
    `${API_BASE_URL}/conversations/${conversationId}/purchase-orders/${poId}/place`,
    {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        Accept: 'application/json',
      },
      body: JSON.stringify({
        confirm_order_placement: Boolean(confirm_order_placement),
        placement_notes,
      }),
    }
  );
  return parseJsonOrThrow(response, 'Failed to place purchase order');
}

export async function submitSimulatedPayment(
  conversationId,
  poId,
  {
    simulated_outcome,
    payment_method = 'Simulated NEFT / Corporate Bank Transfer',
    failure_reason = null,
  }
) {
  const response = await fetch(
    `${API_BASE_URL}/conversations/${conversationId}/purchase-orders/${poId}/payments/simulate`,
    {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        Accept: 'application/json',
      },
      body: JSON.stringify({
        simulated_outcome,
        payment_method,
        failure_reason,
      }),
    }
  );
  return parseJsonOrThrow(response, 'Failed to process simulated payment');
}

export async function advancePurchaseOrderTracking(
  conversationId,
  poId,
  { target_status, tracking_notes = null }
) {
  const response = await fetch(
    `${API_BASE_URL}/conversations/${conversationId}/purchase-orders/${poId}/advance-tracking`,
    {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        Accept: 'application/json',
      },
      body: JSON.stringify({
        target_status,
        tracking_notes,
      }),
    }
  );
  return parseJsonOrThrow(response, 'Failed to advance simulated order tracking');
}

export async function fetchProcurementHistory() {
  const response = await fetch(`${API_BASE_URL}/conversations/procurement-history`, {
    method: 'GET',
    headers: { Accept: 'application/json' },
  });
  return parseJsonOrThrow(response, 'Failed to load procurement history');
}

export function getConfiguredApiBaseUrl() {
  return API_BASE_URL;
}




