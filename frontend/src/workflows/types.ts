export type WorkflowStatus = 'draft' | 'published' | 'archived'

export type WorkflowSummary = {
  id: string
  workspace_id: string
  name: string
  description: string
  status: WorkflowStatus
  latest_version_number: number | null
  draft_revision: number | null
  workflow_revision: number
  creator_name: string | null
  created_at: string
  updated_at: string
}

export type WorkflowPage = {
  items: WorkflowSummary[]
  total: number
  limit: number
  offset: number
}

export type WorkflowGraphNode = {
  id: string
  type: string
  label: string | null
  config: Record<string, unknown>
  position: { x: number; y: number }
}

export type WorkflowGraphEdge = {
  id: string
  source: string
  target: string
  sourceHandle?: string | null
  targetHandle?: string | null
  label?: string | null
}

export type WorkflowVariable = {
  key: string
  value_type: 'string' | 'number' | 'boolean' | 'object' | 'array'
  value: unknown
}

export type WorkflowDefinition = {
  nodes: WorkflowGraphNode[]
  edges: WorkflowGraphEdge[]
  variables: WorkflowVariable[]
}

export type WorkflowVersion = {
  id: string
  workflow_id: string
  version_number: number
  status: 'draft' | 'published'
  revision: number
  created_by_id: string | null
  created_by_name: string | null
  published_by_id: string | null
  published_by_name: string | null
  published_at: string | null
  created_at: string
  updated_at: string
  nodes: WorkflowGraphNode[]
  edges: WorkflowGraphEdge[]
  variables: WorkflowVariable[]
}

export type WorkflowDetail = WorkflowSummary & {
  draft: WorkflowVersion | null
  latest_published_version: number | null
}

export type WorkflowValidationIssue = {
  code: string
  message: string
  node_id: string | null
  edge_id: string | null
}

export type WorkflowValidation = {
  valid: boolean
  topological_order: string[]
  errors: WorkflowValidationIssue[]
}

export type NodeConfigProperty = {
  type?: string
  title?: string
  description?: string
  enum?: string[]
  minimum?: number
  maximum?: number
  minLength?: number
  maxLength?: number
  default?: unknown
  items?: { type?: string }
  properties?: Record<string, NodeConfigProperty>
}

export type NodeCatalogItem = {
  type: string
  title: string
  category: 'trigger' | 'action' | 'control'
  config_schema: {
    properties?: Record<string, NodeConfigProperty>
    required?: string[]
  }
}
