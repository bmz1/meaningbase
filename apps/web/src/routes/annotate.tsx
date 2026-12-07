import { createFileRoute, redirect } from '@tanstack/react-router'

export const Route = createFileRoute('/annotate')({
  beforeLoad: () => {
    throw redirect({ to: '/sources' })
  },
})
