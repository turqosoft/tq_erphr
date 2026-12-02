<template>
	<Dialog v-model="open" :options="{ size: 'md' }">
		<template #body-title>
			<div class="flex items-center space-x-2.5">
				<div class="w-8 h-8 rounded-full bg-teal-50 text-teal-700 border border-teal-200 flex items-center justify-center flex-shrink-0">
					<svg class="w-4 h-4" fill="none" viewBox="0 0 24 24" stroke="currentColor">
						<path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M3 9a2 2 0 012-2h.93a2 2 0 001.664-.89l.812-1.22A2 2 0 0110.07 4h3.86a2 2 0 011.664.89l.812 1.22A2 2 0 0018.07 7H19a2 2 0 012 2v9a2 2 0 01-2 2H5a2 2 0 01-2-2V9z" />
						<path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M15 13a3 3 0 11-6 0 3 3 0 016 0z" />
					</svg>
				</div>
				<div>
					<h2 class="text-base font-bold text-slate-900">Face Verification</h2>
					<p class="text-[11px] text-slate-500">
						Look at the camera to {{ action === "IN" ? "Check In" : "Check Out" }} automatically
					</p>
				</div>
			</div>
		</template>

		<template #body-content>
			<div class="mt-3 space-y-3">
				<!-- Camera / Model Error -->
				<div v-if="cameraError" class="rounded-2xl bg-rose-50 border border-rose-200 p-4 text-center space-y-2">
					<p class="text-xs font-bold text-rose-800">Camera Unavailable</p>
					<p class="text-[11px] text-rose-700 leading-relaxed">{{ cameraError }}</p>
					<Button variant="subtle" size="sm" @click="startCamera" class="mt-1">Retry</Button>
				</div>

				<!-- Live Camera or Captured Preview -->
				<template v-else>
					<div class="relative mx-auto w-64 h-64 sm:w-72 sm:h-72 rounded-3xl overflow-hidden bg-slate-900 border-2 border-slate-200 shadow-inner flex items-center justify-center">
						<video
							v-show="!capturedDataUrl"
							ref="videoRef"
							autoplay
							playsinline
							muted
							class="w-full h-full object-cover scale-x-[-1]"
						></video>

						<img
							v-if="capturedDataUrl"
							:src="capturedDataUrl"
							alt="Captured Selfie"
							class="w-full h-full object-cover"
						/>

						<!-- Face guide overlay -->
						<div
							v-if="!capturedDataUrl && isCameraReady && isModelReady"
							class="pointer-events-none absolute inset-0 flex items-center justify-center"
						>
							<div
								class="w-44 h-52 rounded-full border-2 border-dashed shadow-[0_0_0_9999px_rgba(15,23,42,0.28)] transition-colors duration-150"
								:class="ovalBorderClass"
							></div>
						</div>

						<!-- Loading Camera / Detector -->
						<div v-if="!capturedDataUrl && (!isCameraReady || !isModelReady)" class="absolute inset-0 flex flex-col items-center justify-center bg-slate-900/65 text-white/90 text-xs space-y-2 px-4 text-center">
							<svg class="animate-spin h-6 w-6 text-teal-400" fill="none" viewBox="0 0 24 24">
								<circle class="opacity-25" cx="12" cy="12" r="10" stroke="currentColor" stroke-width="4"></circle>
								<path class="opacity-75" fill="currentColor" d="M4 12a8 8 0 018-8V0C5.373 0 0 5.373 0 12h4z"></path>
							</svg>
							<span>{{ !isCameraReady ? "Starting front camera..." : "Preparing face scanner..." }}</span>
						</div>

						<!-- Verified / Verifying Badge on Preview -->
						<div
							v-if="capturedDataUrl"
							class="absolute bottom-2.5 inset-x-0 flex justify-center pointer-events-none"
						>
							<span
								class="px-3 py-1 rounded-full text-white text-[11px] font-bold shadow flex items-center space-x-1.5"
								:class="errorMessage && !submitting ? 'bg-rose-600/95' : 'bg-emerald-600/95'"
							>
								<svg v-if="submitting" class="animate-spin h-3.5 w-3.5 text-white" fill="none" viewBox="0 0 24 24">
									<circle class="opacity-25" cx="12" cy="12" r="10" stroke="currentColor" stroke-width="4"></circle>
									<path class="opacity-75" fill="currentColor" d="M4 12a8 8 0 018-8V0C5.373 0 0 5.373 0 12h4z"></path>
								</svg>
								<span>
									{{ submitting ? `Verifying & Recording ${action === "IN" ? "Check In" : "Check Out"}...` : (errorMessage ? "Verification Failed" : "Face Captured") }}
								</span>
							</span>
						</div>
					</div>

					<!-- Live Status Message (when no server error) -->
					<p v-if="!errorMessage" class="text-xs text-center font-semibold px-2" :class="statusToneClass">
						{{ statusText }}
					</p>

					<!-- Attractive In-Popup Verification Error Card -->
					<div
						v-else
						class="rounded-2xl bg-gradient-to-br from-rose-50 to-red-50 border border-rose-200/90 p-3.5 shadow-xs flex items-start space-x-3"
					>
						<div class="w-8 h-8 rounded-full bg-rose-100 text-rose-600 flex items-center justify-center flex-shrink-0 mt-0.5">
							<svg class="w-4 h-4" fill="none" viewBox="0 0 24 24" stroke="currentColor">
								<path stroke-linecap="round" stroke-linejoin="round" stroke-width="2.2" d="M12 9v2m0 4h.01m-6.938 4h13.856c1.54 0 2.502-1.667 1.732-3L13.732 4c-.77-1.333-2.694-1.333-3.464 0L3.34 16c-.77 1.333.192 3 1.732 3z" />
							</svg>
						</div>
						<div class="min-w-0 flex-1">
							<p class="text-xs font-extrabold text-rose-900">{{ errorTitle }}</p>
							<p class="text-[11px] text-rose-700 leading-relaxed mt-0.5">{{ cleanErrorMessage }}</p>
						</div>
					</div>
				</template>

				<canvas ref="canvasRef" class="hidden"></canvas>
			</div>
		</template>

		<template #actions>
			<div class="flex items-center justify-between space-x-2 w-full pt-1">
				<Button variant="subtle" :disabled="submitting" @click="closeModal">Cancel</Button>

				<Button
					v-if="capturedDataUrl && !submitting"
					variant="solid"
					@click="retake"
					class="bg-teal-600 hover:bg-teal-500 text-white"
				>
					{{ errorMessage ? "Try Again" : "Retake" }}
				</Button>
			</div>
		</template>
	</Dialog>
</template>

<script setup>
import { ref, computed, watch, onUnmounted } from "vue"
import { Dialog, Button } from "frappe-ui"
import { FilesetResolver, FaceLandmarker } from "@mediapipe/tasks-vision"

const STABLE_FRAMES_REQUIRED = 6

let cachedLandmarkerPromise = null

async function getFaceLandmarker() {
	if (!cachedLandmarkerPromise) {
		cachedLandmarkerPromise = (async () => {
			const vision = await FilesetResolver.forVisionTasks(
				"/assets/tq_erphr/frontend/mediapipe/wasm"
			)
			const baseOpts = {
				modelAssetPath: "/assets/tq_erphr/frontend/mediapipe/face_landmarker.task",
			}
			try {
				return await FaceLandmarker.createFromOptions(vision, {
					baseOptions: { ...baseOpts, delegate: "GPU" },
					outputFaceBlendshapes: false,
					runningMode: "VIDEO",
					numFaces: 2,
				})
			} catch {
				return await FaceLandmarker.createFromOptions(vision, {
					baseOptions: { ...baseOpts, delegate: "CPU" },
					outputFaceBlendshapes: false,
					runningMode: "VIDEO",
					numFaces: 2,
				})
			}
		})().catch((err) => {
			cachedLandmarkerPromise = null
			throw err
		})
	}
	return cachedLandmarkerPromise
}

const props = defineProps({
	modelValue: { type: Boolean, default: false },
	action: { type: String, default: "IN" },
	submitting: { type: Boolean, default: false },
	errorMessage: { type: String, default: "" },
})

const emit = defineEmits(["update:modelValue", "captured", "retake"])

const cleanErrorMessage = computed(() => {
	if (!props.errorMessage) return ""
	return String(props.errorMessage).replace(/^Face verification failed:\s*/i, "").trim()
})

const errorTitle = computed(() => {
	const msg = cleanErrorMessage.value.toLowerCase()
	if (msg.includes("spoof")) return "Spoof Attempt Blocked"
	if (msg.includes("did not match") || msg.includes("no match")) return "Face Did Not Match"
	if (msg.includes("multiple faces")) return "Multiple Faces Detected"
	if (msg.includes("no face")) return "Face Not Detected"
	return "Verification Failed"
})

const open = computed({
	get: () => props.modelValue,
	set: (val) => emit("update:modelValue", val),
})

const videoRef = ref(null)
const canvasRef = ref(null)
const isCameraReady = ref(false)
const isModelReady = ref(false)
const cameraError = ref("")
const capturedDataUrl = ref("")

const stableFrames = ref(0)
const faceWarning = ref("")

let mediaStream = null
let rafId = null
let landmarker = null
let lastVideoTime = -1

const statusText = computed(() => {
	if (props.submitting) {
		return `Verifying face & recording ${props.action === "IN" ? "Check In" : "Check Out"}...`
	}
	if (capturedDataUrl.value) {
		return "Verification did not complete. Tap Try Again."
	}
	if (!isCameraReady.value || !isModelReady.value) {
		return "Preparing camera and face scanner..."
	}
	if (faceWarning.value) {
		return faceWarning.value
	}
	if (stableFrames.value > 0) {
		return "Hold steady... capturing automatically"
	}
	return "Center your face inside the oval"
})

const statusToneClass = computed(() => {
	if (props.submitting || stableFrames.value > 0) {
		return "text-teal-700"
	}
	if (faceWarning.value) {
		return "text-rose-600"
	}
	return "text-slate-600"
})

const ovalBorderClass = computed(() => {
	if (faceWarning.value) return "border-rose-400"
	if (stableFrames.value > 0) return "border-emerald-400"
	return "border-teal-300/80"
})

function stopDetectionLoop() {
	if (rafId !== null) {
		cancelAnimationFrame(rafId)
		rafId = null
	}
}

function stopCamera() {
	stopDetectionLoop()
	if (mediaStream) {
		mediaStream.getTracks().forEach((t) => t.stop())
		mediaStream = null
	}
	isCameraReady.value = false
}

function resetScanState() {
	stableFrames.value = 0
	faceWarning.value = ""
	lastVideoTime = -1
}

function detectLoop() {
	const video = videoRef.value
	if (!open.value || capturedDataUrl.value || !video || !landmarker || !isCameraReady.value) {
		return
	}

	if (video.readyState >= 2 && video.currentTime !== lastVideoTime) {
		lastVideoTime = video.currentTime
		try {
			const res = landmarker.detectForVideo(video, performance.now())
			const faces = res?.faceLandmarks || []

			if (faces.length === 0) {
				faceWarning.value = "No face detected — center your face inside the oval."
				stableFrames.value = 0
			} else if (faces.length > 1) {
				faceWarning.value = "Multiple faces detected — only one person allowed."
				stableFrames.value = 0
			} else {
				faceWarning.value = ""
				stableFrames.value += 1
				if (stableFrames.value >= STABLE_FRAMES_REQUIRED) {
					captureFrame()
					return
				}
			}
		} catch {
			// Ignore transient frame errors and continue loop
		}
	}

	rafId = requestAnimationFrame(detectLoop)
}

async function startCamera() {
	stopCamera()
	cameraError.value = ""
	capturedDataUrl.value = ""
	resetScanState()

	if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
		cameraError.value = "Camera API is not supported in this browser or requires HTTPS."
		return
	}

	try {
		const [stream, loadedLandmarker] = await Promise.all([
			navigator.mediaDevices.getUserMedia({
				video: { facingMode: "user", width: { ideal: 640 }, height: { ideal: 640 } },
				audio: false,
			}),
			getFaceLandmarker(),
		])

		mediaStream = stream
		landmarker = loadedLandmarker
		isModelReady.value = true

		if (videoRef.value) {
			videoRef.value.srcObject = mediaStream
			await videoRef.value.play()
			isCameraReady.value = true
			rafId = requestAnimationFrame(detectLoop)
		}
	} catch (err) {
		stopCamera()
		cameraError.value = err?.message || "Please allow camera access in browser settings and try again."
	}
}

function captureFrame() {
	const video = videoRef.value
	const canvas = canvasRef.value
	if (!video || !canvas || !isCameraReady.value) return

	const w = video.videoWidth || 640
	const h = video.videoHeight || 640
	canvas.width = w
	canvas.height = h
	const ctx = canvas.getContext("2d")
	ctx.translate(w, 0)
	ctx.scale(-1, 1)
	ctx.drawImage(video, 0, 0, w, h)
	capturedDataUrl.value = canvas.toDataURL("image/jpeg", 0.9)
	stopCamera()
	// Auto-submit immediately for server-side anti-spoofing & face verification
	emit("captured", capturedDataUrl.value)
}

function retake() {
	capturedDataUrl.value = ""
	emit("retake")
	startCamera()
}

function closeModal() {
	if (props.submitting) return
	stopCamera()
	open.value = false
}

watch(
	() => props.modelValue,
	(val) => {
		if (val) {
			startCamera()
		} else {
			stopCamera()
			capturedDataUrl.value = ""
			cameraError.value = ""
			resetScanState()
		}
	}
)

onUnmounted(() => {
	stopCamera()
})
</script>
