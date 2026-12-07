import {
  createContext,
  type ReactNode,
  useCallback,
  useContext,
  useEffect,
  useRef,
  useState,
} from 'react'
import { type DataSourceItem, listSourcesFn } from '~/server/api'

interface WorkspaceContextValue {
  sources: DataSourceItem[]
  isLoading: boolean
  sourceError: boolean
  refreshSources: () => Promise<DataSourceItem[]>
}

const WorkspaceContext = createContext<WorkspaceContextValue | null>(null)

export function WorkspaceProvider({ children }: { children: ReactNode }) {
  const [sources, setSources] = useState<DataSourceItem[]>([])
  const [isLoading, setIsLoading] = useState(true)
  const [sourceError, setSourceError] = useState(false)
  const revision = useRef(0)

  const refreshSources = useCallback(async () => {
    const current = ++revision.current
    try {
      const result = await listSourcesFn()
      if (current === revision.current) {
        setSourceError(result === null)
        if (result) setSources(result)
      }
      return result ?? []
    } catch {
      if (current === revision.current) setSourceError(true)
      return []
    } finally {
      if (current === revision.current) setIsLoading(false)
    }
  }, [])

  useEffect(() => {
    void refreshSources()
    return () => {
      revision.current++
    }
  }, [refreshSources])

  return (
    <WorkspaceContext.Provider value={{ sources, isLoading, sourceError, refreshSources }}>
      {children}
    </WorkspaceContext.Provider>
  )
}

export function useWorkspace(): WorkspaceContextValue {
  const context = useContext(WorkspaceContext)
  if (!context) throw new Error('useWorkspace must be used inside WorkspaceProvider')
  return context
}
