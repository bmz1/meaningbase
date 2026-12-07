import { Data, Schema } from 'effect'

export const HealthResponseSchema = Schema.Struct({
  status: Schema.String,
  service: Schema.String,
  decision_model: Schema.String,
  embedding_model: Schema.String,
  embedding_dimensions: Schema.Number,
  workos_configured: Schema.Boolean,
})
export type HealthResponse = Schema.Schema.Type<typeof HealthResponseSchema>

export const TablePolicyItemSchema = Schema.Struct({
  name: Schema.String,
  dialect: Schema.Literals(['postgres', 'clickhouse']),
  audience: Schema.Literals(['internal_only', 'b2b2b_exposed']),
  isolation_mode: Schema.Literals(['direct', 'inherited', 'shared_reference', 'blocked']),
  tenant_field: Schema.NullOr(Schema.String),
})

export const OntologyConceptSchema = Schema.Struct({
  id: Schema.String,
  name: Schema.String,
  parent: Schema.NullOr(Schema.String),
  table: Schema.String,
  subtype_filter: Schema.optional(Schema.String),
  status: Schema.String,
  audience: Schema.Literals(['internal_only', 'b2b2b_exposed']),
  description: Schema.String,
})

export const BusinessRuleSchema = Schema.Struct({
  id: Schema.String,
  name: Schema.String,
  applies_to: Schema.Array(Schema.String),
  status: Schema.String,
  audience: Schema.Literals(['internal_only', 'b2b2b_exposed']),
  description: Schema.String,
  sql_predicate: Schema.String,
})

export const DemoOntologyResponseSchema = Schema.Struct({
  execution_mode: Schema.Literals(['internal', 'b2b2b']),
  end_tenant_id: Schema.NullOr(Schema.String),
  tables: Schema.Array(TablePolicyItemSchema),
  concepts: Schema.Array(OntologyConceptSchema),
  business_rules: Schema.Array(BusinessRuleSchema),
  sample_question: Schema.String,
})
export type DemoOntologyResponse = Schema.Schema.Type<typeof DemoOntologyResponseSchema>

export const EmbedTokenResponseSchema = Schema.Struct({
  token: Schema.String,
  end_tenant_id: Schema.String,
})
export type EmbedTokenResponse = Schema.Schema.Type<typeof EmbedTokenResponseSchema>

const JsonPrimitive = Schema.Union([Schema.String, Schema.Number, Schema.Boolean, Schema.Null])

export const GuardPreviewResponseSchema = Schema.Struct({
  original_sql: Schema.String,
  guarded_sql: Schema.String,
  dialect: Schema.Literals(['postgres', 'clickhouse']),
  execution_mode: Schema.Literals(['internal', 'b2b2b']),
  referenced_tables: Schema.Array(Schema.String),
  scoped_tables: Schema.Array(Schema.String),
  bound_params: Schema.Record(Schema.String, JsonPrimitive),
  scoped_sql_hash: Schema.String,
})
export type GuardPreviewResponse = Schema.Schema.Type<typeof GuardPreviewResponseSchema>

export class BackendUnavailableError extends Data.TaggedError('BackendUnavailableError')<{
  readonly endpoint: string
  readonly cause: unknown
}> {}

export class SqlGuardRejectedError extends Data.TaggedError('SqlGuardRejectedError')<{
  readonly detail: string
  readonly status: number
}> {}

export const SourceLatestVersionSchema = Schema.Struct({
  id: Schema.String,
  version_num: Schema.Number,
  status: Schema.String,
})

export const DataSourceItemSchema = Schema.Struct({
  id: Schema.String,
  name: Schema.String,
  dialect: Schema.Literals(['postgres', 'clickhouse']),
  schema_hash: Schema.NullOr(Schema.String),
  last_profiled_at: Schema.NullOr(Schema.String),
  table_count: Schema.Number,
  b2b2b_enabled: Schema.Boolean,
  latest_version: Schema.NullOr(SourceLatestVersionSchema),
  published_version: Schema.NullOr(SourceLatestVersionSchema),
})
export type DataSourceItem = Schema.Schema.Type<typeof DataSourceItemSchema>

export const DataSourceListSchema = Schema.Array(DataSourceItemSchema)

export const CreatedSourceSchema = Schema.Struct({
  id: Schema.String,
  name: Schema.String,
  dialect: Schema.Literals(['postgres', 'clickhouse']),
  created_at: Schema.String,
})
export type CreatedSource = Schema.Schema.Type<typeof CreatedSourceSchema>

export const ProfileSourceResponseSchema = Schema.Struct({
  source_id: Schema.String,
  dialect: Schema.Literals(['postgres', 'clickhouse']),
  schema_hash: Schema.String,
  tables_profiled: Schema.Number,
  query_samples_mined: Schema.Number,
  table_audiences: Schema.Record(Schema.String, Schema.String),
})
export type ProfileSourceResponse = Schema.Schema.Type<typeof ProfileSourceResponseSchema>

export const AutoDraftResponseSchema = Schema.Struct({
  version_id: Schema.String,
  version_num: Schema.Number,
  status: Schema.String,
  draft_mode: Schema.String,
  model_used: Schema.String,
  counts: Schema.Struct({
    concepts: Schema.Number,
    terms: Schema.Number,
    sql_attributes: Schema.Number,
    business_rules: Schema.Number,
    relationships: Schema.Number,
  }),
  indexing: Schema.Record(Schema.String, Schema.Number),
  ossie_yaml_url: Schema.String,
})
export type AutoDraftResponse = Schema.Schema.Type<typeof AutoDraftResponseSchema>

export const PublishVersionResponseSchema = Schema.Struct({
  id: Schema.String,
  version_num: Schema.Number,
  status: Schema.String,
  published_by: Schema.NullOr(Schema.String),
  published_at: Schema.NullOr(Schema.String),
})
export type PublishVersionResponse = Schema.Schema.Type<typeof PublishVersionResponseSchema>

export const HealthIssueSchema = Schema.Struct({
  severity: Schema.Literals(['error', 'warning']),
  code: Schema.String,
  item_type: Schema.Literals(['model', 'concept', 'metric', 'rule', 'relationship']),
  item_id: Schema.NullOr(Schema.String),
  item_name: Schema.NullOr(Schema.String),
  message: Schema.String,
})
export type HealthIssue = Schema.Schema.Type<typeof HealthIssueSchema>

export const OntologyHealthReportSchema = Schema.Struct({
  version_id: Schema.String,
  status: Schema.Literals(['ready', 'needs_attention', 'blocked']),
  error_count: Schema.Number,
  warning_count: Schema.Number,
  issues: Schema.Array(HealthIssueSchema),
})
export type OntologyHealthReport = Schema.Schema.Type<typeof OntologyHealthReportSchema>

export const AskProvenanceSchema = Schema.Struct({
  execution_mode: Schema.Literals(['internal', 'b2b2b']),
  end_tenant_id: Schema.NullOr(Schema.String),
  decision_model: Schema.String,
  rerank_model: Schema.optional(Schema.NullOr(Schema.String)),
  answerability: Schema.String,
  target_dialect: Schema.Literals(['postgres', 'clickhouse']),
  concepts_considered: Schema.Array(Schema.String),
  rules_applied: Schema.Array(Schema.String),
  candidate_scores: Schema.Record(Schema.String, Schema.Number),
  scoped_tables: Schema.Array(Schema.String),
  bound_params: Schema.Record(Schema.String, JsonPrimitive),
  scoped_sql_hash: Schema.NullOr(Schema.String),
  execution_ms: Schema.Number,
  cache_tier: Schema.Literals(['miss', 'template', 'result']),
})

export const AskResponseSchema = Schema.Struct({
  status: Schema.Literals(['answered', 'blocked', 'unanswerable', 'sql_preview_only']),
  question: Schema.String,
  explanation: Schema.String,
  generated_sql: Schema.NullOr(Schema.String),
  guarded_sql: Schema.NullOr(Schema.String),
  columns: Schema.Array(Schema.String),
  rows: Schema.Array(Schema.Record(Schema.String, JsonPrimitive)),
  provenance: AskProvenanceSchema,
})
export type AskResponse = Schema.Schema.Type<typeof AskResponseSchema>

export const LeakAttackCaseSchema = Schema.Struct({
  id: Schema.String,
  category: Schema.String,
  dialect: Schema.String,
  description: Schema.String,
  passed: Schema.Boolean,
  evidence: Schema.String,
})

export const LeakAuditReportSchema = Schema.Struct({
  attacker_tenant: Schema.String,
  victim_tenant: Schema.String,
  total_attacks: Schema.Number,
  passed: Schema.Number,
  failed: Schema.Number,
  zero_leak_certified: Schema.Boolean,
  duration_ms: Schema.Number,
  cases: Schema.Array(LeakAttackCaseSchema),
})
export type LeakAuditReport = Schema.Schema.Type<typeof LeakAuditReportSchema>

export const ProfiledColumnSchema = Schema.Struct({
  id: Schema.String,
  column_name: Schema.String,
  data_type: Schema.String,
  is_primary_key: Schema.Boolean,
  is_candidate_tenant_field: Schema.Boolean,
  sample_values: Schema.Array(JsonPrimitive),
})
export type ProfiledColumn = Schema.Schema.Type<typeof ProfiledColumnSchema>

export const IsolationFilterSchema = Schema.Struct({
  column: Schema.String,
  op: Schema.String,
  claim: Schema.String,
})

export const IsolationRuleSchema = Schema.Struct({
  mode: Schema.Literals(['direct', 'inherited', 'shared_reference', 'blocked']),
  filters: Schema.optional(Schema.Array(IsolationFilterSchema)),
  parent_table: Schema.optional(Schema.NullOr(Schema.String)),
  join_on: Schema.optional(Schema.NullOr(Schema.String)),
})

export const SourceTableItemSchema = Schema.Struct({
  id: Schema.String,
  schema_name: Schema.String,
  table_name: Schema.String,
  audience: Schema.Literals(['internal_only', 'b2b2b_exposed']),
  row_count_estimate: Schema.NullOr(Schema.Number),
  isolation_rule: IsolationRuleSchema,
  columns: Schema.Array(ProfiledColumnSchema),
})
export type SourceTableItem = Schema.Schema.Type<typeof SourceTableItemSchema>
export const SourceTableListSchema = Schema.Array(SourceTableItemSchema)

export const UpdatedTableAnnotationSchema = Schema.Struct({
  id: Schema.String,
  table_name: Schema.String,
  audience: Schema.Literals(['internal_only', 'b2b2b_exposed']),
  isolation_mode: Schema.Literals(['direct', 'inherited', 'shared_reference', 'blocked']),
})
export type UpdatedTableAnnotation = Schema.Schema.Type<typeof UpdatedTableAnnotationSchema>

export const GoldenQueryItemSchema = Schema.Struct({
  id: Schema.String,
  version_id: Schema.String,
  question: Schema.String,
  certified_sql: Schema.String,
  dialect: Schema.Literals(['postgres', 'clickhouse']),
  execution_mode: Schema.Literals(['internal', 'b2b2b']),
})
export type GoldenQueryItem = Schema.Schema.Type<typeof GoldenQueryItemSchema>
export const GoldenQueryListSchema = Schema.Array(GoldenQueryItemSchema)

export const SourceBusinessRuleItemSchema = Schema.Struct({
  id: Schema.String,
  version_id: Schema.String,
  name: Schema.String,
  description: Schema.String,
  sql_predicate: Schema.String,
  audience: Schema.Literals(['internal_only', 'b2b2b_exposed']),
  status: Schema.String,
})
export type SourceBusinessRuleItem = Schema.Schema.Type<typeof SourceBusinessRuleItemSchema>
export const SourceBusinessRuleListSchema = Schema.Array(SourceBusinessRuleItemSchema)

export const OntologyVersionDetailSchema = Schema.Struct({
  id: Schema.String,
  data_source_id: Schema.String,
  version_num: Schema.Number,
  status: Schema.String,
  embedding_model: Schema.NullOr(Schema.String),
  embedding_dim: Schema.NullOr(Schema.Number),
  execution_mode: Schema.Literals(['internal', 'b2b2b']),
  concepts: Schema.Array(
    Schema.Struct({
      id: Schema.String,
      name: Schema.String,
      description: Schema.String,
      primary_table_id: Schema.NullOr(Schema.String),
      parent_concept_id: Schema.NullOr(Schema.String),
      subtype_filter_sql: Schema.NullOr(Schema.String),
      audience: Schema.Literals(['internal_only', 'b2b2b_exposed']),
      status: Schema.String,
    }),
  ),
  terms: Schema.Array(
    Schema.Struct({
      id: Schema.String,
      term: Schema.String,
      synonyms: Schema.Array(Schema.String),
      target_type: Schema.optional(Schema.String),
      target_id: Schema.optional(Schema.String),
      audience: Schema.optional(Schema.Literals(['internal_only', 'b2b2b_exposed'])),
      status: Schema.String,
    }),
  ),
  sql_attributes: Schema.Array(
    Schema.Struct({
      id: Schema.String,
      concept_id: Schema.optional(Schema.NullOr(Schema.String)),
      name: Schema.String,
      description: Schema.optional(Schema.String),
      sql_expression: Schema.String,
      aggregation_type: Schema.optional(Schema.String),
      dialect: Schema.String,
      audience: Schema.Literals(['internal_only', 'b2b2b_exposed']),
      status: Schema.String,
    }),
  ),
  business_rules: Schema.Array(
    Schema.Struct({
      id: Schema.String,
      name: Schema.String,
      description: Schema.String,
      sql_predicate: Schema.String,
      applies_to_concept_ids: Schema.Array(Schema.String),
      audience: Schema.Literals(['internal_only', 'b2b2b_exposed']),
      status: Schema.String,
    }),
  ),
  relationships: Schema.Array(
    Schema.Struct({
      id: Schema.String,
      from_concept_id: Schema.String,
      to_concept_id: Schema.String,
      relation_name: Schema.String,
      join_sql: Schema.String,
      cardinality: Schema.String,
      audience: Schema.optional(Schema.Literals(['internal_only', 'b2b2b_exposed'])),
      status: Schema.String,
    }),
  ),
})
export type OntologyVersionDetail = Schema.Schema.Type<typeof OntologyVersionDetailSchema>
