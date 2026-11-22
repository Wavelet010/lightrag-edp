import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { queryGraphs, type LightragGraphType } from '@/api/lightrag'

export default function OntologyGraphViewer() {
  const { i18n } = useTranslation()
  const zh = i18n.language.startsWith('zh')
  const [query, setQuery] = useState('')
  const [filter, setFilter] = useState('*')
  const [revision, setRevision] = useState(0)
  const [graph, setGraph] = useState<LightragGraphType>({ nodes: [], edges: [] })
  const [selected, setSelected] = useState('')
  const [error, setError] = useState('')
  const [type, setType] = useState('')
  useEffect(() => {
    let active = true
    setError('')
    queryGraphs(filter, 2, 40).then(result => {
      if (active) { setGraph(result); setSelected(''); setType('') }
    }).catch(err => { if(active) {setError(String(err));setGraph({nodes:[],edges:[]})} })
    return () => { active = false }
  }, [filter, revision])
  const visibleNodes = graph.nodes.filter(n=>!type||n.properties.type===type)
  const visibleIds = new Set(visibleNodes.map(n=>n.id))
  const visibleEdges = graph.edges.filter(e=>visibleIds.has(e.source)&&visibleIds.has(e.target))
  const node = visibleNodes.find(n => n.id === selected)
  const relation = visibleEdges.find(n => n.id === selected)
  const detail = node?.properties || relation?.properties
  const positions = new Map(visibleNodes.map((n, i) => {
    const theta = 2*Math.PI*i/Math.max(1,visibleNodes.length)
    return [n.id, {x: 430+310*Math.cos(theta), y: 310+230*Math.sin(theta)}] as const
  }))
  const types = [...new Set(graph.nodes.map(n=>String(n.properties.type||'')))].filter(Boolean)
  return <div className="flex h-full flex-col overflow-auto p-3 gap-3">
    <form className="flex gap-2" onSubmit={event => {event.preventDefault();setFilter(query.trim() || '*');setRevision(n=>n+1)}}>
      <input className="border rounded px-3 py-1 flex-1 bg-background" value={query} onChange={e=>setQuery(e.target.value)}
        placeholder={zh ? '实例名称、编号或属性搜索' : 'Search name, ID, or attribute'} />
      <button className="border rounded px-3" type="submit">{zh?'搜索 / 刷新':'Search / refresh'}</button>
      <button className="border rounded px-3" type="button" onClick={()=>{setQuery('');setFilter('*');setRevision(n=>n+1)}}>{zh?'全部':'All'}</button>
      <select className="border rounded bg-background px-2" value={type} onChange={e=>{setType(e.target.value);setSelected('')}}>
        <option value="">{zh?'全部类型':'All types'}</option>{types.map(t=><option key={t}>{t}</option>)}
      </select>
    </form>
    {error && <p className="text-red-500">{error}</p>}
    <p className="text-sm text-muted-foreground">{zh?'当前显示（最多40个实例，可搜索或点击实例展开）':'Showing up to 40 instances; search or expand an instance'}: {visibleNodes.length} / {visibleEdges.length}</p>
    <div className="grid min-h-0 flex-1 grid-cols-[minmax(0,2fr)_minmax(280px,1fr)] gap-3">
      <div className="border rounded overflow-auto">
        <svg viewBox="0 0 860 620" className="w-full min-w-[540px] text-foreground">
          <defs><marker id="ontology-arrow" markerWidth="9" markerHeight="9" refX="8" refY="4" orient="auto"><path d="M0 0L8 4L0 8Z" fill="currentColor"/></marker></defs>
          {visibleEdges.map((edge) => {
            const a = positions.get(edge.source), b = positions.get(edge.target)
            if(!a || !b) return null
            const peers = visibleEdges.filter(e => (e.source===edge.source && e.target===edge.target)||(e.source===edge.target && e.target===edge.source))
            const offset = (peers.findIndex(e=>e.id===edge.id)-(peers.length-1)/2)*35
            const dx=b.x-a.x,dy=b.y-a.y,len=Math.hypot(dx,dy)||1
            const start={x:a.x+dx/len*17,y:a.y+dy/len*17}, end={x:b.x-dx/len*20,y:b.y-dy/len*20}
            const sign=edge.source<edge.target?1:-1
            const mid={x:(a.x+b.x)/2-dy/len*offset*sign,y:(a.y+b.y)/2+dx/len*offset*sign}
            const d=edge.source===edge.target? 'M '+(a.x+12)+' '+(a.y-12)+' C '+(a.x+70)+' '+(a.y-80)+' '+(a.x-70)+' '+(a.y-80)+' '+(a.x-12)+' '+(a.y-12) : 'M '+start.x+' '+start.y+' Q '+mid.x+' '+mid.y+' '+end.x+' '+end.y
            return <g key={edge.id} onClick={()=>setSelected(edge.id)} className="cursor-pointer">
              <path d={d} fill="none" stroke="transparent" strokeWidth="15"/>
              <path d={d} fill="none" stroke="currentColor" strokeOpacity={selected===edge.id?1:0.55} markerEnd="url(#ontology-arrow)"/>
              <text x={mid.x} y={mid.y-4} fontSize="10" fill="currentColor" textAnchor="middle">{edge.type}</text>
            </g>
          })}
          {visibleNodes.map(n => {
            const p=positions.get(n.id)!
            return <g key={n.id} onClick={()=>setSelected(n.id)} className="cursor-pointer">
              <circle cx={p.x} cy={p.y} r="16" fill={selected===n.id?'#059669':'#2563eb'}/>
              <text x={p.x} y={p.y+30} fill="currentColor" textAnchor="middle" fontSize="11">{String(n.properties.name||n.id).slice(0,24)}</text>
              <title>{n.properties.name} · {n.properties.type}</title>
            </g>
          })}
        </svg>
        <div className="p-2 border-t text-sm">
          {visibleEdges.map(r=><button key={r.id} className="border rounded m-1 px-2" onClick={()=>setSelected(r.id)}>{visibleNodes.find(n=>n.id===r.source)?.properties.name} → {r.type} → {visibleNodes.find(n=>n.id===r.target)?.properties.name}</button>)}
        </div>
      </div>
      <div className="border rounded p-3 overflow-auto">
        {detail ? <>
          <h2 className="font-bold text-lg">{detail.name || detail.predicate}</h2>
          <p className="text-sm">{detail.type || detail.predicate}</p>
          {node && <button className="border rounded px-2 my-2" onClick={()=>{setFilter(node.id);setRevision(n=>n+1)}}>{zh?'展开关联':'Expand'}</button>}
          <p className="break-all text-xs text-muted-foreground">{selected}</p>
          <table className="w-full text-sm my-3"><tbody>{Object.entries(detail.properties||{}).map(([k,v])=><tr key={k} className="border-b"><th className="text-left p-1">{k}</th><td className="break-all p-1">{JSON.stringify(v)}</td></tr>)}</tbody></table>
          {(detail.missingRequired||[]).length>0 && <p className="text-amber-600">{zh?"未抽取到必填属性：":"Missing required attributes: "}{detail.missingRequired.join(", ")}</p>}
          {Object.keys(detail.propertyConflicts||{}).length>0 && <p className="text-amber-600">{zh?'存在多个来源值，请查看断言':'Conflicting source values'}</p>}
          {(detail.assertions||[]).map((a:Record<string,any>,i:number)=><details key={a.sourceAssertionId||i} className="border-t py-2"><summary>{a.filePaths?.join(', ')} · {a.confidence??'—'}</summary>
            <p className="whitespace-pre-wrap text-sm">{a.evidenceQuote}</p>
            {Object.entries(a.propertyClaims||{}).map(([k,c])=> <div key={k} className="p-1 text-sm"><b>{k}: </b>{JSON.stringify((c as any).value)}<p className="text-muted-foreground">{(c as any).evidence} · {(c as any).confidence??'—'}</p></div>)}
          </details>)}
        </>:<p className="text-muted-foreground">{zh?'点击实例或关系查看完整属性及证据':'Select an instance or relation to inspect attributes and evidence'}</p>}
      </div>
    </div>
  </div>
}
