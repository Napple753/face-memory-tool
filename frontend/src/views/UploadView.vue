<template>
  <div>
    <h1 class="text-h5 mb-4">Upload</h1>

    <v-file-input
      v-model="excelFile"
      label="Excel file (.xlsx)"
      accept=".xlsx"
      prepend-icon="mdi-file-excel"
      class="mb-2"
    />
    <v-file-input
      v-model="groupPhotoFile"
      label="Group photo"
      accept="image/*"
      prepend-icon="mdi-image"
      class="mb-2"
    />

    <v-alert v-if="error" type="error" class="mb-4" density="compact">{{ error }}</v-alert>

    <v-btn
      color="primary"
      :loading="loading"
      :disabled="!excelFile || !groupPhotoFile"
      @click="onContinue"
    >
      Continue
    </v-btn>

    <v-divider class="my-6" />

    <p class="text-body-2 mb-2">Already have a progress file from a previous session?</p>
    <v-file-input
      v-model="progressFile"
      label="Import progress JSON (optional)"
      accept="application/json"
      prepend-icon="mdi-file-restore"
      hide-details
      @update:model-value="onProgressFileSelected"
    />

    <v-dialog v-model="showOverwriteWarning" max-width="520" persistent>
      <v-card v-if="!excelMismatchReason">
        <v-card-title>Overwrite current progress?</v-card-title>
        <v-card-text>
          <p class="mb-3">
            Importing this file will replace any progress currently in this browser (uploaded
            Excel data, annotations, and boxes) and skip straight to annotation. This can't be
            undone.
          </p>
          <v-alert v-if="excelFile" type="info" density="compact">
            The selected Excel file ({{ excelFile.name }}) will be used too, so "Download Excel"
            works after resuming. Edits made in it (e.g. fixed names) are applied as long as the
            number of members still matches.
          </v-alert>
          <v-alert v-else type="info" density="compact">
            No Excel file selected -- "Download Excel" won't be available. To enable it, cancel,
            select the Excel file above, then import the progress file again.
          </v-alert>
        </v-card-text>
        <v-card-actions>
          <v-spacer />
          <v-btn :disabled="importing" @click="cancelImport">Cancel</v-btn>
          <v-btn color="primary" :loading="importing" @click="confirmImport">Import</v-btn>
        </v-card-actions>
      </v-card>
      <v-card v-else>
        <v-card-title>Excel file doesn't match</v-card-title>
        <v-card-text>
          <p class="mb-3">{{ excelMismatchReason }}</p>
          <p>
            You can still resume without the Excel file -- everything else is restored, but
            "Download Excel" won't be available.
          </p>
        </v-card-text>
        <v-card-actions>
          <v-spacer />
          <v-btn :disabled="importing" @click="cancelImport">Cancel</v-btn>
          <v-btn color="primary" :loading="importing" @click="importWithoutExcel">
            Continue without Excel
          </v-btn>
        </v-card-actions>
      </v-card>
    </v-dialog>
  </div>
</template>

<script setup lang="ts">
import { ref } from 'vue'
import { useRouter } from 'vue-router'
import { deleteOriginalExcel, uploadExcel } from '../utils/api'
import { reconcileExcelRows } from '../utils/excel-reconcile'
import { parseProgressJson } from '../utils/progress-storage'
import { useAnnotationStore } from '../stores/annotationStore'
import type { ExcelParseResult, ProgressExport } from '../types'

const router = useRouter()
const store = useAnnotationStore()

const excelFile = ref<File | null>(null)
const groupPhotoFile = ref<File | null>(null)
const loading = ref(false)
const error = ref('')

const progressFile = ref<File | null>(null)
const showOverwriteWarning = ref(false)
const importing = ref(false)
const excelMismatchReason = ref('')
let pendingImport: ProgressExport | null = null

async function onProgressFileSelected(file: File[] | File | null) {
  const picked = Array.isArray(file) ? file[0] : file
  if (!picked) return
  try {
    pendingImport = parseProgressJson(await picked.text())
    showOverwriteWarning.value = true
  } catch (e) {
    error.value = e instanceof Error ? e.message : 'Could not read progress file'
    progressFile.value = null
  }
}

function cancelImport() {
  showOverwriteWarning.value = false
  excelMismatchReason.value = ''
  pendingImport = null
  progressFile.value = null
}

function finishImport() {
  showOverwriteWarning.value = false
  excelMismatchReason.value = ''
  pendingImport = null
  router.push('/annotate')
}

async function importWithoutExcel() {
  if (!pendingImport) return
  importing.value = true
  try {
    // uploadExcel() also stored the file server-side; drop it (or a leftover
    // from an earlier session) so a reload doesn't restore a mismatched file.
    await deleteOriginalExcel()
    store.restoreState(pendingImport)
    finishImport()
  } finally {
    importing.value = false
  }
}

async function confirmImport() {
  if (!pendingImport) return
  const file = excelFile.value
  if (!file) {
    await importWithoutExcel()
    return
  }
  importing.value = true
  try {
    let parsed: ExcelParseResult
    try {
      parsed = await uploadExcel(file)
    } catch (e) {
      excelMismatchReason.value = `Could not read the Excel file: ${e instanceof Error ? e.message : 'upload failed'}`
      return
    }
    const result = reconcileExcelRows(pendingImport, parsed)
    if (!result.ok) {
      excelMismatchReason.value = result.reason
      return
    }
    store.restoreState(pendingImport)
    store.rebindExcel(result.rows, parsed, file)
    finishImport()
  } finally {
    importing.value = false
  }
}

function readAsDataUrl(file: File): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader()
    reader.onload = () => resolve(reader.result as string)
    reader.onerror = () => reject(reader.error)
    reader.readAsDataURL(file)
  })
}

async function onContinue() {
  if (!excelFile.value || !groupPhotoFile.value) return
  loading.value = true
  error.value = ''
  try {
    const [parsed, photoDataUrl] = await Promise.all([
      uploadExcel(excelFile.value),
      readAsDataUrl(groupPhotoFile.value),
    ])
    store.setExcelData(
      parsed.columns,
      parsed.rows,
      parsed.photoMatches,
      parsed.usedSheets,
      parsed.unusedSheets,
    )
    store.setOriginalExcelFile(excelFile.value)
    store.setGroupPhoto(photoDataUrl)
    router.push('/mapping')
  } catch (e) {
    error.value = e instanceof Error ? e.message : 'Upload failed'
  } finally {
    loading.value = false
  }
}
</script>
