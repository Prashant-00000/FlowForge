import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import type { DragEvent } from 'react'
import {
  addEdge,
  Background,
  Controls,
  Handle,
  MiniMap,
  Position,
  ReactFlow,
  ReactFlowProvider,
  useReactFlow,
} from '@xyflow/react'
import type { Connection, Edge, Node, NodeProps, OnEdgesChange, OnNodesChange } from '@xyflow/react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import { ApiError, apiRequest } from '../api/client'
import { RunWorkflowControl } from '../components/RunWorkflowControl'
import type {
  NodeCatalogItem,
  NodeConfigProperty,
  WorkflowDefinition,
  WorkflowDetail,
  WorkflowGraphEdge,
  WorkflowGraphNode,
  WorkflowValidation,
  WorkflowVersion,
} from '../workflows/types'
import '@xyflow/react/dist/style.css'

type NodeData = {
  label: string
  config: Record<string, unknown>
  invalid?: boolean
  readOnly?: boolean
  handles?: string[]
}
type FlowNode = Node<NodeData>
type FlowEdge = Edge
type Snapshot = { nodes: FlowNode[]; edges: FlowEdge[] }
type Workspace = { role: string }

const editableRoles = ['owner', 'administrator', 'editor']
const publishRoles = ['owner', 'administrator']

function nodeHandles(type: string, config: Record<string, unknown>): string[] {
  if (type === 'condition') return ['true', 'false']
  if (type === 'parallel' && typeof config.branch_count === 'number') {
    return Array.from({ length: Math.min(16, Math.max(2, config.branch_count)) }, (_, index) => `branch_${index + 1}`)
  }
  return []
}

function nodeDefaults(item: NodeCatalogItem): Record<string, unknown> {
  const properties = item.config_schema.properties ?? {}
  return Object.fromEntries(
    Object.entries(properties)
      .filter(([, property]) => property.default !== undefined)
      .map(([key, property]) => [key, property.default]),
  )
}

function toFlowNodes(items: WorkflowGraphNode[], readOnly: boolean): FlowNode[] {
  return items.map((item) => ({
    id: item.id,
    type: item.type,
    position: item.position,
    data: {
      label: item.label || item.type.replaceAll('_', ' '),
      config: item.config,
      readOnly,
      handles: nodeHandles(item.type, item.config),
    },
  }))
}

function toFlowEdges(items: WorkflowGraphEdge[]): FlowEdge[] {
  return items.map((item) => ({
    id: item.id,
    source: item.source,
    target: item.target,
    sourceHandle: item.sourceHandle ?? undefined,
    targetHandle: item.targetHandle ?? undefined,
    label: item.label ?? undefined,
    animated: true,
  }))
}

function toDefinition(nodes: FlowNode[], edges: FlowEdge[]): WorkflowDefinition {
  return {
    nodes: nodes.map((node) => ({
      id: node.id,
      type: node.type ?? 'manual_trigger',
      label: node.data.label,
      config: node.data.config,
      position: node.position,
    })),
    edges: edges.map((edge) => ({
      id: edge.id,
      source: edge.source,
      target: edge.target,
      sourceHandle: edge.sourceHandle,
      targetHandle: edge.targetHandle,
      label: typeof edge.label === 'string' ? edge.label : null,
    })),
    variables: [],
  }
}

function WorkflowNodeView({ data, selected }: NodeProps<FlowNode>) {
  return (
    <div className={`workflow-node${selected ? ' selected' : ''}${data.invalid ? ' invalid' : ''}`}>
      <Handle type="target" position={Position.Top} isConnectable={!data.readOnly} />
      <strong>{data.label}</strong>
      <small>{data.readOnly ? 'Published snapshot' : 'Workflow node'}</small>
      {(data.handles ?? []).map((handle, index) => (
        <div className="node-output" key={handle}>
          <span>{handle}</span>
          <Handle id={handle} type="source" position={Position.Bottom}
            style={{ left: `${((index + 1) / ((data.handles?.length ?? 0) + 1)) * 100}%` }}
            isConnectable={!data.readOnly} />
        </div>
      ))}
      {!data.handles?.length && <Handle type="source" position={Position.Bottom} isConnectable={!data.readOnly} />}
    </div>
  )
}

function propertyValue(value: unknown): string {
  if (value === undefined || value === null) return ''
  if (typeof value === 'object') return JSON.stringify(value, null, 2)
  return String(value)
}

function parsePropertyValue(raw: string, property: NodeConfigProperty, key: string): unknown {
  if (property.type === 'integer' || property.type === 'number') {
    return raw === '' ? undefined : Number(raw)
  }
  if (property.type === 'boolean') return raw === 'true'
  if (property.type === 'object' || property.type === 'array' || key === 'value') {
    if (!raw.trim()) return undefined
    try { return JSON.parse(raw) as unknown } catch { return raw }
  }
  return raw
}

function ConfigField({
  name,
  property,
  value,
  onChange,
  choices,
}: {
  name: string
  property: NodeConfigProperty
  value: unknown
  onChange: (value: unknown) => void
  choices?: Array<{ value: string; label: string }>
}) {
  const label = property.title || name.replaceAll('_', ' ').replace(/\b[a-z]/g, (letter) => letter.toUpperCase())
  const raw = propertyValue(value)
  const options = property.enum?.map((option) => ({ value: option, label: option })) ?? choices ?? []
  if (property.enum?.length || choices !== undefined) {
    return <label>{label}<select aria-label={label} value={raw} onChange={(event) => onChange(event.target.value)}>
      <option value="">Select…</option>
      {options.map((option) => <option key={option.value} value={option.value}>{option.label}</option>)}
    </select>{property.description && <small>{property.description}</small>}</label>
  }
  const isJson = property.type === 'object' || property.type === 'array' || name === 'mappings' || name === 'value'
  return <label>{label}
    {property.type === 'boolean'
      ? <select aria-label={label} value={raw} onChange={(event) => onChange(event.target.value === 'true')}>
        <option value="">Select…</option><option value="true">True</option><option value="false">False</option>
      </select>
      : isJson
        ? <textarea aria-label={label} rows={3} value={raw} onChange={(event) => onChange(parsePropertyValue(event.target.value, property, name))} />
        : <input aria-label={label}
          type={property.type === 'integer' || property.type === 'number' ? 'number' : 'text'}
          min={property.minimum}
          max={property.maximum}
          value={raw}
          placeholder={name === 'credential_ref' ? 'e.g. vault://team/service-token' : property.description}
          onChange={(event) => onChange(parsePropertyValue(event.target.value, property, name))} />}
    {property.description && <small>{property.description}</small>}
    {name === 'credential_ref' && <small>Reference a future secret-manager entry; never enter a secret here.</small>}
  </label>
}

function WorkflowEditorContent() {
  const { workspaceId = '', workflowId = '', versionNumber } = useParams()
  const navigate = useNavigate()
  const reactFlow = useReactFlow()
  const [detail, setDetail] = useState<WorkflowDetail | null>(null)
  const [workspace, setWorkspace] = useState<Workspace | null>(null)
  const [catalog, setCatalog] = useState<NodeCatalogItem[]>([])
  const [nodes, setNodes] = useState<FlowNode[]>([])
  const [edges, setEdges] = useState<FlowEdge[]>([])
  const [selectedNodeId, setSelectedNodeId] = useState<string | null>(null)
  const [validation, setValidation] = useState<WorkflowValidation | null>(null)
  const [loading, setLoading] = useState(true)
  const [initializing, setInitializing] = useState(true)
  const [saving, setSaving] = useState(false)
  const [publishing, setPublishing] = useState(false)
  const [canUndo, setCanUndo] = useState(false)
  const [canRedo, setCanRedo] = useState(false)
  const [savedSignature, setSavedSignature] = useState('')
  const [error, setError] = useState('')
  const [message, setMessage] = useState('')
  const [workflowName, setWorkflowName] = useState('')
  const [workflowDescription, setWorkflowDescription] = useState('')
  const revisionRef = useRef(1)
  const workflowRevisionRef = useRef(1)
  const savingRef = useRef(false)
  const pastRef = useRef<Snapshot[]>([])
  const futureRef = useRef<Snapshot[]>([])
  const dragStartRef = useRef<Snapshot | null>(null)
  const base = `/workspaces/${workspaceId}/workflows/${workflowId}`
  const isPublishedView = Boolean(versionNumber)
  const canEdit = editableRoles.includes(workspace?.role ?? '')
    && !isPublishedView
    && detail?.status !== 'archived'
  const canPublish = publishRoles.includes(workspace?.role ?? '') && canEdit
  const selectedNode = nodes.find((node) => node.id === selectedNodeId) ?? null
  const isDirty = useMemo(
    () => JSON.stringify(toDefinition(nodes, edges)) !== savedSignature,
    [nodes, edges, savedSignature],
  )
  const nodeTypes = useMemo(() => Object.fromEntries(
    catalog.map((item) => [item.type, WorkflowNodeView]),
  ), [catalog])

  useEffect(() => {
    let active = true
    async function load() {
      setLoading(true)
      setError('')
      try {
        const [workspaceResult, workflowResult, catalogResult] = await Promise.all([
          apiRequest<Workspace>(`/workspaces/${workspaceId}`),
          apiRequest<WorkflowDetail>(base),
          apiRequest<NodeCatalogItem[]>(`${base.split('/workflows/')[0]}/workflows/node-types`),
        ])
        if (!active) return
        setWorkspace(workspaceResult)
        setDetail(workflowResult)
        setWorkflowName(workflowResult.name)
        setWorkflowDescription(workflowResult.description)
        setCatalog(catalogResult)
        workflowRevisionRef.current = workflowResult.workflow_revision
        let currentVersion: WorkflowVersion | null = null
        let readOnly = isPublishedView || !editableRoles.includes(workspaceResult.role)
          || workflowResult.status === 'archived'
        if (versionNumber) {
          currentVersion = await apiRequest<WorkflowVersion>(`${base}/versions/${versionNumber}`)
          readOnly = true
        } else if (workflowResult.draft) {
          currentVersion = workflowResult.draft
        } else if (!readOnly && workflowResult.latest_published_version) {
          const createdDraft = await apiRequest<WorkflowDetail>(`${base}/draft`, {
            method: 'POST',
            body: JSON.stringify({ expected_workflow_revision: workflowResult.workflow_revision }),
          })
          currentVersion = createdDraft.draft
          setDetail(createdDraft)
          workflowRevisionRef.current = createdDraft.workflow_revision
        } else if (workflowResult.latest_published_version) {
          currentVersion = await apiRequest<WorkflowVersion>(
            `${base}/versions/${workflowResult.latest_published_version}`,
          )
          readOnly = true
        }
        if (!active) return
        const loadedNodes = toFlowNodes(currentVersion?.nodes ?? [], readOnly)
        const loadedEdges = toFlowEdges(currentVersion?.edges ?? [])
        setNodes(loadedNodes)
        setEdges(loadedEdges)
        revisionRef.current = currentVersion?.revision ?? 1
        setSavedSignature(JSON.stringify(toDefinition(loadedNodes, loadedEdges)))
      } catch (cause) {
        if (active) setError(cause instanceof Error ? cause.message : 'Could not load workflow')
      } finally {
        if (active) {
          setLoading(false)
          setInitializing(false)
        }
      }
    }
    void load()
    return () => { active = false }
  }, [base, isPublishedView, versionNumber, workspaceId])

  const snapshot = useCallback((): Snapshot => ({
    nodes: structuredClone(nodes),
    edges: structuredClone(edges),
  }), [nodes, edges])

  const remember = useCallback(() => {
    pastRef.current.push(snapshot())
    if (pastRef.current.length > 100) pastRef.current.shift()
    futureRef.current = []
    setCanUndo(true)
    setCanRedo(false)
  }, [snapshot])

  const clearValidation = useCallback(() => {
    setValidation(null)
    setNodes((current) => current.map((node) => (
      node.data.invalid ? { ...node, data: { ...node.data, invalid: false } } : node
    )))
    setEdges((current) => current.map((edge) => (
      edge.style ? { ...edge, style: undefined } : edge
    )))
  }, [])

  const onNodesChange: OnNodesChange<FlowNode> = useCallback((changes) => {
    if (!canEdit) return
    const changed = changes.toArray()
    if (changed.some((change) => change.type === 'remove')) {
      remember()
    }
    if (changed.some((change) => change.type === 'remove' || change.type === 'position')) {
      clearValidation()
    }
    setNodes((current) => changes.applyTo(current))
  }, [canEdit, clearValidation, remember])

  const onEdgesChange: OnEdgesChange<FlowEdge> = useCallback((changes) => {
    if (!canEdit) return
    if (changes.toArray().some((change) => change.type === 'remove')) {
      remember()
      clearValidation()
    }
    setEdges((current) => changes.applyTo(current))
  }, [canEdit, clearValidation, remember])

  const onConnect = useCallback((connection: Connection) => {
    if (!canEdit) return
    remember()
    clearValidation()
    setEdges((current) => addEdge({
      ...connection,
      id: `edge-${crypto.randomUUID()}`,
      animated: true,
    }, current))
  }, [canEdit, clearValidation, remember])

  const saveGraph = useCallback(async (): Promise<boolean> => {
    if (!canEdit || savingRef.current) return false
    const graph = toDefinition(nodes, edges)
    savingRef.current = true
    setSaving(true)
    setError('')
    setMessage('')
    try {
      const saved = await apiRequest<WorkflowDetail>(`${base}/draft`, {
        method: 'PUT',
        body: JSON.stringify({ ...graph, expected_revision: revisionRef.current }),
      })
      if (saved.draft) revisionRef.current = saved.draft.revision
      workflowRevisionRef.current = saved.workflow_revision
      setSavedSignature(JSON.stringify(graph))
      setDetail(saved)
      setMessage('Draft saved')
      return true
    } catch (cause) {
      setError(cause instanceof ApiError && cause.status === 409
        ? 'This draft changed elsewhere. Reload before saving to avoid overwriting newer work.'
        : cause instanceof Error ? cause.message : 'Could not save draft')
      return false
    } finally {
      savingRef.current = false
      setSaving(false)
    }
  }, [base, canEdit, edges, nodes])

  useEffect(() => {
    if (initializing || !canEdit || !isDirty || saving) return
    const timer = window.setTimeout(() => { void saveGraph() }, 900)
    return () => window.clearTimeout(timer)
  }, [canEdit, initializing, isDirty, nodes, edges, saveGraph, saving])

  const validate = useCallback(async (): Promise<WorkflowValidation | null> => {
    const saved = await saveGraph()
    if (!saved) return null
    try {
      const result = await apiRequest<WorkflowValidation>(`${base}/validate`, { method: 'POST' })
      setValidation(result)
      const invalidNodes = new Set(result.errors.map((issue) => issue.node_id).filter(Boolean))
      const invalidEdges = new Set(result.errors.map((issue) => issue.edge_id).filter(Boolean))
      setNodes((current) => current.map((node) => ({
        ...node, data: { ...node.data, invalid: invalidNodes.has(node.id) },
      })))
      setEdges((current) => current.map((edge) => ({
        ...edge,
        style: invalidEdges.has(edge.id) ? { stroke: '#c54040', strokeWidth: 3 } : undefined,
      })))
      return result
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'Could not validate workflow')
      return null
    }
  }, [base, saveGraph])

  async function publish() {
    setPublishing(true)
    setError('')
    setMessage('')
    try {
      const result = await validate()
      if (!result) return
      if (!result.valid) {
        setMessage('Resolve validation errors before publishing.')
        return
      }
      const published = await apiRequest<{ version: WorkflowVersion }>(`${base}/publish`, {
        method: 'POST',
        body: JSON.stringify({ expected_revision: revisionRef.current }),
      })
      navigate(`${base}/versions/${published.version.version_number}`)
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'Could not publish workflow')
    } finally {
      setPublishing(false)
    }
  }

  async function saveMetadata() {
    if (!detail || !canEdit) return
    setError('')
    try {
      const updated = await apiRequest<WorkflowDetail>(base, {
        method: 'PATCH',
        body: JSON.stringify({
          name: workflowName.trim(),
          description: workflowDescription,
          expected_revision: workflowRevisionRef.current,
        }),
      })
      setDetail(updated)
      workflowRevisionRef.current = updated.workflow_revision
      setMessage('Workflow details saved')
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'Could not save workflow details')
    }
  }

  function addCatalogNode(item: NodeCatalogItem, position?: { x: number; y: number }) {
    if (!canEdit) return
    remember()
    clearValidation()
    const id = `node-${crypto.randomUUID()}`
    const created: FlowNode = {
      id,
      type: item.type,
      position: position ?? {
        x: 180 + (nodes.length % 3) * 240,
        y: 120 + Math.floor(nodes.length / 3) * 140,
      },
      data: {
        label: item.title,
        config: nodeDefaults(item),
        handles: nodeHandles(item.type, nodeDefaults(item)),
      },
    }
    setNodes((current) => [...current, created])
    setSelectedNodeId(id)
  }

  function onPaletteDragStart(event: DragEvent<HTMLButtonElement>, item: NodeCatalogItem) {
    event.dataTransfer.setData('application/flowforge-node', item.type)
    event.dataTransfer.effectAllowed = 'move'
  }

  function onCanvasDrop(event: DragEvent<HTMLDivElement>) {
    event.preventDefault()
    const type = event.dataTransfer.getData('application/flowforge-node')
    const item = catalog.find((candidate) => candidate.type === type)
    if (item) {
      const position = reactFlow.screenToFlowPosition({ x: event.clientX, y: event.clientY })
      addCatalogNode(item, position)
    }
  }

  function updateNodeConfig(key: string, value: unknown) {
    if (!selectedNode || !canEdit) return
    remember()
    clearValidation()
    setNodes((current) => current.map((node) => {
      if (node.id !== selectedNode.id) return node
      const config = { ...node.data.config, [key]: value }
      return {
        ...node,
        data: { ...node.data, invalid: false, config, handles: nodeHandles(node.type ?? '', config) },
      }
    }))
  }

  function renameNode(value: string) {
    if (!selectedNode || !canEdit) return
    remember()
    clearValidation()
    setNodes((current) => current.map((node) => node.id === selectedNode.id
      ? { ...node, data: { ...node.data, label: value } } : node))
  }

  function undo() {
    const previous = pastRef.current.pop()
    if (!previous) return
    futureRef.current.push(snapshot())
    setNodes(previous.nodes)
    setEdges(previous.edges)
    clearValidation()
    setCanUndo(pastRef.current.length > 0)
    setCanRedo(true)
  }

  function redo() {
    const next = futureRef.current.pop()
    if (!next) return
    pastRef.current.push(snapshot())
    setNodes(next.nodes)
    setEdges(next.edges)
    clearValidation()
    setCanUndo(true)
    setCanRedo(futureRef.current.length > 0)
  }

  function duplicateSelected() {
    if (!selectedNode || !canEdit) return
    remember()
    const copy: FlowNode = {
      ...structuredClone(selectedNode),
      id: `node-${crypto.randomUUID()}`,
      position: { x: selectedNode.position.x + 45, y: selectedNode.position.y + 45 },
      selected: false,
    }
    clearValidation()
    setNodes((current) => [...current, copy])
    setSelectedNodeId(copy.id)
  }

  function deleteSelected() {
    if (!selectedNode || !canEdit) return
    remember()
    clearValidation()
    setNodes((current) => current.filter((node) => node.id !== selectedNode.id))
    setEdges((current) => current.filter((edge) => edge.source !== selectedNode.id && edge.target !== selectedNode.id))
    setSelectedNodeId(null)
  }

  const onNodeDragStart = useCallback(() => {
    if (canEdit) dragStartRef.current = snapshot()
  }, [canEdit, snapshot])
  const onNodeDragStop = useCallback(() => {
    if (canEdit && dragStartRef.current) {
      pastRef.current.push(dragStartRef.current)
      futureRef.current = []
      setCanUndo(true)
      setCanRedo(false)
      dragStartRef.current = null
    }
  }, [canEdit])

  const propertySchema = catalog.find((item) => item.type === selectedNode?.type)?.config_schema
  const properties = propertySchema?.properties ?? {}
  const categories = [
    { key: 'trigger', title: 'Triggers' },
    { key: 'action', title: 'Actions' },
    { key: 'control', title: 'Control flow' },
  ] as const

  if (loading) return <p className="centered-status" role="status">Loading workflow…</p>

  return (
    <main className="workflow-editor-page">
      <header className="topbar workflow-editor-topbar">
        <Link className="brand" to="/workspaces"><span>F</span> FlowForge</Link>
        <div className="editor-breadcrumb">
          <Link to={`/workspaces/${workspaceId}/workflows`}>Workflows</Link>
          <span>/</span><strong>{isPublishedView ? `Version ${versionNumber}` : 'Editor'}</strong>
        </div>
        <div className="editor-actions">
          <RunWorkflowControl workspaceId={workspaceId} workflowId={workflowId}
            versionNumber={versionNumber ? Number(versionNumber) : detail?.latest_published_version ?? null}
            role={workspace?.role ?? ''} />
          {isPublishedView && <span className="immutable-badge">Immutable published snapshot</span>}
          {canEdit && <span className={isDirty ? 'unsaved-state' : 'saved-state'}>
            {saving ? 'Saving…' : isDirty ? 'Unsaved changes' : message || 'All changes saved'}
          </span>}
          {canEdit && <>
            <button disabled={saving || !isDirty} onClick={() => void saveGraph()}>Save draft</button>
            <button disabled={!canUndo} onClick={undo} aria-label="Undo">Undo</button>
            <button disabled={!canRedo} onClick={redo} aria-label="Redo">Redo</button>
            <button disabled={saving || publishing} onClick={() => void validate()}>Validate</button>
            {canPublish && <button className="primary-button compact-button" disabled={saving || publishing} onClick={() => void publish()}>
              {publishing ? 'Publishing…' : 'Publish'}
            </button>}
          </>}
        </div>
      </header>
      <div className="editor-titlebar">
        <div className="editor-metadata">
          <label>Workflow name<input aria-label="Workflow name" value={workflowName}
            disabled={!canEdit} onChange={(event) => setWorkflowName(event.target.value)} /></label>
          <label>Description<input aria-label="Workflow description" value={workflowDescription}
            disabled={!canEdit} maxLength={2000} onChange={(event) => setWorkflowDescription(event.target.value)} /></label>
          {canEdit && <button onClick={() => void saveMetadata()}>Save details</button>}
        </div>
        <div className="editor-title-links">
          <Link className="quiet-link" to={`/workspaces/${workspaceId}/workflows/${workflowId}/versions`}>Version history</Link>
          <Link className="quiet-link" to={`/workspaces/${workspaceId}/workflows/${workflowId}/executions`}>Executions</Link>
        </div>
      </div>
      {error && <p className="error-banner editor-alert" role="alert">{error}</p>}
      {message && !canEdit && <p className="success-message editor-alert">{message}</p>}
      <div className="workflow-workbench">
        <aside className="node-palette">
          <h2>Node palette</h2>
          <p>Drag a node onto the canvas or click to add.</p>
          {categories.map((category) => (
            <section key={category.key}>
              <h3>{category.title}</h3>
              {catalog.filter((item) => item.category === category.key).map((item) => (
                <button key={item.type} className="palette-node" data-node-type={item.type}
                  draggable={canEdit} disabled={!canEdit}
                  onDragStart={(event) => onPaletteDragStart(event, item)}
                  onClick={() => addCatalogNode(item)}>
                  <span>{item.title}</span><small>{item.type.replaceAll('_', ' ')}</small>
                </button>
              ))}
            </section>
          ))}
        </aside>
        <section className="workflow-canvas" onDrop={onCanvasDrop}
          onDragOver={(event) => event.preventDefault()} aria-label="Workflow canvas">
          <ReactFlow
            nodes={nodes}
            edges={edges}
            nodeTypes={nodeTypes}
            onNodesChange={onNodesChange}
            onEdgesChange={onEdgesChange}
            onConnect={onConnect}
            onNodeClick={(_event, node) => setSelectedNodeId(node.id)}
            onPaneClick={() => setSelectedNodeId(null)}
            onNodeDragStart={onNodeDragStart}
            onNodeDragStop={onNodeDragStop}
            nodesDraggable={canEdit}
            nodesConnectable={canEdit}
            elementsSelectable
            fitView
          >
            <Background />
            <Controls />
            <MiniMap pannable zoomable />
          </ReactFlow>
        </section>
        <aside className="node-inspector">
          {selectedNode ? <>
            <div className="inspector-heading"><h2>Node settings</h2>
              {canEdit && <div><button aria-label="Duplicate node" onClick={duplicateSelected}>Duplicate</button>
                <button className="danger-text" aria-label="Delete node" onClick={deleteSelected}>Delete</button></div>}
            </div>
            <p className="node-type-label">{selectedNode.type?.replaceAll('_', ' ') ?? 'workflow node'}</p>
            <label>Node label<input aria-label="Node label" value={selectedNode.data.label}
              disabled={!canEdit} onChange={(event) => renameNode(event.target.value)} /></label>
            {Object.entries(properties).map(([key, property]) => (
              <ConfigField key={key} name={key} property={property}
                value={selectedNode.data.config[key]}
                choices={key === 'parallel_node_id' ? nodes
                  .filter((node) => node.type === 'parallel')
                  .map((node) => ({ value: node.id, label: node.data.label })) : undefined}
                onChange={(value) => updateNodeConfig(key, value)} />
            ))}
            {!Object.keys(properties).length && <p className="muted">No configuration is required for this node.</p>}
          </> : <div className="inspector-empty"><h2>Node settings</h2><p>Select a node to edit its label and configuration.</p></div>}
          {validation && <section className={`validation-panel${validation.valid ? ' validation-ok' : ' validation-errors'}`}>
            <h3>{validation.valid ? 'Graph is valid' : `${validation.errors.length} validation issue${validation.errors.length === 1 ? '' : 's'}`}</h3>
            {!validation.valid && <ul>{validation.errors.map((issue, index) => (
              <li key={`${issue.code}-${issue.node_id}-${issue.edge_id}-${index}`}>
                <strong>{issue.code}</strong> {issue.message}
              </li>
            ))}</ul>}
            {validation.valid && <p>Ready to publish. The graph is validated and persisted.</p>}
          </section>}
        </aside>
      </div>
      <div className="editor-footer">
        <span>{nodes.length} nodes · {edges.length} connections</span>
        {canEdit && <span>{isDirty ? 'Draft changes will save automatically.' : 'Draft synchronized.'}</span>}
      </div>
    </main>
  )
}

export function WorkflowEditorPage() {
  return <ReactFlowProvider><WorkflowEditorContent /></ReactFlowProvider>
}
