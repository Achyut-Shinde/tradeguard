import * as THREE from 'three'
import type { OrbitControls } from 'three/examples/jsm/controls/OrbitControls.js'
import type { Network } from './network'

interface Input {
  camera: THREE.PerspectiveCamera
  controls: OrbitControls
  network: () => Network | undefined
  interact: () => void
  hover: (index: number | null, x: number, y: number) => void
  select: (index: number | null) => void
  pin: (index: number, point: THREE.Vector3 | null) => void
}

interface Press {
  id: number
  index: number | null
  start: THREE.Vector2
  moved: boolean
}

export class GraphPointer {
  private readonly canvas: HTMLCanvasElement
  private readonly input: Input
  private readonly events = new AbortController()
  private readonly raycaster = new THREE.Raycaster()
  private readonly point = new THREE.Vector2()
  private readonly ndc = new THREE.Vector2()
  private readonly plane = new THREE.Plane()
  private readonly hit = new THREE.Vector3()
  private readonly grab = new THREE.Vector3()
  private press?: Press
  private pending = false

  constructor(canvas: HTMLCanvasElement, input: Input) {
    this.input = input
    this.canvas = canvas
    const options = { signal: this.events.signal, capture: true }
    canvas.addEventListener('pointerdown', this.down, options)
    canvas.addEventListener('pointermove', this.move, options)
    canvas.addEventListener('pointerup', this.up, options)
    canvas.addEventListener('pointercancel', this.cancel, options)
    canvas.addEventListener('lostpointercapture', this.cancel, options)
    canvas.addEventListener('pointerleave', this.leave, options)
    canvas.addEventListener('wheel', this.leave, options)
    window.addEventListener('blur', this.reset, options)
  }

  get active() {
    return !!this.press
  }

  get dragged() {
    return this.press?.moved ? this.press.index : null
  }

  private locate(event: PointerEvent) {
    const rect = this.canvas.getBoundingClientRect()
    this.point.set(event.clientX - rect.left, event.clientY - rect.top)
    this.ndc.set((2 * this.point.x) / rect.width - 1, 1 - (2 * this.point.y) / rect.height)
  }

  private pick() {
    const network = this.input.network()
    if (!network?.visible) return null
    this.raycaster.setFromCamera(this.ndc, this.input.camera)
    return this.raycaster.intersectObject(network.beads, false)[0]?.instanceId ?? null
  }

  private down = (event: PointerEvent) => {
    if (this.press) {
      this.press.moved = true
      return
    }
    this.input.interact()
    this.locate(event)
    const index = event.button === 0 ? this.pick() : null
    this.press = { id: event.pointerId, index, start: this.point.clone(), moved: event.button !== 0 }
    this.clearHover()
    if (index !== null) {
      // Capture before OrbitControls sees the press. Preserve the grab offset
      // so the bead doesn't jump to the middle of the pointer.
      this.input.controls.enabled = false
      this.canvas.setPointerCapture(event.pointerId)
      const center = this.grab.fromArray(this.input.network()!.positions, index * 3)
      this.plane.setFromNormalAndCoplanarPoint(this.input.camera.getWorldDirection(this.hit), center)
      this.raycaster.ray.intersectPlane(this.plane, this.hit)
      this.grab.sub(this.hit)
    }
    this.canvas.style.cursor = 'grabbing'
  }

  private move = (event: PointerEvent) => {
    if (this.press && event.pointerId !== this.press.id) return
    this.locate(event)
    if (this.press && this.point.distanceToSquared(this.press.start) >= 16) this.press.moved = true
    this.pending = !this.press || this.dragged !== null
  }

  private drag(index: number) {
    this.raycaster.setFromCamera(this.ndc, this.input.camera)
    if (this.raycaster.ray.intersectPlane(this.plane, this.hit)) {
      this.input.pin(index, this.hit.add(this.grab))
    }
  }

  // Consume at most one pointermove per animation frame, even on high-Hz mice.
  flush() {
    if (!this.pending) return
    this.pending = false
    if (this.dragged !== null) this.drag(this.dragged)
    else if (!this.press) {
      const index = this.pick()
      this.canvas.style.cursor = index === null ? 'grab' : 'pointer'
      this.input.hover(index, this.point.x, this.point.y)
    }
  }

  private up = (event: PointerEvent) => {
    if (event.pointerId !== this.press?.id) return
    this.move(event)
    const { index, moved } = this.press
    if (moved && index !== null) this.drag(index)
    this.reset()
    if (!moved) this.input.select(index)
  }

  private cancel = (event: PointerEvent) => {
    if (this.press?.id === event.pointerId) this.reset()
  }

  private leave = () => {
    if (!this.press) this.clearHover()
  }

  clearHover() {
    this.pending = false
    this.canvas.style.cursor = 'grab'
    this.input.hover(null, 0, 0)
  }

  reset = () => {
    if (this.dragged !== null) this.input.pin(this.dragged, null)
    this.press = undefined
    this.input.controls.enabled = true
    this.clearHover()
  }

  destroy() {
    this.events.abort()
  }
}
