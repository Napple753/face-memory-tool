// Shared TypeScript interfaces.

export interface Member {
  id: string // hidden internal ID
  name: string
  division: string
  answerText: string // combined columns, separator/line-break applied
  photoDataUrl?: string
}

export interface FaceBox {
  id: string
  memberId: string | null
  x: number
  y: number
  w: number
  h: number
  location: 'in-photo' | 'bottom-grid' | 'placeholder'
  // Which photo represents this member in exports: a crop of the group
  // photo at this box (default), or their Excel-sourced photo untouched.
  // Only meaningful for 'in-photo' boxes -- grid/placeholder members are
  // already their Excel photo, with no crop alternative to choose from.
  photoSource?: 'cropped' | 'excel'
}

export interface DetectedBox {
  x: number
  y: number
  w: number
  h: number
}

export interface ColumnMapping {
  nameColumn: string
  divisionColumn: string
  photoColumn?: string
  // e.g. "{{name}}¥n{{nickname}}" -- {{column}} pulls a cell's value, ¥n is a line break.
  answerTemplate: string
}

export interface ProgressExport {
  formatVersion: number // increment on every breaking change to this shape
  columnMapping: ColumnMapping | null
  members: Member[]
  boxes: FaceBox[]
  groupPhotoDataUrl: string
  missingPhotoOverrides: Record<string, string>
  // Optional: older saves don't have it (no manual crops = all automatic).
  missingPhotoCrops?: Record<string, CropBox>
  finalCompositeImageDataUrl: string
  finalCompositeWidth: number
  finalCompositeHeight: number
  // Needed to re-locate each member's cell in the original workbook for the
  // Excel export step -- member/box ids are ExcelRow ids, so this must be
  // restored verbatim rather than re-derived from a fresh parse (which would
  // mint new row ids and break that link).
  excelColumns: string[]
  excelRows: ExcelRow[]
}

// Raw import data from the Excel upload step, before column mapping is applied.
// sheetName/sheetRowIndex identify this row's exact cell in the original
// uploaded file, so the export step can splice a replacement photo in
// without rebuilding the workbook -- see excel_parser.py's parse_excel().
export interface ExcelRow {
  id: string
  cells: Record<string, string | number | null>
  sheetName: string
  sheetRowIndex: number
}

export interface ExcelParseResult {
  columns: string[]
  rows: ExcelRow[]
  photoMatches: Record<string, string | null> // row id -> photo data URL
  usedSheets: string[] // sheets whose header matched the active sheet's, merged into rows
  unusedSheets: string[] // sheets skipped because their header didn't match
}

// A region of a missing member's own photo, in that photo's pixels.
export interface CropBox {
  x: number
  y: number
  w: number
  h: number
}

export interface GridBox {
  memberId: string
  x: number
  y: number
  w: number
  h: number
  location: 'bottom-grid' | 'placeholder'
  // The region of the member's photo shown in this cell (manual or
  // automatic); null for placeholders.
  photoCrop: CropBox | null
}

export interface CompositeResult {
  compositeImageDataUrl: string
  imageWidth: number
  imageHeight: number
  rows: number
  gridBoxes: GridBox[]
}

export interface CompositeMemberInput {
  id: string
  name: string
  photoDataUrl?: string
  cropBox?: CropBox // manual crop; omitted = automatic (face detection)
}

export interface ExportMemberInput {
  id: string
  name: string
  division: string
  answerText: string
  x: number
  y: number
  w: number
  h: number
  location: FaceBox['location']
  // When true, the quiz shows photoDataUrl directly instead of cropping the
  // shared composite image. photoDataUrl is only sent in this case, to keep
  // the export small for everyone else.
  useExcelPhoto: boolean
  photoDataUrl?: string
}
