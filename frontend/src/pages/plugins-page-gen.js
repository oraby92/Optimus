import React, { useState, useEffect } from 'react';
import { ArrowLeft, Plus, Puzzle, Trash2, Pencil, Power, Terminal, Globe, Code2, X, Search } from 'lucide-react';
import type { McpServer, McpServerFormValues, McpServerType } from '../types/mcp';

const STORAGE_KEY = 'openultron-mcp-servers';

const EMPTY_FORM: McpServerFormValues = { name: '', type: 'stdio', command: '', argsText: '', envText: '', url: '', headersText: '', jsonText: '' };

function loadServers() {
  try {
    const raw = localStorage.getItem(STORAGE_KEY);
    if (!raw) return [];
    const parsed = JSON.parse(raw);
    return Array.isArray(parsed) ? parsed : [];
  } catch {
    return [];
  }
}

function saveServers(servers) {
  localStorage.setItem(STORAGE_KEY, JSON.stringify(servers));
}

function parseKeyValueLines(text, separator = '=') {
  const result = {};
  text.split('\n').map((line) => line.trim()).filter(Boolean).forEach((line) => {
    const idx = line.indexOf(separator);
    if (idx > 0) {
      const key = line.slice(0, idx).trim();
      const val = line.slice(idx + 1).trim();
      if (key) result[key] = val;
    }
  });
  return result;
}

function formatKeyValueLines(obj, separator = '=') {
  if (!obj) return '';
  return Object.entries(obj).map(([k, v]) => (separator === '=' ? `${k}=${v}` : `${k}: ${v}`)).join('\n');
}

function validateForm(values) {
  if (!values.name.trim()) return [false, 'Name is required'];
  if (values.type === 'stdio' && !values.command.trim()) return [false, 'Command is required for stdio'];
  if (values.type !== 'stdio' && !values.url.trim()) return [false, 'URL is required for HTTP/SSE'];
  return [true, null];
}

function handleImportJson(jsonText) {
  try {
    const parsed = JSON.parse(jsonText);
    if (!parsed.servers || !Array.isArray(parsed.servers)) throw new Error('Invalid format');
    setServers(prev => [...prev, ...parsed.servers]);
    saveServers([...prev, ...parsed.servers]);
  } catch (e) {
    alert('Invalid JSON. Expected: { servers: [...] }');
  }
}

export function PluginsPage() {
  const navigate = useNavigate();
  const [servers, setServers] = useState(loadServers);
  const [isModalOpen, setIsModalOpen] = useState(false);
  const [editingId, setEditingId] = useState(null);
  const [formData, setFormData] = useState(EMPTY_FORM);
  const [activeTab, setActiveTab] = useState('form');
  const [filterText, setFilterText] = useState('');
  const [jsonText, setJsonText] = useState('');

  useEffect(() => { setServers(loadServers()); }, []);

  const filteredServers = servers.filter(s => s.name.toLowerCase().includes(filterText.toLowerCase()));
  const activeCount = servers.filter(s => s.enabled).length;

  const handleAddClick = () => {
    setEditingId(null);
    setFormData(EMPTY_FORM);
    setActiveTab('form');
    setIsModalOpen(true);
  };

  const handleEditClick = (server) => {
    setEditingId(server.id);
    setFormData({ name: server.name, type: server.type, command: server.command, argsText: server.args?.join(' ') || '', envText: formatKeyValueLines(server.env), url: server.url, headersText: formatKeyValueLines(server.headers), jsonText: '' });
    setActiveTab('form');
    setIsModalOpen(true);
  };

  const handleFormChange = (field, value) => {
    setFormData(prev => ({ ...prev, [field]: value }));
  };

  const handleSubmit = () => {
    if (activeTab === 'json') {
      handleImportJson(jsonText);
      setIsModalOpen(false);
      setJsonText('');
      return;
    }

    const [valid, error] = validateForm(formData);
    if (!valid) {
      alert(error || 'Please fix the errors');
      return;
    }

    const payload = {
      id: editingId ? editingId : crypto.randomUUID(),
      name: formData.name.trim(),
      type: formData.type || 'stdio',
      enabled: true,
      command: formData.command.trim(),
      args: formData.argsText ? formData.argsText.split(' ').filter(Boolean) : undefined,
      env: parseKeyValueLines(formData.envText),
      url: formData.url.trim(),
      headers: parseKeyValueLines(formData.headersText),
    };

    if (editingId) {
      setServers(prev => prev.map(s => s.id === editingId ? { ...s, ...payload } : s));
    } else {
      setServers(prev => [...prev, payload]);
    }

    setIsModalOpen(false);
    saveServers([...servers, payload]);
  };

  const handleToggle = (id) => {
    setServers(prev => prev.map(s => s.id === id ? { ...s, enabled: !s.enabled } : s));
  };

  const handleDelete = (id) => {
    if (!confirm('Delete this MCP server?')) return;
    setServers(prev => prev.filter(s => s.id !== id));
    saveServers(prev => prev.filter(s => s.id !== id));
  };

  return (
    <div className="min-h-screen p-6" style={{ background: 'var(--color-bg-primary)', color: 'var(--color-text-primary)' }}>
      <div className="max-w-4xl mx-auto">
        <div className="flex items-center justify-between mb-6">
          <div>
            <h1 style={{ fontSize: '1.5rem', fontWeight: '600', margin: 0 }}>MCP Servers</h1>
            <p style={{ color: 'var(--color-text-secondary)', margin: '4px 0 0' }}>{servers.length} servers · {activeCount} active</p>
          </div>
          <button onClick={handleAddClick} className="inline-flex items-center gap-2 px-4 py-2 rounded-lg" style={{ background: 'var(--color-text-primary)', color: 'var(--color-bg-primary)' }} aria-label="Add MCP Server">
            <Plus size={18} /> Add MCP Server
          </button>
        </div>

        {filteredServers.length === 0 ? (
          <div className="text-center py-12 rounded-xl border" style={{ background: 'var(--color-bg-secondary)', borderColor: 'var(--color-border, rgba(128,128,128,0.25))' }}>
            <Puzzle size={48} className="mx-auto mb-4" style={{ color: 'var(--color-text-secondary)' }} />
            <h3 style={{ fontSize: '1.1rem', fontWeight: '500', marginBottom: '8px' }}>No MCP servers configured</h3>
            <p style={{ margin: '0 0 16px', color: 'var(--color-text-secondary)' }}>Click "+ Add MCP Server" to add your first custom server</p>
            <button onClick={handleAddClick} className="mt-4 px-4 py-2 rounded-lg inline-flex items-center gap-2" style={{ background: 'var(--color-text-primary)', color: 'var(--color-bg-primary)' }}>+ Add MCP Server</button>
          </div>
        ) : (
          <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
            {filteredServers.map(server => (
              <div key={server.id} className="p-4 rounded-xl border hover:border-opacity-50 transition-colors" style={{ background: 'var(--color-bg-secondary)', borderColor: 'var(--color-border, rgba(128,128,128,0.25))' }}>
                <div className="flex items-start justify-between mb-3">
                  <div className="flex items-center gap-2">
                    {server.type === 'stdio' ? <Terminal size={18} /> : <Globe size={18} />}
                    <span style={{ fontWeight: '500' }}>{server.name}</span>
                  </div>
                  <div className="flex items-center gap-2">
                    <span className="px-2 py-1 rounded text-xs inline-flex items-center gap-1" title={server.type}>
                      <Code2 size={14} />
                      {server.type}
                    </span>
                    <span className="px-2 py-1 rounded text-xs inline-flex items-center">{server.enabled ? (
                        <span style={{ background: 'rgba(34,197,94,0.15)', color: '#22c55e', borderRadius: '9999px', padding: '2px 8px' }}>Active</span>
                      ) : (
                        <span style={{ background: 'rgba(156,163,175,0.15)', color: 'var(--color-text-secondary)', borderRadius: '9999px', padding: '2px 8px' }}>Inactive</span>
                      )}</span>
                  </div>
                </div>
                <div className="text-sm font-mono mb-3 break-all" style={{ color: 'var(--color-text-secondary)' }}>{server.type === 'stdio' ? server.command : server.url}</div>
                <div className="flex items-center justify-between pt-3 border-t" style={{ borderColor: 'var(--color-border, rgba(128,128,128,0.25))' }}>
                  <div className="flex gap-2" title={server.enabled ? 'Click to disable' : 'Click to enable'}>
                    <button onClick={() => handleToggle(server.id)} className="inline-flex items-center justify-center w-9 h-9 rounded-lg" style={{ background: 'var(--color-bg-tertiary)', color: 'var(--color-text-secondary)' }} aria-label={server.enabled ? `Disable ${server.name}` : `Enable ${server.name}`}>
                      <Power size={16} />
                    </button>
                  </div>
                  <div className="flex gap-2">
                    <button onClick={() => handleEditClick(server)} className="inline-flex items-center justify-center w-9 h-9 rounded-lg" style={{ background: 'var(--color-bg-tertiary)', color: 'var(--color-text-secondary)' }} aria-label={`Edit ${server.name}`}>
                      <Pencil size={16} />
                    </button>
                    <button onClick={() => handleDelete(server.id)} className="inline-flex items-center justify-center w-9 h-9 rounded-lg hover:bg-red-50" style={{ ...{ background: 'var(--color-bg-tertiary)', color: 'var(--color-text-secondary)' }, color: '#ef4444' }} aria-label={`Delete ${server.name}`}>
                      <Trash2 size={16} />
                    </button>
                  </div>
                </div>
              </div>
            ))}
          </div>
        )}

        {filteredServers.length > 3 && (
          <div className="mt-4">
            <input type="text" placeholder="Filter servers by name..." value={filterText} onChange={(e) => setFilterText(e.target.value)} style={{ padding: '8px 12px', borderRadius: '8px', border: `1px solid var(--color-border, rgba(128,128,128,0.25))`, width: '100%', maxWidth: '32rem', boxSizing: 'border-box' }} aria-label="Filter servers" />
          </div>
        )}

        {isModalOpen && (
          <div className="fixed inset-0 z-50 flex items-center justify-center p-4" onClick={() => setIsModalOpen(false)}>
            <div className="fixed inset-0 z-10" style={{ background: 'rgba(0,0,0,0.5)' }} />
            <div className="relative bg-background border rounded-xl shadow-lg max-w-2xl w-full max-h-[90vh] overflow-auto" onClick={(e) => e.stopPropagation()} style={{ background: 'var(--color-bg-secondary)', borderColor: 'var(--color-border, rgba(128,128,128,0.25))' }}>
              <div className="flex items-center justify-between p-4 border-b" style={{ borderColor: 'var(--color-border, rgba(128,128,128,0.25))' }}>
                <h2 style={{ fontSize: '1.1rem', fontWeight: '600', margin: 0 }}>{editingId ? 'Edit MCP Server' : 'Add MCP Server'}</h2>
                <button onClick={() => setIsModalOpen(false)} aria-label="Close modal">
                  <X size={20} style={{ cursor: 'pointer' }} />
                </button>
              </div>

              <div className="p-4 border-b flex gap-6" style={{ borderColor: 'var(--color-border, rgba(128,128,128,0.25))' }}>
                <button onClick={() => setActiveTab('form')} className={`px-3 py-1 text-sm ${activeTab === 'form' ? 'font-semibold border-b-2 border-current' : ''}`} style={{ color: activeTab === 'form' ? 'var(--color-text-primary)' : 'var(--color-text-secondary)' }}>Form</button>
                <button onClick={() => setActiveTab('json')} className={`px-3 py-1 text-sm ${activeTab === 'json' ? 'font-semibold border-b-2 border-current' : ''}`} style={{ color: activeTab === 'json' ? 'var(--color-text-primary)' : 'var(--color-text-secondary)' }}>Paste JSON</button>
              </div>

              {activeTab === 'form' && (
                <div className="p-4 space-y-4 max-h-[60vh] overflow-auto">
                  <div>
                    <label htmlFor="mcp-name" style={{ display: 'block', fontWeight: '500', marginBottom: '4px' }}>Name</label>
                    <input id="mcp-name" type="text" placeholder="e.g., Local LLM" value={formData.name} onChange={(e) => handleFormChange('name', e.target.value)} style={{ width: '100%', padding: '8px 12px', borderRadius: '6px', border: `1px solid var(--color-border, rgba(128,128,128,0.25))`, boxSizing: 'border-box' }} aria-required="true" />
                  </div>

                  <div>
                    <label htmlFor="mcp-type" style={{ display: 'block', fontWeight: '500', marginBottom: '4px' }}>Type</label>
                    <select id="mcp-type" value={formData.type} onChange={(e) => handleFormChange('type', e.target.value)} style={{ width: '100%', padding: '8px 12px', borderRadius: '6px', border: `1px solid var(--color-border, rgba(128,128,128,0.25))`, boxSizing: 'border-box' }} aria-required="true">
                      <option value="stdio">stdio (command line)</option>
                      <option value="http">HTTP</option>
                      <option value="sse">Server-Sent Events (SSE)</option>
                    </select>
                  </div>

                  {formData.type === 'stdio' && (
                    <>
                      <div>
                        <label htmlFor="mcp-command" style={{ display: 'block', fontWeight: '500', marginBottom: '4px' }}>Command</label>
                        <input id="mcp-command" type="text" placeholder="e.g., npx" value={formData.command} onChange={(e) => handleFormChange('command', e.target.value)} style={{ width: '100%', padding: '8px 12px', borderRadius: '6px', border: `1px solid var(--color-border, rgba(128,128,128,0.25))`, boxSizing: 'border-box', fontFamily: '"Consolas", "Monaco", monospace' }} aria-required="true" />
                      </div>

                      <div>
                        <label htmlFor="mcp-args" style={{ display: 'block', fontWeight: '500', marginBottom: '4px' }}>Arguments (space-separated)</label>
                        <textarea id="mcp-args" placeholder="-f config.yaml --debug" value={formData.argsText} onChange={(e) => handleFormChange('argsText', e.target.value)} style={{ width: '100%', padding: '8px 12px', borderRadius: '6px', border: `1px solid var(--color-border, rgba(128,128,128,0.25))`, boxSizing: 'border-box', fontFamily: '"Consolas", "Monaco", monospace', minHeight: '4rem' }} />
                      </div>

                      <div>
                        <label htmlFor="mcp-env" style={{ display: 'block', fontWeight: '500', marginBottom: '4px' }}>Environment Variables (KEY=VALUE per line)</label>
                        <textarea id="mcp-env" placeholder="LLM_HOST=localhost&#10;LLM_PORT=11434" value={formData.envText} onChange={(e) => handleFormChange('envText', e.target.value)} style={{ width: '100%', padding: '8px 12px', borderRadius: '6px', border: `1px solid var(--color-border, rgba(128,128,128,0.25))`, boxSizing: 'border-box', fontFamily: '"Consolas", "Monaco", monospace', minHeight: '4rem' }} />
                      </div>
                    </>
                  )}

                  {formData.type !== 'stdio' && (
                    <>
                      <div>
                        <label htmlFor="mcp-url" style={{ display: 'block', fontWeight: '500', marginBottom: '4px' }}>URL</label>
                        <input id="mcp-url" type="url" placeholder="e.g., http://localhost:3000/mcp" value={formData.url} onChange={(e) => handleFormChange('url', e.target.value)} style={{ width: '100%', padding: '8px 12px', borderRadius: '6px', border: `1px solid var(--color-border, rgba(128,128,128,0.25))`, boxSizing: 'border-box', fontFamily: '"Consolas", "Monaco", monospace' }} aria-required="true" />
                      </div>

                      <div>
                        <label htmlFor="mcp-headers" style={{ display: 'block', fontWeight: '500', marginBottom: '4px' }}>Headers (Key: Value per line)</label>
                        <textarea id="mcp-headers" placeholder="Authorization: Bearer your-token" value={formData.headersText} onChange={(e) => handleFormChange('headersText', e.target.value)} style={{ width: '100%', padding: '8px 12px', borderRadius: '6px', border: `1px solid var(--color-border, rgba(128,128,128,0.25))`, boxSizing: 'border-box', fontFamily: '"Consolas", "Monaco", monospace', minHeight: '4rem' }} />
                      </div>
                    </>
                  )}

                  <div className="flex justify-end gap-3 pt-4">
                    <button onClick={() => setIsModalOpen(false)} className="px-4 py-2 rounded-lg inline-flex items-center" style={{ background: 'var(--color-bg-tertiary)', color: 'var(--color-text-secondary)' }}>Cancel</button>
                    <button onClick={handleSubmit} className="px-4 py-2 rounded-lg inline-flex items-center" style={{ background: 'var(--color-text-primary)', color: 'var(--color-bg-primary)' }}>Save</button>
                  </div>
                </div>
              )}

              {activeTab === 'json' && (
                <div className="p-4 space-y-4 max-h-[60vh] overflow-auto">
                  <div>
                    <label style={{ fontWeight: '500', display: 'block', marginBottom: '4px' }}>Paste JSON Import</label>
                    <p style={{ margin: '0 0 8px', fontSize: '0.875rem', color: 'var(--color-text-secondary)' }}>Expected format: {`{ "servers": [ ... ] }`}</p>
                    <textarea placeholder='{"servers": [{"id": "...", "name": "..."}]}' style={{ width: '100%', padding: '8px 12px', borderRadius: '6px', border: `1px solid var(--color-border, rgba(128,128,128,0.25))`, boxSizing: 'border-box', fontFamily: '"Consolas", "Monaco", monospace', minHeight: '10rem' }} value={jsonText} onChange={(e) => setJsonText(e.target.value)} />
                  </div>

                  <div className="flex justify-end gap-3 pt-4">
                    <button onClick={() => setActiveTab('form')} className="px-4 py-2 rounded-lg inline-flex items-center" style={{ background: 'var(--color-bg-tertiary)', color: 'var(--color-text-secondary)' }}>Back to Form</button>
                    <button onClick={() => { handleImportJson(jsonText); setIsModalOpen(false); setJsonText(''); }} className="px-4 py-2 rounded-lg inline-flex items-center" style={{ background: 'var(--color-text-primary)', color: 'var(--color-bg-primary)' }}>Import & Close</button>
                  </div>
                </div>
              )}
            </div>
          </div>
        )}
      </div>
    </div>
  );
}

export default PluginsPage;
