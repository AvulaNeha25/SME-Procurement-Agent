import React from 'react';

export default function SystemStatus({
  healthState,
  readinessState,
  ollamaState,
  isChecking,
  onRefresh,
  apiBaseUrl,
}) {
  return (
    <section className="status-card" aria-label="System Diagnostics">
      <div className="status-header">
        <div>
          <h2>System Diagnostics &amp; Connectivity</h2>
          <p className="subtitle">
            Target API Endpoint: <code>{apiBaseUrl}</code>
          </p>
        </div>
        <button
          type="button"
          className="btn-refresh"
          onClick={onRefresh}
          disabled={isChecking}
        >
          {isChecking ? 'Checking...' : 'Refresh Status'}
        </button>
      </div>

      <div className="status-grid">
        {/* Backend Liveness Pill */}
        <div className="status-item">
          <span className="status-label">Backend API Process:</span>
          {healthState.loading ? (
            <span className="badge badge-loading">Checking...</span>
          ) : healthState.online ? (
            <span className="badge badge-ok">Backend Online (v{healthState.version})</span>
          ) : (
            <span className="badge badge-error">Backend Disconnected</span>
          )}
        </div>

        {/* Database Readiness Pill */}
        <div className="status-item">
          <span className="status-label">PostgreSQL Database:</span>
          {readinessState.loading ? (
            <span className="badge badge-loading">Checking...</span>
          ) : readinessState.ready ? (
            <span className="badge badge-ok">
              Database Ready ({readinessState.dbName || 'sme_procurement'})
            </span>
          ) : (
            <span className="badge badge-error">
              {readinessState.error || 'Database Unavailable'}
            </span>
          )}
        </div>

        {/* Local Ollama AI Engine Pill */}
        {ollamaState && (
          <div className="status-item">
            <span className="status-label">Local AI Engine (Ollama):</span>
            {ollamaState.loading ? (
              <span className="badge badge-loading">Checking...</span>
            ) : ollamaState.online && ollamaState.modelAvailable ? (
              <span className="badge badge-ok">
                Ready ({ollamaState.model || 'qwen2.5:1.5b'})
              </span>
            ) : ollamaState.online ? (
              <span className="badge badge-warn">
                Model Missing ({ollamaState.model || 'qwen2.5:1.5b'})
              </span>
            ) : (
              <span className="badge badge-warn">
                Offline (Manual Form Active)
              </span>
            )}
          </div>
        )}
      </div>

      {!healthState.loading && !healthState.online && (
        <div className="alert-banner alert-error" role="alert">
          <strong>Backend Unreachable:</strong> Could not connect to the FastAPI backend at{' '}
          <code>{apiBaseUrl}</code>. Ensure the backend server is running and click &ldquo;Refresh Status&rdquo;.
        </div>
      )}

      {ollamaState && !ollamaState.loading && (!ollamaState.online || !ollamaState.modelAvailable) && healthState.online && (
        <div className="alert-banner alert-warn" role="status">
          <strong>Local Ollama Notice:</strong>{' '}
          {ollamaState.error ||
            `Local Ollama model (${ollamaState.model || 'qwen2.5:1.5b'}) is currently unavailable.`}{' '}
          Conversations and manual requirement editing remain fully operational.
        </div>
      )}
    </section>
  );
}

