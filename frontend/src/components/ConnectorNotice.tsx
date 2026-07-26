/** Reports connectors that could not be searched. */
import { formatConnector } from '../format'
import type { ItemSourcingResult } from '../types'

/**
 * Errors identical across every item, which are about the source rather than
 * the item. Shown once at the top instead of repeated under each result.
 */
export function sharedConnectorErrors(
  items: ItemSourcingResult[],
): Record<string, string> {
  const first = items[0]
  if (!first || items.length === 0) return {}
  const shared: Record<string, string> = {}
  for (const [connector, reason] of Object.entries(first.connector_errors)) {
    if (items.every((item) => item.connector_errors[connector] === reason)) {
      shared[connector] = reason
    }
  }
  return shared
}

export function ConnectorNotice({
  errors,
  testId,
}: {
  errors: Record<string, string>
  testId: string
}) {
  const entries = Object.entries(errors)
  if (entries.length === 0) return null

  return (
    <div
      data-testid={testId}
      className="mb-4 rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-900"
    >
      <p className="font-medium">
        {entries.length === 1 ? 'One source' : `${entries.length} sources`} could not be
        searched
      </p>
      <ul className="mt-1 space-y-0.5">
        {entries.map(([connector, reason]) => (
          <li key={connector}>
            <span className="font-medium">{formatConnector(connector)}</span>: {reason}
          </li>
        ))}
      </ul>
      <p className="mt-1 text-amber-800">
        Everything below comes from the sources that did respond.
      </p>
    </div>
  )
}
