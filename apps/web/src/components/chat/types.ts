import type { AskResponse } from '~/server/api'

export interface ToolStepPart {
  readonly id: string
  readonly title: string
  readonly state: 'running' | 'done' | 'error'
  readonly detail: string
  readonly scores?: Record<string, number>
  readonly guarded_sql?: string
}

export interface ChatMessage {
  readonly id: string
  readonly role: 'user' | 'assistant'
  readonly text: string
  readonly steps: Array<ToolStepPart>
  readonly response?: AskResponse
  readonly status: 'streaming' | 'done' | 'error'
  readonly error?: string
}
