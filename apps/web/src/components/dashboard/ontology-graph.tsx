import '@xyflow/react/dist/style.css'
import { Background, Controls, type Edge, MarkerType, type Node, ReactFlow } from '@xyflow/react'
import { useMemo } from 'react'
import type { DemoOntologyResponse } from '~/server/api'

interface OntologyGraphProps {
  ontology: DemoOntologyResponse | null
  relationships?: ReadonlyArray<{
    id: string
    from_concept_id: string
    to_concept_id: string
    relation_name: string
  }>
}

export function OntologyGraph({ ontology, relationships }: OntologyGraphProps) {
  const { nodes, edges } = useMemo(() => {
    const builtNodes: Array<Node> = []
    const builtEdges: Array<Edge> = []
    if (!ontology) return { nodes: builtNodes, edges: builtEdges }

    // Left column: Physical Tables (Knowledge Graph / Schema Layer)
    ontology.tables.forEach((tbl, idx) => {
      const isBlocked = tbl.isolation_mode === 'blocked'
      const isInherited = tbl.isolation_mode === 'inherited'
      builtNodes.push({
        id: `tbl:${tbl.name}`,
        position: { x: 20, y: 20 + idx * 84 },
        data: {
          label: (
            <div className="text-left">
              <div className="font-mono text-[11px] font-semibold">{tbl.name}</div>
              <div className="text-[10px] opacity-75">
                {tbl.dialect} · {tbl.isolation_mode}
              </div>
            </div>
          ),
        },
        style: {
          width: 210,
          borderRadius: 10,
          padding: '8px 10px',
          border: isBlocked
            ? '1px solid #fca5a5'
            : isInherited
              ? '1px solid #fcd34d'
              : '1px solid #cbd5e1',
          background: isBlocked ? '#fef2f2' : isInherited ? '#fffbeb' : '#ffffff',
          color: '#0f172a',
        },
      })
    })

    // Middle column: Business Concepts & Subclasses (Ontology Layer)
    const conceptNameToId = new Map<string, string>()
    ontology.concepts.forEach((c) => conceptNameToId.set(c.name, `concept:${c.id}`))

    ontology.concepts.forEach((c, idx) => {
      const isInternal = c.audience === 'internal_only'
      const isSubtype = Boolean(c.parent)
      builtNodes.push({
        id: `concept:${c.id}`,
        position: { x: isSubtype ? 520 : 310, y: 20 + idx * 84 },
        data: {
          label: (
            <div className="text-left">
              <div className="text-xs font-semibold">{c.name}</div>
              <div className="font-mono text-[10px] opacity-75">
                {c.subtype_filter ? c.subtype_filter : c.audience}
              </div>
            </div>
          ),
        },
        style: {
          width: 200,
          borderRadius: 10,
          padding: '8px 10px',
          border: isInternal
            ? '1px solid #fca5a5'
            : isSubtype
              ? '1px solid #7dd3fc'
              : '1px solid #6ee7b7',
          background: isInternal ? '#fef2f2' : isSubtype ? '#f0f9ff' : '#ecfdf5',
          color: '#0f172a',
        },
      })

      // Physical table -> Concept mapping edge
      if (c.table && ontology.tables.some((table) => table.name === c.table))
        builtEdges.push({
          id: `map:${tblEdgeId(c.table, c.id)}`,
          source: `tbl:${c.table}`,
          target: `concept:${c.id}`,
          animated: true,
          style: { stroke: '#94a3b8', strokeDasharray: '4 4' },
        })

      // Parent -> Subtype inheritance edge
      if (c.parent) {
        const parentNodeId = conceptNameToId.get(c.parent)
        if (parentNodeId) {
          builtEdges.push({
            id: `sub:${parentNodeId}->${c.id}`,
            source: parentNodeId,
            target: `concept:${c.id}`,
            label: 'subclass',
            labelStyle: { fontSize: 10, fill: '#0369a1' },
            markerEnd: { type: MarkerType.ArrowClosed, color: '#0284c7' },
            style: { stroke: '#0284c7', strokeWidth: 1.5 },
          })
        }
      }
    })

    // Right column: Domain Business Rules
    ontology.business_rules.forEach((r, idx) => {
      const ruleNodeId = `rule:${r.id}`
      builtNodes.push({
        id: ruleNodeId,
        position: { x: 760, y: 80 + idx * 110 },
        data: {
          label: (
            <div className="text-left">
              <div className="text-xs font-semibold">Rule: {r.name}</div>
              <div className="text-[10px] opacity-80">SQL predicate</div>
            </div>
          ),
        },
        style: {
          width: 205,
          borderRadius: 10,
          padding: '8px 10px',
          border: '1px solid #c4b5fd',
          background: '#f5f3ff',
          color: '#3b0764',
        },
      })

      r.applies_to.forEach((cname) => {
        const cNodeId = conceptNameToId.get(cname)
        if (cNodeId) {
          builtEdges.push({
            id: `rule-edge:${cNodeId}->${r.id}`,
            source: cNodeId,
            target: ruleNodeId,
            label: 'governs',
            labelStyle: { fontSize: 10, fill: '#6d28d9' },
            style: { stroke: '#7c3aed', strokeWidth: 1.5 },
          })
        }
      })
    })

    for (const join of relationships ?? []) {
      builtEdges.push({
        id: `relationship:${join.id}`,
        source: `concept:${join.from_concept_id}`,
        target: `concept:${join.to_concept_id}`,
        label: join.relation_name,
        markerEnd: { type: MarkerType.ArrowClosed },
      })
    }
    return { nodes: builtNodes, edges: builtEdges }
  }, [ontology, relationships])

  return (
    <div className="h-[440px] w-full overflow-hidden rounded-lg border border-border bg-muted/20">
      <ReactFlow nodes={nodes} edges={edges} fitView proOptions={{ hideAttribution: true }}>
        <Background gap={16} size={1} />
        <Controls showInteractive={false} />
      </ReactFlow>
    </div>
  )
}

function tblEdgeId(table: string, conceptId: string): string {
  return `${table}-${conceptId}`
}
