import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { useCamera, useFullScreen, useRegisterEvents, useSigma, SigmaContainer } from '@react-sigma/core'
import { EdgeArrowProgram, NodeCircleProgram } from 'sigma/rendering'
import { EdgeCurvedArrowProgram } from '@sigma/edge-curve'
import { MultiDirectedGraph } from 'graphology'
import forceAtlas2 from 'graphology-layout-forceatlas2'
import FA2Supervisor from 'graphology-layout-forceatlas2/worker'
import { useTranslation } from 'react-i18next'
import {
  getOntologyGraphFacets, queryGraphs, type LightragGraphType,
  type OntologyGraphFacets
} from '@/api/lightrag'
import '@react-sigma/core/lib/style.css'

const palette = ['#2563eb', '#059669', '#d97706', '#9333ea', '#0891b2', '#dc2626', '#4f46e5', '#be185d']
function colorForType(type: string) {
  let h = 0
  for (const c of type) h = (h * 31 + c.charCodeAt(0)) | 0
  return palette[(h >>> 0) % palette.length]
}

type Selection = { kind: 'node' | 'edge'; id: string } | null

function GraphInteraction({ onSelect }: { onSelect: (value: Selection) => void }) {
  const sigma = useSigma()
  const register = useRegisterEvents()
  const dragged = useRef<string | null>(null)
  useEffect(() => {
    register({
      clickNode: ({ node }) => onSelect({ kind: 'node', id: node }),
      clickEdge: ({ edge }) => onSelect({ kind: 'edge', id: edge }),
      clickStage: () => onSelect(null),
      downNode: ({ node }) => {
        dragged.current = node
        sigma.getGraph().setNodeAttribute(node, 'highlighted', true)
      },
      mousemovebody: event => {
        if (!dragged.current) return
        const position = sigma.viewportToGraph(event)
        sigma.getGraph().mergeNodeAttributes(dragged.current, position)
        event.preventSigmaDefault()
        event.original.preventDefault()
        event.original.stopPropagation()
      },
      mouseup: () => {
        if (dragged.current && sigma.getGraph().hasNode(dragged.current))
          sigma.getGraph().removeNodeAttribute(dragged.current, 'highlighted')
        dragged.current = null
      }
    })
  }, [onSelect, register, sigma])
  return null
}

function GraphLoader({ graph, layoutRevision }: { graph: MultiDirectedGraph; layoutRevision: number }) {
  const sigma = useSigma()
  useEffect(() => {
    sigma.setGraph(graph)
    if (graph.order <= 1) return
    // Use the existing WebWorker-based ForceAtlas2 integration. Synchronous
    // layout on the React render thread would freeze panning and selections.
    const layout = new FA2Supervisor(graph as never, {
      settings: forceAtlas2.inferSettings(graph.order)
    })
    layout.start()
    const timer = window.setTimeout(() => layout.stop(), 1250)
    return () => {
      window.clearTimeout(timer)
      layout.kill()
    }
  }, [graph, layoutRevision, sigma])
  return null
}

function GraphToolbar({ onLayout }: { onLayout: () => void }) {
  const { zoomIn, zoomOut, reset } = useCamera({ duration: 200, factor: 1.5 })
  const { isFullScreen, toggle } = useFullScreen()
  return <div className="absolute bottom-3 left-3 z-10 flex gap-1 rounded-lg border bg-background/90 p-2 shadow">
    <button type="button" aria-label="Zoom in" title="Zoom in" className="rounded border px-2 py-1" onClick={() => zoomIn()}>+</button>
    <button type="button" aria-label="Zoom out" title="Zoom out" className="rounded border px-2 py-1" onClick={() => zoomOut()}>−</button>
    <button type="button" className="rounded border px-2 py-1" onClick={() => reset()}>Reset</button>
    <button type="button" className="rounded border px-2 py-1" onClick={onLayout}>ForceAtlas2</button>
    <button type="button" className="rounded border px-2 py-1" onClick={toggle}>{isFullScreen ? 'Exit full screen' : 'Full screen'}</button>
  </div>
}

function ChoiceFilter({ heading, options, selected, onChange }: {
  heading: string
  options: Array<{ name: string; count: number }>
  selected: string[]
  onChange: (values: string[]) => void
}) {
  const toggle = (name: string, enabled: boolean) =>
    onChange(enabled ? [...selected, name] : selected.filter(value => value !== name))
  return <details className="relative rounded border p-2 text-sm">
    <summary className="cursor-pointer select-none">{heading} ({selected.length || 'all'})</summary>
    <div className="mt-2 max-h-40 min-w-48 overflow-auto">
      <button type="button" className="mb-1 text-xs underline" onClick={() => onChange([])}>Clear filter</button>
      {options.map(option => <label key={option.name} className="flex items-center gap-2 py-1">
        <input type="checkbox" checked={selected.includes(option.name)} onChange={event => toggle(option.name, event.target.checked)} />
        <span className="min-w-0 flex-1 break-all">{option.name}</span>
        <span className="text-muted-foreground">{option.count}</span>
      </label>)}
    </div>
  </details>
}

function makeGraph(data: LightragGraphType): MultiDirectedGraph {
  const graph = new MultiDirectedGraph()
  const n = Math.max(1, data.nodes.length)
  data.nodes.forEach((node, index) => {
    const theta = 2 * Math.PI * index / n
    graph.addNode(node.id, {
      x: Math.cos(theta) * 10 + index * 0.001,
      y: Math.sin(theta) * 10,
      size: 9,
      label: node.properties?.name || node.labels?.[0] || node.id,
      color: colorForType(String(node.properties?.type || 'Unknown')),
      borderColor: '#fff'
    })
  })
  const peers = new Map<string, typeof data.edges>()
  for (const edge of data.edges) {
    if (!graph.hasNode(edge.source) || !graph.hasNode(edge.target)) continue
    const pair = [edge.source, edge.target].sort().join('\u0000')
    const group = peers.get(pair) || []
    group.push(edge)
    peers.set(pair, group)
  }
  for (const edge of data.edges) {
    if (!graph.hasNode(edge.source) || !graph.hasNode(edge.target)) continue
    const group = peers.get([edge.source, edge.target].sort().join('\u0000'))!
    const offset = group.findIndex(item => item.id === edge.id) - (group.length - 1) / 2
    graph.addDirectedEdgeWithKey(edge.id, edge.source, edge.target, {
      type: group.length > 1 || edge.source === edge.target ? 'curvedArrow' : 'arrow',
      curvature: edge.source === edge.target ? 0.5 : Math.abs(offset) < 0.001 ? 0.12 : offset * 0.25,
      label: edge.type,
      size: 1.8,
      color: '#64748b'
    })
  }
  return graph
}

const emptyFacets: OntologyGraphFacets = {
  types: [], predicates: [], files: [], totals: { entities: 0, relations: 0, files: 0 }
}

export default function OntologyGraphViewer() {
  const { i18n } = useTranslation()
  const zh = i18n.language.startsWith('zh')
  const [q, setQ] = useState('')
  const [label, setLabel] = useState('*')
  const [types, setTypes] = useState<string[]>([])
  const [predicates, setPredicates] = useState<string[]>([])
  const [sources, setSources] = useState<string[]>([])
  const [page, setPage] = useState(1)
  const [refresh, setRefresh] = useState(0)
  const [layoutRevision, setLayoutRevision] = useState(0)
  const [facets, setFacets] = useState<OntologyGraphFacets>(emptyFacets)
  const [data, setData] = useState<LightragGraphType>({ nodes: [], edges: [] })
  const [selection, setSelection] = useState<Selection>(null)
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(false)

  useEffect(() => {
    let live = true
    getOntologyGraphFacets().then(next => { if (live) setFacets(next) })
      .catch(err => { if (live) setError(String(err)) })
    return () => { live = false }
  }, [refresh])

  useEffect(() => {
    let live = true
    setLoading(true)
    setError('')
    queryGraphs(label, 2, 120, { types, predicates, sources, page })
      .then(next => { if (live) { setData(next); setSelection(null) } })
      .catch(err => { if (live) { setError(String(err)); setData({ nodes: [], edges: [] }) } })
      .finally(() => { if (live) setLoading(false) })
    return () => { live = false }
  }, [label, types, predicates, sources, page, refresh])

  const graph = useMemo(() => makeGraph(data), [data])
  const onSelect = useCallback((value: Selection) => setSelection(value), [])
  const selectedNode = selection?.kind === 'node' ? data.nodes.find(n => n.id === selection.id) : undefined
  const selectedEdge = selection?.kind === 'edge' ? data.edges.find(e => e.id === selection.id) : undefined
  const detail = selectedNode?.properties || selectedEdge?.properties
  const pages = Math.max(1, data.total_pages || 1)

  return <div className="flex h-full flex-col gap-2 overflow-hidden p-3">
    <form onSubmit={event => { event.preventDefault(); setPage(1); setLabel(q.trim() || '*') }} className="flex gap-2">
      <input value={q} onChange={event => setQ(event.target.value)}
        className="min-w-0 flex-1 rounded border bg-background px-3 py-2" placeholder={zh ? '搜索实例 ID、名称、别名或属性' : 'Search instance ID, name, alias or property'} />
      <button className="rounded border px-3" type="submit">{zh ? '搜索' : 'Search'}</button>
      <button className="rounded border px-3" type="button" onClick={() => {
        setQ(''); setLabel('*'); setPage(1); setTypes([]); setPredicates([]); setSources([]); setRefresh(n => n + 1)
      }}>{zh ? '全部 / 刷新' : 'All / refresh'}</button>
    </form>
    <div className="flex flex-wrap gap-2">
      <ChoiceFilter heading={zh ? '本体类型' : 'Types'} options={facets.types} selected={types} onChange={values => {setTypes(values); setPage(1)}}/>
      <ChoiceFilter heading={zh ? '关系谓词' : 'Predicates'} options={facets.predicates} selected={predicates} onChange={values => {setPredicates(values); setPage(1)}}/>
      <ChoiceFilter heading={zh ? '来源文档' : 'Sources'} options={facets.files} selected={sources} onChange={values => {setSources(values); setPage(1)}}/>
    </div>
    <div className="flex items-center justify-between gap-2 text-sm text-muted-foreground">
      <span>{zh ? '全库实例' : 'All entities'} {facets.totals.entities} · {zh ? '全库关系' : 'All relations'} {facets.totals.relations} · {zh ? '筛选结果' : 'Matched'} {data.total_nodes ?? data.nodes.length} · {zh ? '本页节点' : 'Visible'} {data.nodes.length}</span>
      <div className="flex items-center gap-2">
        <button type="button" className="rounded border px-2" disabled={page <= 1} onClick={() => setPage(n => n - 1)}>{zh ? '上一页' : 'Prev'}</button>
        <span>{page} / {pages}</span>
        <button type="button" className="rounded border px-2" disabled={page >= pages} onClick={() => setPage(n => n + 1)}>{zh ? '下一页' : 'Next'}</button>
      </div>
    </div>
    {error && <p role="alert" className="text-red-600">{error}</p>}
    <div className="grid min-h-0 flex-1 grid-cols-1 gap-2 lg:grid-cols-[minmax(0,2fr)_minmax(280px,1fr)]">
      <div className="relative min-h-[350px] overflow-hidden rounded border">
        <SigmaContainer settings={{
          allowInvalidContainer: true,
          defaultNodeType: 'circle',
          nodeProgramClasses: { circle: NodeCircleProgram },
          defaultEdgeType: 'arrow',
          edgeProgramClasses: { arrow: EdgeArrowProgram, curvedArrow: EdgeCurvedArrowProgram },
          renderEdgeLabels: true,
          enableEdgeEvents: true,
          labelSize: 12
        }} className="!size-full !bg-background">
          <GraphLoader graph={graph} layoutRevision={layoutRevision} />
          <GraphInteraction onSelect={onSelect} />
          <GraphToolbar onLayout={() => setLayoutRevision(n => n + 1)} />
        </SigmaContainer>
        {loading && <div className="absolute inset-0 flex items-center justify-center bg-background/60">{zh ? '读取图谱中…' : 'Loading graph…'}</div>}
      </div>
      <section className="min-h-0 overflow-y-auto rounded border p-3">
        {detail ? <>
          <h2 className="break-words text-lg font-semibold">{selectedNode?.properties.name || selectedEdge?.type}</h2>
          <p className="text-xs text-muted-foreground">{selectedNode?.properties.type || selectedEdge?.type}</p>
          <p className="break-all text-xs text-muted-foreground">{selection?.id}</p>
          {selectedNode && <button type="button" className="mt-2 rounded border px-2 py-1" onClick={() => {
            setQ(selectedNode.id); setLabel(selectedNode.id); setPage(1)
          }}>{zh ? '展开关联实例' : 'Expand neighbors'}</button>}
          {selectedEdge && <p className="my-2 text-xs">{selectedEdge.source} → {selectedEdge.target}</p>}
          <h3 className="my-2 font-semibold">{zh ? '抽取属性' : 'Properties'}</h3>
          <table className="w-full text-sm"><tbody>{Object.entries(detail.properties || {}).map(([key,value])=><tr key={key} className="border-b"><th className="break-all p-1 text-left">{key}</th><td className="break-all p-1">{JSON.stringify(value)}</td></tr>)}</tbody></table>
          {(detail.missingRequired || []).length > 0 && <p className="my-2 text-amber-600">{zh ? '缺少必填属性：' : 'Missing required: '}{detail.missingRequired.join(', ')}</p>}
          {Object.keys(detail.propertyConflicts || {}).length > 0 && <p className="my-2 text-amber-600">{zh ? '属性存在来源冲突' : 'Conflicting source values'}</p>}
          {(detail.assertions || []).map((assertion: Record<string, any>, index: number)=><details className="my-2 border-t pt-2" key={assertion.sourceAssertionId || index}>
            <summary className="cursor-pointer break-all text-xs">{assertion.filePaths?.join(', ') || 'Source'} · {assertion.confidence ?? '—'}</summary>
            <p className="whitespace-pre-wrap text-sm">{assertion.evidenceQuote}</p>
            {Object.entries(assertion.propertyClaims || {}).map(([name, claim]) => <div key={name} className="py-1 text-xs">
              <b>{name}: </b>{JSON.stringify((claim as any).value)}
              <p>{(claim as any).evidence} · {(claim as any).confidence ?? '—'}</p>
            </div>)}
          </details>)}
        </> : <p className="text-sm text-muted-foreground">{zh ? '点击节点或关系查看属性和证据。拖动节点、滚轮缩放、拖动空白处平移。' : 'Select a node or relationship for attributes and evidence. Drag nodes, zoom and pan.'}</p>}
        <div className="mt-3 border-t pt-2 text-xs">
          {facets.types.map(item => <span key={item.name} className="mr-3 inline-flex items-center gap-1">
            <span className="inline-block size-2 rounded-full" style={{backgroundColor:colorForType(item.name)}}/>{item.name}
          </span>)}
        </div>
      </section>
    </div>
  </div>
}
