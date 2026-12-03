// Re-binds a freshly parsed Excel file to the rows saved in a progress JSON.
//
// Member/box ids are ExcelRow ids, and a fresh parse mints new ones, so rows
// are paired up by position (all used sheets, in parse order) and each new
// row inherits the saved row's id. The file may have been edited (e.g. a name
// fixed) -- that's fine as long as the row count and the mapped columns still
// line up; otherwise the caller resumes without the Excel file.

import type { ExcelParseResult, ExcelRow, ProgressExport } from '../types'

export type ReconcileResult = { ok: true; rows: ExcelRow[] } | { ok: false; reason: string }

function mappedColumns(saved: ProgressExport): string[] {
  const mapping = saved.columnMapping
  if (!mapping) return []
  const columns = [mapping.nameColumn, mapping.divisionColumn]
  if (mapping.photoColumn) columns.push(mapping.photoColumn)
  for (const match of mapping.answerTemplate.matchAll(/\{\{(.+?)\}\}/g)) {
    columns.push(match[1].trim())
  }
  return [...new Set(columns.filter(Boolean))]
}

export function reconcileExcelRows(saved: ProgressExport, parsed: ExcelParseResult): ReconcileResult {
  const savedRows = saved.excelRows ?? []
  if (savedRows.length === 0) {
    return { ok: false, reason: 'The progress file has no saved Excel rows to match against.' }
  }
  if (parsed.rows.length !== savedRows.length) {
    return {
      ok: false,
      reason: `The Excel file has ${parsed.rows.length} member row(s), but the progress file has ${savedRows.length}.`,
    }
  }
  const missing = mappedColumns(saved).filter((col) => !parsed.columns.includes(col))
  if (missing.length) {
    return {
      ok: false,
      reason: `The Excel file is missing column(s) used by the saved column mapping: ${missing.map((c) => `"${c}"`).join(', ')}.`,
    }
  }
  return {
    ok: true,
    rows: parsed.rows.map((row, i) => ({ ...row, id: savedRows[i].id })),
  }
}
