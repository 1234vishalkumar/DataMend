export interface User {
  id: string
  email: string
  full_name: string
  role: string
  workspace_id?: string
}

export interface Dataset {
  id: string
  name: string
  description: string
  tags: string[]
  project_name: string
  source_type: string
  source_filename: string
  file_format: string
  file_size_bytes: number
  current_version: number
  max_version: number
  row_count: number
  column_count: number
  status: string
  quality_score: number | null
  quality_status: string
  is_demo: boolean
  classification: string
  created_at: string | null
  updated_at: string | null
  columns?: DatasetColumn[]
}

export interface DatasetColumn {
  id?: string
  name: string
  position?: number
  inferred_type: string
  description?: string
  is_pii?: boolean
  pii_type?: string | null
  classification?: string
  null_pct?: number
  distinct_count?: number
}

export interface NotificationItem {
  id: string
  title: string
  message: string
  level: string
  is_read: boolean
  link?: string | null
  created_at?: string | null
}
