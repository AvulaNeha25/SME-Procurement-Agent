import React, { useState, useEffect, useCallback } from 'react';
import {
  fetchHealth,
  fetchReadiness,
  fetchOffers,
  fetchOllamaStatus,
  getConfiguredApiBaseUrl,
} from './api/client';
import SystemStatus from './components/SystemStatus';
import SampleOffersList from './components/SampleOffersList';
import ProcurementWorkspace from './components/ProcurementWorkspace';
import ProcurementHistoryPanel from './components/ProcurementHistoryPanel';
import './App.css';

export default function App() {
  const [activeTab, setActiveTab] = useState('workspace'); // 'workspace' | 'history' | 'system'
  const [requestedConversationId, setRequestedConversationId] = useState(null);

  const [healthState, setHealthState] = useState({
    loading: true,
    online: false,
    version: null,
  });

  const [readinessState, setReadinessState] = useState({
    loading: true,
    ready: false,
    dbName: null,
    error: null,
  });

  const [ollamaState, setOllamaState] = useState({
    loading: true,
    online: false,
    model: 'qwen2.5:1.5b',
    modelAvailable: false,
    error: null,
  });

  const [offersState, setOffersState] = useState({
    loading: true,
    error: null,
    items: [],
  });

  const [isChecking, setIsChecking] = useState(false);

  const loadAllDiagnostics = useCallback(async () => {
    setIsChecking(true);
    setHealthState((prev) => ({ ...prev, loading: true }));
    setReadinessState((prev) => ({ ...prev, loading: true }));
    setOllamaState((prev) => ({ ...prev, loading: true }));
    setOffersState((prev) => ({ ...prev, loading: true, error: null }));

    // 1. Check Backend Health
    let backendOnline = false;
    try {
      const h = await fetchHealth();
      backendOnline = h.status === 'healthy';
      setHealthState({
        loading: false,
        online: backendOnline,
        version: h.version || '1.0.0',
      });
    } catch {
      setHealthState({
        loading: false,
        online: false,
        version: null,
      });
    }

    if (!backendOnline) {
      setReadinessState({
        loading: false,
        ready: false,
        dbName: null,
        error: 'Backend Offline',
      });
      setOllamaState({
        loading: false,
        online: false,
        model: 'qwen2.5:1.5b',
        modelAvailable: false,
        error: 'Cannot check Ollama while backend API is disconnected.',
      });
      setOffersState({
        loading: false,
        error: 'Cannot retrieve inventory while backend API is disconnected.',
        items: [],
      });
      setIsChecking(false);
      return;
    }

    // 2. Check Database Readiness
    try {
      const r = await fetchReadiness();
      const dbReady = Boolean(r.ok && r.data?.database?.connected);
      setReadinessState({
        loading: false,
        ready: dbReady,
        dbName: r.data?.database?.database_name || null,
        error: r.data?.database?.error || (dbReady ? null : 'Database Not Ready'),
      });
    } catch {
      setReadinessState({
        loading: false,
        ready: false,
        dbName: null,
        error: 'Readiness check failed',
      });
    }

    // 3. Check Local Ollama Status
    try {
      const o = await fetchOllamaStatus();
      setOllamaState({
        loading: false,
        online: Boolean(o.available),
        model: o.configured_model || 'qwen2.5:1.5b',
        modelAvailable: Boolean(o.model_present),
        error: o.error || null,
      });
    } catch (err) {
      setOllamaState({
        loading: false,
        online: false,
        model: 'qwen2.5:1.5b',
        modelAvailable: false,
        error: err.message || 'Ollama status check failed',
      });
    }

    // 4. Load Sample Offers
    try {
      const offers = await fetchOffers();
      setOffersState({
        loading: false,
        error: null,
        items: Array.isArray(offers) ? offers : [],
      });
    } catch (err) {
      setOffersState({
        loading: false,
        error: err.message || 'Failed to load supplier offers from backend.',
        items: [],
      });
    }

    setIsChecking(false);
  }, []);

  useEffect(() => {
    loadAllDiagnostics();
  }, [loadAllDiagnostics]);

  return (
    <div className="app-shell">
      <header className="app-header">
        <div className="header-inner">
          <div className="brand-block">
            <div className="brand-emblem" aria-hidden="true">
              SME
            </div>
            <div>
              <h1>AI Agent for SME Procurement</h1>
              <p className="header-tag">
                Classic Enterprise Workspace &bull; Conversational Requirement Engine &amp; Supplier Catalog
              </p>
            </div>
          </div>

          <nav className="app-nav" aria-label="Primary Navigation">
            <button
              type="button"
              className={`nav-tab ${activeTab === 'workspace' ? 'nav-tab-active' : ''}`}
              onClick={() => setActiveTab('workspace')}
            >
              Procurement Workspace
              <span className="nav-tab-badge">Active</span>
            </button>
            <button
              type="button"
              className={`nav-tab ${activeTab === 'history' ? 'nav-tab-active' : ''}`}
              onClick={() => setActiveTab('history')}
            >
              Procurement History
              <span className="nav-tab-badge">Orders &amp; Audit</span>
            </button>
            <button
              type="button"
              className={`nav-tab ${activeTab === 'system' ? 'nav-tab-active' : ''}`}
              onClick={() => setActiveTab('system')}
            >
              System &amp; Demo Inventory
              <span className="nav-tab-badge">
                {offersState.items.length > 0 ? `${offersState.items.length} Offers` : 'Catalog'}
              </span>
            </button>
          </nav>
        </div>
      </header>

      {/* Always-visible Telemetry Strip */}
      <div className="telemetry-strip" role="region" aria-label="Live System Telemetry">
        <div className="telemetry-inner">
          <div className="telemetry-pills">
            <span className="telemetry-item">
              <span
                className={`telemetry-dot ${
                  healthState.loading
                    ? 'dot-warn'
                    : healthState.online
                    ? 'dot-ok'
                    : 'dot-err'
                }`}
              />
              Backend API:{' '}
              <strong>
                {healthState.loading
                  ? 'Checking...'
                  : healthState.online
                  ? `Online (v${healthState.version})`
                  : 'Offline'}
              </strong>
            </span>

            <span className="telemetry-item">
              <span
                className={`telemetry-dot ${
                  readinessState.loading
                    ? 'dot-warn'
                    : readinessState.ready
                    ? 'dot-ok'
                    : 'dot-err'
                }`}
              />
              PostgreSQL:{' '}
              <strong>
                {readinessState.loading
                  ? 'Checking...'
                  : readinessState.ready
                  ? `Ready (${readinessState.dbName || 'sme_procurement'})`
                  : 'Unavailable'}
              </strong>
            </span>

            <span className="telemetry-item">
              <span
                className={`telemetry-dot ${
                  ollamaState.loading
                    ? 'dot-warn'
                    : ollamaState.online && ollamaState.modelAvailable
                    ? 'dot-ok'
                    : 'dot-warn'
                }`}
              />
              Local AI ({ollamaState.model}):{' '}
              <strong>
                {ollamaState.loading
                  ? 'Checking...'
                  : ollamaState.online && ollamaState.modelAvailable
                  ? 'Ready'
                  : 'Manual Mode / Offline'}
              </strong>
            </span>
          </div>

          <div style={{ display: 'flex', alignItems: 'center', gap: '0.75rem' }}>
            <button
              type="button"
              className="btn-link-subtle"
              onClick={loadAllDiagnostics}
              disabled={isChecking}
            >
              {isChecking ? 'Refreshing...' : 'Refresh Telemetry'}
            </button>
          </div>
        </div>
      </div>

      <main className="app-main">
        {activeTab === 'workspace' ? (
          <ProcurementWorkspace
            backendOnline={healthState.online}
            requestedConversationId={requestedConversationId}
            onConversationOpened={() => setRequestedConversationId(null)}
            onOpenHistory={() => setActiveTab('history')}
          />
        ) : activeTab === 'history' ? (
          <ProcurementHistoryPanel
            backendOnline={healthState.online}
            onReopenConversation={(convId) => {
              setRequestedConversationId(convId);
              setActiveTab('workspace');
            }}
          />
        ) : (
          <>
            <SystemStatus
              healthState={healthState}
              readinessState={readinessState}
              ollamaState={ollamaState}
              isChecking={isChecking}
              onRefresh={loadAllDiagnostics}
              apiBaseUrl={getConfiguredApiBaseUrl()}
            />

            <SampleOffersList offersState={offersState} />
          </>
        )}
      </main>

      <footer className="app-footer">
        <p style={{ margin: 0 }}>
          Local-First SME Procurement Assistant &bull; PostgreSQL 18.6 + FastAPI + Local Ollama (
          {ollamaState.model}) + React
        </p>
      </footer>
    </div>
  );
}

