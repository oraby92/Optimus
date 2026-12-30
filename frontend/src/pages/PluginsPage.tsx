import React, { useState, useEffect } from 'react';
import { useNavigate } from 'react-router';
import { ArrowLeft, Plus, Puzzle, Trash2, Pencil, Power, Terminal, Globe, Code2, X, Search } from 'lucide-react';
import { apiFetch } from '../lib/api';
import type { McpServer, McpServerFormValues, McpServerType } from '../types/mcp';

const STORAGE_KEY = 'openultron-mcp-servers';

const EMPTY_FORM: McpServerFormValues = {
  name: '',
  type: 'stdio',
  command: '',
  argsText: '',
  envText: '',
  url: '',
  headersText: '',
  authType: 'none',
  headerName: '',
  jsonText: ''
};

function loadServers(): McpServer[] {
  try {
    const raw = localStorage.getItem(STORAGE_KEY);
    if (!raw) return [];
    const parsed = JSON.parse(raw);
    return (Array.isArray(parsed) ? parsed : []) as McpServer[];
  } catch {
    return [];
  }
}

function saveServers(servers: McpServer[]): void {
  localStorage.setItem(STORAGE_KEY, JSON.stringify(servers));
}

function parseKeyValueLines(text: string, separator?: string): Record<string, string> {
  const sep = separator || '=';
  const result: Record<string, string> = {};
  text.split('\n').map((line) => line.trim()).filter(Boolean).forEach((line: string) => {
    const idx = line.indexOf(sep);
    if (idx > 0) {
      const key = line.slice(0, idx).trim();
      const val = line.slice(idx + 1).trim();
      if (key) result[key] = val;
    }
  });
  return result;
}

function formatKeyValueLines(obj: Record<string, string>, separator?: string): string {
  const sep = separator || '=';
  if (!obj) return '';
  return Object.entries(obj).map(([k, v]) => (sep === '=' ? k + '=' + v : k + ': ' + v)).join('\n');
}

function validateForm(values: McpServerFormValues): [boolean, string | null] {
  if (!values.name.trim()) return [false, 'Name is required'];
  if (values.type === 'stdio' && !values.command.trim()) return [false, 'Command is required for stdio'];
  if (values.type !== 'stdio' && !values.url.trim()) return [false, 'URL is required for HTTP/SSE'];
  return [true, null];
}

export function PluginsPage() {
  const navigate = useNavigate();
  const [servers, setServers] = useState<McpServer[]>(loadServers());
  const [isModalOpen, setIsModalOpen] = useState(false);
  const [editingId, setEditingId] = useState<string | null>(null);
  const [formData, setFormData] = useState<McpServerFormValues>(EMPTY_FORM);
  const [activeTab, setActiveTab] = useState<'form' | 'json'>('form');
  const [filterText, setFilterText] = useState('');
  const [jsonText, setJsonText] = useState('');
  const [errorMessage, setErrorMessage] = useState<string>('');

  useEffect(() => {
    setServers(loadServers());
  }, []);

  const [oauthStatus, setOauthStatus] = useState('');
  const [loginUrl, setLoginUrl] = useState('');

  const mcpPost = async (path: string, body: object) => {
    const res = await apiFetch(`/api/mcp/${path}`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(data.detail || `HTTP ${res.status}`);
    return data;
  };

  const handleOAuthLogin = async () => {
    const serverUrl = formData.url.trim();
    if (!serverUrl) {
      setOauthStatus('Enter the server URL first.');
      return;
    }
    // Open before the first await, otherwise the popup blocker steps in.
    const popup = window.open('', 'mcp-oauth', 'width=600,height=700');
    setLoginUrl('');
    setOauthStatus('Starting sign-in...');
    try {
      const { authorizationUrl } = await mcpPost('oauth/start', { serverUrl });
      if (popup) popup.location.href = authorizationUrl;
      setLoginUrl(authorizationUrl);
      setOauthStatus('Waiting for you to approve in the browser...');
      for (let i = 0; i < 150; i++) {
        await new Promise((r) => setTimeout(r, 2000));
        const { connected } = await mcpPost('oauth/status', { serverUrl });
        if (!connected) continue;
        setLoginUrl('');
        const test = await mcpPost('test', { serverUrl });
        setOauthStatus(test.ok ? `Connected: ${test.tools.length} tools available.` : `Signed in, but the test failed: ${test.error}`);
        return;
      }
      setOauthStatus('Sign-in timed out. Please try again.');
    } catch (e) {
      popup?.close();
      setOauthStatus(e instanceof Error ? e.message : String(e));
    }
  };

  const handleDelete = (id: string) => {
    if (!confirm('Delete this MCP server?')) return;
    setServers(prev => prev.filter(s => s.id !== id));
  };

  const handleImportJson = (jsonText: string) => {
    if (!jsonText.trim()) return;

    try {
      const parsed = JSON.parse(jsonText);
      const imported = Array.isArray(parsed) ? parsed : [parsed];
      
      let updatedServers: McpServer[];
      try {
        const saved = localStorage.getItem(STORAGE_KEY);
        if (saved) {
          updatedServers = [...servers, ...imported];
        } else {
          updatedServers = imported;
        }
      } catch (e) {
        updatedServers = [...servers, ...imported];
      }
      
      setServers(updatedServers);
    } catch (e: unknown) {
      console.error(e);
      setErrorMessage('Invalid JSON. Expected an array of objects, or a single object.');
      setIsModalOpen(false);
      return;
    }
  };

  const handleSubmit = () => {
    if (activeTab === 'json') {
      handleImportJson(jsonText);
      setIsModalOpen(false);
      setJsonText('');
      setErrorMessage('');
      return;
    }

    const [valid, error] = validateForm(formData);
    if (!valid) {
      setErrorMessage(error || 'Please fix the errors');
      setIsModalOpen(false);
      return;
    }

    const commandField = formData.command.trim() as string;
    const urlField = formData.url.trim() as string;
    const argsField = formData.argsText?.split(' ').filter(Boolean);
    const envField = parseKeyValueLines(formData.envText, '=');
    const headersField = parseKeyValueLines(formData.headersText, ':');

    const payload: McpServer = {
      id: editingId || crypto.randomUUID(),
      name: formData.name.trim(),
      type: formData.type || 'stdio',
      enabled: true,
      command: commandField,
      args: argsField,
      env: envField,
      url: urlField,
      headers: headersField,
      auth: {
        type: formData.authType as 'none' | 'bearer' | 'apikey' | 'basic' | 'oauth',
        token: formData.token,
        headerName: formData.headerName,
        apiKey: formData.apiKey,
        username: formData.username,
        password: formData.password,
        oauthUrl: formData.oauthUrl,
      },
    };

    if (editingId) {
      setServers(prev => prev.map(s => s.id === editingId ? { ...s, ...payload } : s));
    } else {
      setServers(prev => [...prev, payload]);
    }
    setIsModalOpen(false);
  };

  const handleToggle = (id: string) => {
    setServers(prev => prev.map(s => s.id === id ? { ...s, enabled: !s.enabled } : s));
  };

  const [showError, setShowError] = useState(false);

  const handleAddClick = () => {
    setEditingId(null);
    setFormData(EMPTY_FORM);
    setActiveTab('form');
    setIsModalOpen(true);
  };

  const handleEditClick = (server: McpServer) => {
    setEditingId(server.id);
    setFormData({
      name: server.name,
      type: server.type,
      command: server.command || '',
      argsText: server.args?.join(' ') || '',
      envText: formatKeyValueLines(server.env || {}),
      url: server.url || '',
      headersText: formatKeyValueLines(server.headers || {}),
      authType: server.auth?.type || 'none',
      token: server.auth?.token,
      headerName: server.auth?.headerName || '',
      apiKey: server.auth?.apiKey,
      username: server.auth?.username,
      password: server.auth?.password,
      oauthUrl: server.auth?.oauthUrl || '',
      jsonText: ''
    });
    setActiveTab('form');
    setIsModalOpen(true);
  };

  const handleFormChange = (field: keyof McpServerFormValues, value: string) => {
    setFormData(prev => ({ ...prev, [field]: value }));
  };

  const handleTokenChange = (value: string) => {
    setFormData(prev => ({ ...prev, token: value }));
  };

  const handleApiKeyChange = (value: string) => {
    setFormData(prev => ({ ...prev, apiKey: value }));
  };

  const handleUsernameChange = (value: string) => {
    setFormData(prev => ({ ...prev, username: value }));
  };

  const handlePasswordChange = (value: string) => {
    setFormData(prev => ({ ...prev, password: value }));
  };

  const handleOAuthUrlChange = (value: string) => {
    setFormData(prev => ({ ...prev, oauthUrl: value }));
  };

  const activeCount = servers.filter(s => s.enabled).length;
  const filteredServers = servers.filter(s => s.name.toLowerCase().includes(filterText.toLowerCase()));

  return (
    <div className="min-h-screen p-6" style={{ background: 'var(--color-bg-primary)', color: 'var(--color-text-primary)' }}>
      <div className="max-w-4xl mx-auto" style={{ fontFamily: 'system-ui, sans-serif' }}>
        <div className="flex items-center justify-between mb-6">
          <div className="flex items-center gap-3">
            <button onClick={() => navigate('/ultron')} style={{ background: 'var(--color-bg-tertiary)', color: 'var(--color-text-secondary)', border: 'none', cursor: 'pointer', padding: '0.5rem 0.75rem', borderRadius: '8px', display: 'flex', alignItems: 'center', gap: '0.35rem' }} aria-label="Back" title="Back">
              <ArrowLeft size={16} />
            </button>
            <div>
              <h1 style={{ fontSize: '1.75rem', fontWeight: 'bold', marginBottom: '0.25rem' }}>MCP Servers</h1>
              <p style={{ color: 'var(--color-text-secondary)', margin: 0 }}>{servers.length} servers · {activeCount} active</p>
            </div>
          </div>
          <button onClick={handleAddClick} style={{ display: 'flex', alignItems: 'center', gap: '0.5rem', padding: '0.75rem 1.25rem', borderRadius: '8px', border: 'none', cursor: 'pointer', background: 'var(--color-text-primary)', color: 'var(--color-bg-primary)', fontWeight: 'bold' }}>
            <Plus size={18} />
            Add MCP Server
          </button>
        </div>

        {errorMessage && (
          <div style={{ background: '#fee2e2', border: '1px solid #ef4444', borderRadius: '8px', padding: '1rem', marginBottom: '1rem' }}>
            <p style={{ margin: 0, color: '#b91c1c' }}>{errorMessage}</p>
          </div>
        )}

        {servers.length === 0 && (
          <div className="text-center py-12" style={{ background: 'var(--color-bg-secondary)', borderRadius: '12px', border: '1px solid var(--color-border, rgba(128,128,128,0.25))' }}>
            <div className="flex justify-center mb-4">
              <Puzzle size={40} style={{ color: 'var(--color-text-secondary)', opacity: 0.6 }} />
            </div>
            <h2 style={{ fontSize: '1.5rem', margin: '0 0 0.5rem 0' }}>No MCP Servers Configured</h2>
            <p style={{ color: 'var(--color-text-secondary)', maxWidth: '400px', margin: '0 auto 1.5rem' }}>Add your first custom Model Context Protocol server to extend Ultron with new capabilities.</p>
            <button onClick={handleAddClick} style={{ background: 'var(--color-text-primary)', color: 'var(--color-bg-primary)', border: 'none', padding: '0.75rem 1.5rem', borderRadius: '8px', cursor: 'pointer', fontWeight: 'bold' }}>+ Add MCP Server</button>
          </div>
        )}

        <div className="space-y-4" style={{ fontFamily: 'system-ui, sans-serif' }}>
          {filteredServers.length > 3 && (
            <input
              type="text"
              placeholder="Search servers by name..."
              value={filterText}
              onChange={(e) => setFilterText(e.target.value)}
              style={{ width: '100%', padding: '0.75rem', borderRadius: '8px', border: '1px solid var(--color-border, rgba(128,128,128,0.25))', background: 'var(--color-bg-secondary)', color: 'var(--color-text-primary)' }}
            />
          )}

          <div className="grid gap-4" style={{ gridTemplateColumns: 'repeat(auto-fill, minmax(320px, 1fr))' }}>
            {filteredServers.map((server) => (
              <div key={server.id} className="card border rounded-xl p-4" style={{ background: 'var(--color-bg-secondary)', borderColor: 'var(--color-border, rgba(128,128,128,0.25))' }}>
                <div className="flex items-start justify-between">
                  <div className="flex gap-3 flex-1 min-w-0">
                    <div style={{ width: '44px', height: '44px', borderRadius: '10px', background: 'var(--color-bg-tertiary)', display: 'flex', alignItems: 'center', justifyContent: 'center' }}>
                      {server.type === 'stdio' ? <Terminal size={22} /> : <Globe size={22} />}
                    </div>
                    <div className="min-w-0 flex-1">
                      <h3 style={{ fontSize: '1.1rem', fontWeight: 'bold', margin: 0 }}>{server.name}</h3>
                      <p style={{ fontFamily: 'monospace', fontSize: '0.85rem', color: 'var(--color-text-secondary)', margin: '0.25rem 0 0.5rem 0', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>{server.command || server.url}</p>
                      <div className="flex items-center gap-2">
                        <span style={{ fontSize: '0.75rem', padding: '0.2rem 0.5rem', borderRadius: '4px', background: 'var(--color-bg-tertiary)', color: 'var(--color-text-secondary)' }}>{server.type}</span>
                        <span style={{ display: 'inline-block', width: '6px', height: '6px', borderRadius: '50%', background: server.enabled ? '#22c55e' : 'var(--color-text-secondary)', marginRight: '0.25rem' }} />
                        <span style={{ fontSize: '0.75rem', color: server.enabled ? '#22c55e' : 'var(--color-text-secondary)' }}>{server.enabled ? 'Active' : 'Inactive'}</span>
                      </div>
                    </div>
                  </div>
                  <div className="flex items-center gap-1" style={{ marginLeft: '0.75rem' }}>
                    <button onClick={() => handleToggle(server.id)} title={server.enabled ? 'Disable server' : 'Enable server'} style={{ background: 'var(--color-bg-tertiary)', border: 'none', cursor: 'pointer', padding: '0.4rem', borderRadius: '6px', display: 'flex', alignItems: 'center', color: server.enabled ? '#22c55e' : 'var(--color-text-secondary)' }}><Power size={18} /></button>
                    <button onClick={() => handleEditClick(server)} title="Edit" style={{ background: 'var(--color-bg-tertiary)', border: 'none', cursor: 'pointer', padding: '0.4rem', borderRadius: '6px', display: 'flex', alignItems: 'center', color: 'var(--color-text-secondary)' }}><Pencil size={18} /></button>
                    <button onClick={() => handleDelete(server.id)} title="Delete" style={{ background: 'var(--color-bg-tertiary)', border: 'none', cursor: 'pointer', padding: '0.4rem', borderRadius: '6px', display: 'flex', alignItems: 'center', color: '#ef4444' }}><Trash2 size={18} /></button>
                  </div>
                </div>
              </div>
            ))}
          </div>
        </div>

        {isModalOpen && (
          <div className="modal-backdrop fixed inset-0 z-50 flex items-center justify-center p-4" style={{ background: 'rgba(0,0,0,0.5)' }} onClick={() => setIsModalOpen(false)}>
            <div className="modal-panel w-full max-w-2xl rounded-xl overflow-hidden shadow-xl" style={{ background: 'var(--color-bg-secondary)', borderColor: 'var(--color-border, rgba(128,128,128,0.25))', border: '1px solid var(--color-border, rgba(128,128,128,0.25))' }} onClick={(e) => e.stopPropagation()}>
              <div className="flex items-center justify-between p-4 border-b" style={{ borderColor: 'var(--color-border, rgba(128,128,128,0.25))' }}>
                <h2 style={{ fontSize: '1.25rem', margin: 0 }}>Add/Edit MCP Server</h2>
                <button onClick={() => setIsModalOpen(false)} title="Close" style={{ background: 'transparent', border: 'none', cursor: 'pointer', padding: '0.4rem', display: 'flex', alignItems: 'center' }}><X size={20} /></button>
              </div>

              <div className="border-b p-2 flex gap-1" style={{ borderColor: 'var(--color-border, rgba(128,128,128,0.25))', background: 'var(--color-bg-tertiary)' }}>
                <button onClick={() => setActiveTab('form')} className={`tab px-4 py-1 rounded text-sm font-medium ${activeTab === 'form' ? 'tab-active' : 'tab-inactive'}`} style={{ background: activeTab === 'form' ? 'var(--color-bg-primary)' : 'transparent', color: activeTab === 'form' ? 'var(--color-text-primary)' : 'var(--color-text-secondary)', border: 'none', cursor: 'pointer' }}>Form</button>
                <button onClick={() => setActiveTab('json')} className={`tab px-4 py-1 rounded text-sm font-medium ${activeTab === 'json' ? 'tab-active' : 'tab-inactive'}`} style={{ background: activeTab === 'json' ? 'var(--color-bg-primary)' : 'transparent', color: activeTab === 'json' ? 'var(--color-text-primary)' : 'var(--color-text-secondary)', border: 'none', cursor: 'pointer' }}>Paste JSON</button>
              </div>

              <div className="p-6 space-y-4" style={{ maxHeight: '80vh', overflowY: 'auto' }}>
                {activeTab === 'form' && (
                  <>
                    <div>
                      <label htmlFor="name" className="block text-sm font-medium mb-1" style={{ color: 'var(--color-text-primary)' }}>Server Name *</label>
                      <input id="name" type="text" placeholder="e.g., My Local LLM" value={formData.name} onChange={(e) => handleFormChange('name', e.target.value)} style={{ width: '100%', padding: '0.6rem', borderRadius: '6px', border: '1px solid var(--color-border, rgba(128,128,128,0.25))', background: 'var(--color-bg-secondary)', color: 'var(--color-text-primary)' }} />
                    </div>

                    <div className="grid grid-cols-2 gap-4">
                      <div>
                        <label htmlFor="type" className="block text-sm font-medium mb-1" style={{ color: 'var(--color-text-primary)' }}>Type *</label>
                        <select id="type" value={formData.type} onChange={(e) => handleFormChange('type', e.target.value)} style={{ width: '100%', padding: '0.6rem', borderRadius: '6px', border: '1px solid var(--color-border, rgba(128,128,128,0.25))', background: 'var(--color-bg-secondary)', color: 'var(--color-text-primary)' }}>
                          <option value="stdio">stdio</option>
                          <option value="http">HTTP/SSE</option>
                        </select>
                      </div>
                    </div>

                    {formData.type === 'stdio' && (
                      <>
                        <div>
                          <label htmlFor="command" className="block text-sm font-medium mb-1" style={{ color: 'var(--color-text-primary)' }}>Command *</label>
                          <input id="command" type="text" placeholder="e.g., npx" value={formData.command} onChange={(e) => handleFormChange('command', e.target.value)} style={{ width: '100%', padding: '0.6rem', borderRadius: '6px', border: '1px solid var(--color-border, rgba(128,128,128,0.25))', background: 'var(--color-bg-secondary)', color: 'var(--color-text-primary)' }} />
                        </div>
                        <div>
                          <label htmlFor="args" className="block text-sm font-medium mb-1" style={{ color: 'var(--color-text-primary)' }}>Args (space-separated, optional)</label>
                          <input id="args" type="text" placeholder="e.g., --port 3000" value={formData.argsText} onChange={(e) => handleFormChange('argsText', e.target.value)} style={{ width: '100%', padding: '0.6rem', borderRadius: '6px', border: '1px solid var(--color-border, rgba(128,128,128,0.25))', background: 'var(--color-bg-secondary)', color: 'var(--color-text-primary)' }} />
                        </div>
                      </>
                    )}

                    {formData.type === 'stdio' && (
                      <>
                        <div>
                          <label htmlFor="env" className="block text-sm font-medium mb-1" style={{ color: 'var(--color-text-primary)' }}>Environment Variables (KEY=VALUE per line, optional)</label>
                          <textarea id="env" rows={3} placeholder="LLM_API_KEY=your_key_here&#10;DEBUG=true" value={formData.envText} onChange={(e) => handleFormChange('envText', e.target.value)} style={{ width: '100%', padding: '0.6rem', borderRadius: '6px', border: '1px solid var(--color-border, rgba(128,128,128,0.25))', background: 'var(--color-bg-secondary)', color: 'var(--color-text-primary)', fontFamily: 'monospace' }} />
                        </div>
                      </>
                    )}

                    {formData.type !== 'stdio' && (
                      <>
                        <div>
                          <label htmlFor="url" className="block text-sm font-medium mb-1" style={{ color: 'var(--color-text-primary)' }}>URL *</label>
                          <input id="url" type="url" placeholder="e.g., http://localhost:8001/mcp" value={formData.url} onChange={(e) => handleFormChange('url', e.target.value)} style={{ width: '100%', padding: '0.6rem', borderRadius: '6px', border: '1px solid var(--color-border, rgba(128,128,128,0.25))', background: 'var(--color-bg-secondary)', color: 'var(--color-text-primary)' }} />
                        </div>

                        <div>
                          <label htmlFor="authType" className="block text-sm font-medium mb-1" style={{ color: 'var(--color-text-primary)' }}>Authentication *</label>
                          <select id="authType" value={formData.authType} onChange={(e) => handleFormChange('authType', e.target.value)} style={{ width: '100%', padding: '0.6rem', borderRadius: '6px', border: '1px solid var(--color-border, rgba(128,128,128,0.25))', background: 'var(--color-bg-secondary)', color: 'var(--color-text-primary)' }}>
                            <option value="none">None</option>
                            <option value="bearer">Bearer Token</option>
                            <option value="apikey">API Key</option>
                            <option value="basic">Basic Auth</option>
                            <option value="oauth">OAuth (Browser Login)</option>
                          </select>
                        </div>

                        {formData.authType === 'bearer' && (
                          <div>
                            <label htmlFor="token" className="block text-sm font-medium mb-1" style={{ color: 'var(--color-text-primary)' }}>Bearer Token</label>
                            <input id="token" type="password" placeholder="Paste your bearer token" value={formData.token || ''} onChange={(e) => handleFormChange('token', e.target.value)} style={{ width: '100%', padding: '0.6rem', borderRadius: '6px', border: '1px solid var(--color-border, rgba(128,128,128,0.25))', background: 'var(--color-bg-secondary)', color: 'var(--color-text-primary)' }} />
                          </div>
                        )}

                        {formData.authType === 'apikey' && (
                          <div>
                            <label htmlFor="headerName" className="block text-sm font-medium mb-1" style={{ color: 'var(--color-text-primary)' }}>Header Name (optional)</label>
                            <input id="headerName" type="text" placeholder="e.g., X-API-Key" value={formData.headerName || ''} onChange={(e) => handleFormChange('headerName', e.target.value)} style={{ width: '100%', padding: '0.6rem', borderRadius: '6px', border: '1px solid var(--color-border, rgba(128,128,128,0.25))', background: 'var(--color-bg-secondary)', color: 'var(--color-text-primary)' }} />
                          </div>
                        )}

                        {formData.authType === 'apikey' && (
                          <div>
                            <label htmlFor="apiKey" className="block text-sm font-medium mb-1" style={{ color: 'var(--color-text-primary)' }}>API Key</label>
                            <input id="apiKey" type="password" placeholder="Paste your API key" value={formData.apiKey || ''} onChange={(e) => handleFormChange('apiKey', e.target.value)} style={{ width: '100%', padding: '0.6rem', borderRadius: '6px', border: '1px solid var(--color-border, rgba(128,128,128,0.25))', background: 'var(--color-bg-secondary)', color: 'var(--color-text-primary)' }} />
                          </div>
                        )}

                        {formData.authType === 'basic' && (
                          <>
                            <div>
                              <label htmlFor="username" className="block text-sm font-medium mb-1" style={{ color: 'var(--color-text-primary)' }}>Username</label>
                              <input id="username" type="text" placeholder="Enter username" value={formData.username || ''} onChange={(e) => handleFormChange('username', e.target.value)} style={{ width: '100%', padding: '0.6rem', borderRadius: '6px', border: '1px solid var(--color-border, rgba(128,128,128,0.25))', background: 'var(--color-bg-secondary)', color: 'var(--color-text-primary)' }} />
                            </div>
                            <div>
                              <label htmlFor="password" className="block text-sm font-medium mb-1" style={{ color: 'var(--color-text-primary)' }}>Password</label>
                              <input id="password" type="password" placeholder="Enter password" value={formData.password || ''} onChange={(e) => handleFormChange('password', e.target.value)} style={{ width: '100%', padding: '0.6rem', borderRadius: '6px', border: '1px solid var(--color-border, rgba(128,128,128,0.25))', background: 'var(--color-bg-secondary)', color: 'var(--color-text-primary)' }} />
                            </div>
                          </>
                        )}

                        {formData.authType === 'oauth' && (
                          <div>
                            <button type="button" onClick={handleOAuthLogin} style={{ width: '100%', padding: '0.6rem', borderRadius: '6px', border: 'none', cursor: 'pointer', background: 'var(--color-bg-tertiary)', color: 'var(--color-text-secondary)', display: 'flex', alignItems: 'center', justifyContent: 'center', gap: '0.5rem' }}>
                              <Globe size={16} />
                              Sign in with browser
                            </button>
                            <p style={{ color: 'var(--color-text-secondary)', fontSize: '0.85rem', margin: '0.5rem 0 0 0' }}>{oauthStatus || 'Enter the MCP server URL (e.g. https://panel.example.com/mcp), then sign in.'}</p>
                            {loginUrl && <a href={loginUrl} target="_blank" rel="noreferrer" style={{ fontSize: '0.85rem', textDecoration: 'underline' }}>Window did not open? Click here</a>}
                          </div>
                        )}

                        <div>
                          <label htmlFor="headers" className="block text-sm font-medium mb-1" style={{ color: 'var(--color-text-primary)' }}>Headers (Key: Value per line, optional)</label>
                          <textarea id="headers" rows={3} placeholder="Authorization: Bearer your_token&#10;Content-Type: application/json" value={formData.headersText} onChange={(e) => handleFormChange('headersText', e.target.value)} style={{ width: '100%', padding: '0.6rem', borderRadius: '6px', border: '1px solid var(--color-border, rgba(128,128,128,0.25))', background: 'var(--color-bg-secondary)', color: 'var(--color-text-primary)', fontFamily: 'monospace' }} />
                        </div>
                      </>
                    )}

                    <div className="flex justify-end gap-2 pt-4 border-t" style={{ borderColor: 'var(--color-border, rgba(128,128,128,0.25))' }}>
                      <button onClick={() => setIsModalOpen(false)} style={{ background: 'transparent', border: 'none', cursor: 'pointer', padding: '0.6rem 1.2rem', color: 'var(--color-text-secondary)' }}>Cancel</button>
                      <button onClick={handleSubmit} style={{ background: 'var(--color-text-primary)', color: 'var(--color-bg-primary)', border: 'none', padding: '0.6rem 1.2rem', borderRadius: '6px', cursor: 'pointer', fontWeight: 'bold' }}>Save Server</button>
                    </div>
                  </>
                )}

                {activeTab === 'json' && (
                  <div style={{ display: 'flex', flexDirection: 'column', gap: '0.75rem' }}>
                    <p style={{ color: 'var(--color-text-secondary)', fontSize: '0.9rem' }}>Paste a JSON object with a top-level servers array. New servers will be added to your list.</p>
                    <label htmlFor="jsonText" className="block text-sm font-medium mb-1" style={{ color: 'var(--color-text-primary)' }}>JSON Input</label>
                    <textarea id="jsonText" rows={8} placeholder='{"servers": [{"name": "Test Server", "type": "stdio", "command": "npx", "url": ""}]}' value={jsonText} onChange={(e) => setJsonText(e.target.value)} style={{ flex: 1, padding: '0.6rem', borderRadius: '6px', border: '1px solid var(--color-border, rgba(128,128,128,0.25))', background: 'var(--color-bg-secondary)', color: 'var(--color-text-primary)', fontFamily: 'monospace' }} />
                    <div className="flex justify-end gap-2 pt-4 border-t" style={{ borderColor: 'var(--color-border, rgba(128,128,128,0.25))' }}>
                      <button onClick={() => setIsModalOpen(false)} style={{ background: 'transparent', border: 'none', cursor: 'pointer', padding: '0.6rem 1.2rem', color: 'var(--color-text-secondary)' }}>Cancel</button>
                      <button onClick={handleSubmit} style={{ background: 'var(--color-text-primary)', color: 'var(--color-bg-primary)', border: 'none', padding: '0.6rem 1.2rem', borderRadius: '6px', cursor: 'pointer', fontWeight: 'bold' }}>Import JSON</button>
                    </div>
                  </div>
                )}
              </div>
            </div>
          </div>
        )}
      </div>
    </div>
  );
}

export default PluginsPage;
