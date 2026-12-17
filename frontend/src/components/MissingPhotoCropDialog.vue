<template>
  <v-dialog :model-value="modelValue" max-width="760" @update:model-value="emit('update:modelValue', $event)">
    <v-card>
      <v-card-title>Adjust crop: {{ memberName || '(no name)' }}</v-card-title>
      <v-card-text>
        <p class="text-body-2 mb-3">
          Drag the frame to move it and use the slider to resize it. What's inside the frame is
          exactly what appears in the bottom grid.
        </p>
        <div class="editor-row">
          <div
            ref="wrapRef"
            class="photo-wrap"
            @pointerdown="onPointerDown"
            @pointermove="onPointerMove"
            @pointerup="onPointerUp"
            @pointercancel="onPointerUp"
          >
            <img ref="imgRef" :src="photoUrl" class="photo" draggable="false" @load="onImageLoad" />
            <div v-if="crop" class="crop-frame" :style="frameStyle" />
          </div>

          <div class="preview-col">
            <span class="text-caption">Preview</span>
            <div class="preview" :style="previewFrameStyle">
              <img v-if="crop" :src="photoUrl" class="preview-img" :style="previewImgStyle" />
            </div>
          </div>
        </div>

        <v-slider
          v-if="crop"
          :model-value="crop.w"
          :min="minWidth"
          :max="maxWidth"
          step="1"
          label="Size"
          hide-details
          class="mt-4"
          @update:model-value="onResize"
        />
      </v-card-text>
      <v-card-actions>
        <v-btn :disabled="!isManual" @click="emit('reset')">Reset to auto</v-btn>
        <v-spacer />
        <v-btn @click="emit('update:modelValue', false)">Cancel</v-btn>
        <v-btn color="primary" :disabled="!crop" @click="apply">Apply</v-btn>
      </v-card-actions>
    </v-card>
  </v-dialog>
</template>

<script setup lang="ts">
// Manual crop editor for a missing member's own photo, for when automatic
// face detection picked the wrong spot (or found no face). The frame keeps
// the bottom-grid cell's aspect ratio and stays inside the photo, so the
// crop it produces is exactly what the backend renders into the cell (see
// image_compositor.py's _cell_crop_around, which is a no-op for such a box).
import { computed, onUnmounted, ref, watch } from 'vue'
import type { CropBox } from '../types'

const props = defineProps<{
  modelValue: boolean
  photoUrl: string
  memberName: string
  aspect: number // cell width / height
  initialCrop: CropBox | null // where the frame starts: current manual or automatic crop
  isManual: boolean
}>()

const emit = defineEmits<{
  'update:modelValue': [open: boolean]
  apply: [crop: CropBox]
  reset: []
}>()

const PREVIEW_WIDTH = 160

const wrapRef = ref<HTMLDivElement | null>(null)
const imgRef = ref<HTMLImageElement | null>(null)
const naturalWidth = ref(0)
const naturalHeight = ref(0)
const renderedWidth = ref(0)
const crop = ref<CropBox | null>(null)

// The largest frame of the cell's shape that fits inside the photo.
const maxWidth = computed(() => Math.max(1, Math.min(naturalWidth.value, naturalHeight.value * props.aspect)))
const minWidth = computed(() => Math.max(1, Math.min(16, maxWidth.value)))

function clampToPhoto(box: CropBox): CropBox {
  const w = Math.min(Math.max(box.w, minWidth.value), maxWidth.value)
  const h = w / props.aspect
  const cx = box.x + box.w / 2
  const cy = box.y + box.h / 2
  return {
    x: Math.min(Math.max(cx - w / 2, 0), naturalWidth.value - w),
    y: Math.min(Math.max(cy - h / 2, 0), naturalHeight.value - h),
    w,
    h,
  }
}

function resetFrame() {
  if (!naturalWidth.value || !naturalHeight.value) return
  // The initial crop may be a different shape (cells changed since) or
  // reach past the photo's edge (automatic crops can); normalize it the
  // same way the backend would, around the same center.
  const start = props.initialCrop
  if (start && start.w > 0 && start.h > 0) {
    crop.value = clampToPhoto({ ...start, w: Math.max(start.w, start.h * props.aspect) })
  } else {
    const w = maxWidth.value
    crop.value = clampToPhoto({ x: 0, y: 0, w, h: w / props.aspect })
  }
}

function onImageLoad(event: Event) {
  const img = event.target as HTMLImageElement
  naturalWidth.value = img.naturalWidth
  naturalHeight.value = img.naturalHeight
  renderedWidth.value = img.clientWidth
  resizeObserver.observe(img)
  resetFrame()
}

// Tracked with a ResizeObserver rather than read once on load: the dialog
// may still be animating open (or the window resized) when the image loads.
// Observed from onImageLoad: v-dialog only mounts its content on first open,
// so the <img> doesn't exist yet when this component mounts.
const resizeObserver = new ResizeObserver(() => {
  if (imgRef.value) renderedWidth.value = imgRef.value.clientWidth
})
onUnmounted(() => resizeObserver.disconnect())

// Re-seed the frame each time the dialog opens: its content stays mounted
// between openings, so for the same photo @load won't fire again. (Only on
// open -- re-seeding on every initialCrop change could reset a frame the
// user is in the middle of moving.)
watch(
  () => props.modelValue,
  (open) => {
    if (open) resetFrame()
  },
)

const scale = computed(() => (naturalWidth.value ? renderedWidth.value / naturalWidth.value : 1))

const frameStyle = computed(() => {
  if (!crop.value) return {}
  const s = scale.value
  return {
    left: `${crop.value.x * s}px`,
    top: `${crop.value.y * s}px`,
    width: `${crop.value.w * s}px`,
    height: `${crop.value.h * s}px`,
  }
})

const previewFrameStyle = computed(() => ({
  width: `${PREVIEW_WIDTH}px`,
  height: `${PREVIEW_WIDTH / props.aspect}px`,
}))

const previewImgStyle = computed(() => {
  if (!crop.value) return {}
  const s = PREVIEW_WIDTH / crop.value.w
  return {
    width: `${naturalWidth.value * s}px`,
    height: `${naturalHeight.value * s}px`,
    left: `${-crop.value.x * s}px`,
    top: `${-crop.value.y * s}px`,
  }
})

let dragPointerStart: { x: number; y: number } | null = null
let dragCropStart: CropBox | null = null

function onPointerDown(event: PointerEvent) {
  if (!crop.value || !wrapRef.value) return
  // Grab anywhere on the photo, not just inside the frame: with a small
  // frame on a big photo that's far easier to hit.
  wrapRef.value.setPointerCapture(event.pointerId)
  dragPointerStart = { x: event.clientX, y: event.clientY }
  dragCropStart = { ...crop.value }
  // When grabbing outside the frame, jump it to center on the pointer first.
  const rect = wrapRef.value.getBoundingClientRect()
  const px = (event.clientX - rect.left) / scale.value
  const py = (event.clientY - rect.top) / scale.value
  const c = crop.value
  if (px < c.x || px > c.x + c.w || py < c.y || py > c.y + c.h) {
    crop.value = clampToPhoto({ ...c, x: px - c.w / 2, y: py - c.h / 2 })
    dragCropStart = { ...crop.value }
  }
}

function onPointerMove(event: PointerEvent) {
  if (!dragPointerStart || !dragCropStart) return
  const dx = (event.clientX - dragPointerStart.x) / scale.value
  const dy = (event.clientY - dragPointerStart.y) / scale.value
  crop.value = clampToPhoto({ ...dragCropStart, x: dragCropStart.x + dx, y: dragCropStart.y + dy })
}

function onPointerUp() {
  dragPointerStart = null
  dragCropStart = null
}

function onResize(width: number) {
  if (!crop.value) return
  // Keep the frame's center where it is while it grows or shrinks.
  const c = crop.value
  crop.value = clampToPhoto({
    x: c.x + c.w / 2 - width / 2,
    y: c.y + c.h / 2 - width / props.aspect / 2,
    w: width,
    h: width / props.aspect,
  })
}

function apply() {
  if (!crop.value) return
  const c = crop.value
  emit('apply', {
    x: Math.round(c.x * 10) / 10,
    y: Math.round(c.y * 10) / 10,
    w: Math.round(c.w * 10) / 10,
    h: Math.round(c.h * 10) / 10,
  })
}
</script>

<style scoped>
.editor-row {
  display: flex;
  flex-wrap: wrap;
  gap: 16px;
  align-items: flex-start;
}
.photo-wrap {
  position: relative;
  overflow: hidden;
  user-select: none;
  touch-action: none;
  cursor: move;
  line-height: 0;
}
.photo {
  display: block;
  max-width: 480px;
  max-height: 420px;
}
.crop-frame {
  position: absolute;
  box-sizing: border-box;
  border: 2px solid #2196f3;
  /* Dim everything outside the frame. */
  box-shadow: 0 0 0 9999px rgba(0, 0, 0, 0.45);
  pointer-events: none;
}
.preview-col {
  display: flex;
  flex-direction: column;
  gap: 4px;
}
.preview {
  position: relative;
  overflow: hidden;
  border: 1px solid #9e9e9e;
  background: #fff;
}
.preview-img {
  position: absolute;
  max-width: none;
}
</style>
