import { OntologyChat } from '~/components/chat/chat'

interface AskPanelProps {
  mode: 'internal' | 'b2b2b'
  activeTenant: string
  embedToken?: string
}

export function AskPanel({ mode, activeTenant, embedToken }: AskPanelProps) {
  return <OntologyChat mode={mode} activeTenant={activeTenant} embedToken={embedToken} />
}
