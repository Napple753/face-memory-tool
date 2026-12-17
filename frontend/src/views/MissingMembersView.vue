<template>
  <div>
    <h1 class="text-h5 mb-4">Missing members</h1>

    <v-alert v-if="!store.groupPhotoDataUrl" type="warning" density="compact">
      No group photo loaded. Go back and upload one first.
    </v-alert>

    <template v-else>
      <v-alert v-if="error" type="error" density="compact" class="mb-4">{{ error }}</v-alert>

      <v-alert v-if="missingMembers.length === 0" type="success" density="compact" class="mb-4">
        Everyone was found in the group photo -- no bottom grid needed.
      </v-alert>

      <template v-else>
        <p class="text-body-2 mb-2">
          These members weren't matched to a face in the group photo. Upload a photo for
          anyone missing one below -- everyone else falls back to a placeholder.
        </p>
        <v-row>
          <v-col v-for="member in missingMembers" :key="member.id" cols="12" sm="6" md="4" lg="3">
            <v-card>
              <v-img v-if="photoFor(member)" :src="photoFor(member)" height="120" cover />
              <div
                v-else
                class="d-flex align-center justify-center bg-grey-lighten-2"
                style="height: 120px"
              >
                <v-icon icon="mdi-account-question" size="40" />
              </div>
              <v-card-title class="text-body-1">{{ member.name || '(no name)' }}</v-card-title>
              <v-card-subtitle>{{ member.division }}</v-card-subtitle>
              <div v-if="photoFor(member)" class="d-flex align-center px-4 pt-2">
                <v-btn
                  size="small"
                  variant="tonal"
                  prepend-icon="mdi-crop"
                  @click="openCropEditor(member)"
                >
                  Adjust crop
                </v-btn>
                <v-chip v-if="store.missingPhotoCrops[member.id]" size="small" class="ml-2">
                  Manual crop
                </v-chip>
              </div>
              <v-card-actions>
                <v-file-input
                  density="compact"
                  variant="underlined"
                  accept="image/*"
                  label="Upload photo"
                  hide-details
                  @update:model-value="(files: File[] | File | null) => onUploadPhoto(member.id, files)"
                />
              </v-card-actions>
            </v-card>
          </v-col>
        </v-row>

        <MissingPhotoCropDialog
          v-if="cropTarget"
          v-model="cropDialogOpen"
          :photo-url="photoFor(cropTarget) ?? ''"
          :member-name="cropTarget.name"
          :aspect="cropAspect"
          :initial-crop="cropInitial"
          :is-manual="!!store.missingPhotoCrops[cropTarget.id]"
          @apply="onApplyCrop"
          @reset="onResetCrop"
        />

        <v-text-field
          v-model.number="rows"
          type="number"
          min="1"
          label="Grid rows"
          :placeholder="compositeResult?.rows ? `auto (${compositeResult.rows})` : 'auto'"
          persistent-placeholder
          clearable
          style="max-width: 180px"
          class="mt-4"
          hint="Leave blank to fill each row across the photo"
          persistent-hint
        />
      </template>

      <v-btn class="mt-4" :loading="generating" @click="regenerate">
        {{ compositeResult ? 'Regenerate preview' : 'Generate preview' }}
      </v-btn>

      <template v-if="compositeResult">
        <h2 class="text-h6 mt-6 mb-2">Preview</h2>
        <img
          :src="compositeResult.compositeImageDataUrl"
          style="max-width: 100%; border: 1px solid #ccc"
        />

        <div class="mt-4">
          <v-btn color="primary" @click="finalize">Finalize and continue</v-btn>
        </div>
      </template>
    </template>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { useAnnotationStore } from '../stores/annotationStore'
import { composite } from '../utils/api'
import MissingPhotoCropDialog from '../components/MissingPhotoCropDialog.vue'
import type { CompositeResult, CropBox, Member } from '../types'

const router = useRouter()
const store = useAnnotationStore()

const missingMembers = computed(() => store.missingMembers)
const rows = ref<number | null>(null)
const generating = ref(false)
const error = ref('')
const compositeResult = ref<CompositeResult | null>(null)

function photoFor(member: Member): string | undefined {
  return store.missingPhotoOverrides[member.id] ?? member.photoDataUrl
}

function readAsDataUrl(file: File): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader()
    reader.onload = () => resolve(reader.result as string)
    reader.onerror = () => reject(reader.error)
    reader.readAsDataURL(file)
  })
}

async function onUploadPhoto(memberId: string, files: File[] | File | null) {
  const file = Array.isArray(files) ? files[0] : files
  if (!file) return
  store.setMissingPhotoOverride(memberId, await readAsDataUrl(file))
}

// Target grid thumbnail size: match the average size of the in-photo face
// boxes, so the bottom grid looks visually consistent with the annotated faces.
function averageInPhotoBoxSize(): { thumbWidth: number; thumbHeight: number } | null {
  const inPhoto = store.boxes.filter((box) => box.location === 'in-photo')
  if (!inPhoto.length) return null
  const w = inPhoto.reduce((sum, box) => sum + box.w, 0) / inPhoto.length
  const h = inPhoto.reduce((sum, box) => sum + box.h, 0) / inPhoto.length
  return { thumbWidth: Math.round(w), thumbHeight: Math.round(h) }
}

// Only a row count the user actually typed is sent. The automatic layout
// (blank) fills each row across the photo's width before wrapping; echoing
// its row count back into this field used to make the next regenerate treat
// it as a request, which balances rows instead (20 members: 14 + 6 became
// 10 + 10, leaving the right side empty).
function requestedRows(): number | null {
  const value = rows.value
  return typeof value === 'number' && Number.isFinite(value) && value >= 1 ? Math.floor(value) : null
}

// Which photo each member had when compositeResult was generated, so a
// grid box's photoCrop is only reused for the crop editor while it still
// refers to the same photo (not one uploaded since).
let compositePhotos: Record<string, string | undefined> = {}

async function regenerate() {
  if (!store.groupPhotoDataUrl) return
  generating.value = true
  error.value = ''
  try {
    const photos = Object.fromEntries(missingMembers.value.map((m) => [m.id, photoFor(m)]))
    const result = await composite({
      groupPhotoDataUrl: store.groupPhotoDataUrl,
      missingMembers: missingMembers.value.map((m) => ({
        id: m.id,
        name: m.name,
        photoDataUrl: photos[m.id],
        cropBox: photos[m.id] ? store.missingPhotoCrops[m.id] : undefined,
      })),
      rows: requestedRows(),
      ...averageInPhotoBoxSize(),
    })
    compositePhotos = photos
    compositeResult.value = result
  } catch (e) {
    error.value = e instanceof Error ? e.message : 'Could not build preview'
  } finally {
    generating.value = false
  }
}

// ---------- Manual crop editor ----------
const cropTarget = ref<Member | null>(null)
const cropDialogOpen = ref(false)

function gridBoxFor(memberId: string) {
  return compositeResult.value?.gridBoxes.find((box) => box.memberId === memberId)
}

// The editor's frame keeps the grid cell's shape: taken from the last
// preview when there is one, else from the same in-photo box size the
// backend will size cells from (DEFAULT_THUMB_SIZE in image_compositor.py
// when there are no in-photo boxes).
const cropAspect = computed(() => {
  const box = cropTarget.value && gridBoxFor(cropTarget.value.id)
  if (box && box.w > 0 && box.h > 0) return box.w / box.h
  const size = averageInPhotoBoxSize()
  if (size && size.thumbWidth > 0 && size.thumbHeight > 0) return size.thumbWidth / size.thumbHeight
  return 120 / 150
})

const cropInitial = computed((): CropBox | null => {
  const member = cropTarget.value
  if (!member) return null
  const manual = store.missingPhotoCrops[member.id]
  if (manual) return manual
  const box = gridBoxFor(member.id)
  if (box?.photoCrop && compositePhotos[member.id] === photoFor(member)) return box.photoCrop
  return null
})

function openCropEditor(member: Member) {
  cropTarget.value = member
  cropDialogOpen.value = true
}

function onApplyCrop(crop: CropBox) {
  if (!cropTarget.value) return
  store.setMissingPhotoCrop(cropTarget.value.id, crop)
  cropDialogOpen.value = false
  regenerate()
}

function onResetCrop() {
  if (!cropTarget.value) return
  store.setMissingPhotoCrop(cropTarget.value.id, null)
  cropDialogOpen.value = false
  regenerate()
}

function finalize() {
  if (compositeResult.value) store.applyComposite(compositeResult.value)
  router.push('/export')
}

onMounted(() => {
  if (store.groupPhotoDataUrl) regenerate()
})
</script>
