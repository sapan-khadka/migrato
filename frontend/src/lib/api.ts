export interface ColumnSchema {
  name: string
  type: string
  nullable: boolean
  null_count: number | null
  distinct_count: number | null
}

export interface ForeignKeySchema {
  columns: string[]
  referred_table: string
  referred_columns: string[]
}

export interface TableSchema {
  name: string
  row_count: number | null
  columns: ColumnSchema[]
  primary_key: string[]
  foreign_keys: ForeignKeySchema[]
  unique_constraints: string[][]
}

export interface DatabaseSchema {
  dialect: string
  table_count: number
  tables: TableSchema[]
}

export interface DiscoveryResponse {
  source: DatabaseSchema
  target: DatabaseSchema
  profiled: boolean
}

export interface ColumnCandidate {
  source_column: string
  score: number
  evidence: {
    name_similarity: number
    type_similarity: number
    primary_key_role_match: boolean
    foreign_key_role_match: boolean
  }
}

export interface ColumnMapping {
  target_column: string
  candidates: ColumnCandidate[]
  requires_review: boolean
}

export interface TableCandidate {
  source_table: string
  score: number
  columns: ColumnMapping[]
}

export interface TableMapping {
  target_table: string
  candidates: TableCandidate[]
  requires_review: boolean
}

export interface TraditionalPlanningResponse {
  planner: string
  score_kind: string
  approved: boolean
  mappings: TableMapping[]
}

async function request<T>(path: string, signal?: AbortSignal): Promise<T> {
  const response = await fetch(path, {
    signal,
    headers: { Accept: 'application/json' },
  })

  if (!response.ok) {
    throw new Error(`API request failed (${response.status})`)
  }

  return (await response.json()) as T
}

export const api = {
  schemas: (signal?: AbortSignal) =>
    request<DiscoveryResponse>('/api/schemas?profile=true', signal),
  traditional: (signal?: AbortSignal) =>
    request<TraditionalPlanningResponse>(
      '/api/planning/traditional?top_k=3',
      signal,
    ),
}
