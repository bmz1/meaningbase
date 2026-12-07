import { ManagedRuntime } from 'effect'
import { OntoApiServiceLive } from './onto-api.service'

/**
 * Shared Effect v4 ManagedRuntime for TanStack Start server functions.
 * Reuses HTTP client & config layers across requests without rebuilding per call.
 */
export const ServerRuntime = ManagedRuntime.make(OntoApiServiceLive)
