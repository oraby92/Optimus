export type McpServerType = 'stdio' | 'http' | 'sse';

export interface McpAuth {
  type: 'none' | 'bearer' | 'apikey' | 'basic' | 'oauth';
  token?: string;
  headerName?: string;
  apiKey?: string;
  username?: string;
  password?: string;
  oauthUrl?: string;
}

export interface McpServer {
  id: string;
  name: string;
  type: McpServerType;
  enabled: boolean;
  command?: string;
  args?: string[];
  env?: Record<string, string>;
  url?: string;
  headers?: Record<string, string>;
  auth?: McpAuth;
}

export interface McpServerFormValues {
  id?: string;
  name: string;
  type: McpServerType;
  command: string;
  argsText: string;
  envText: string;
  url: string;
  headersText: string;
  authType: 'none' | 'bearer' | 'apikey' | 'basic' | 'oauth';
  token?: string;
  headerName: string;
  apiKey?: string;
  username?: string;
  password?: string;
  oauthUrl?: string;
  jsonText: string;
}

export interface McpServerLike {
  id: string;
  name: string;
  type: 'stdio' | 'http' | 'sse';
  url?: string;
  headers?: Record<string, string>;
  auth?: McpAuth;
}
