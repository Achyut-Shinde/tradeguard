import * as THREE from 'three'

// The same world-space displacement is applied to a bead, its halo, and
// both the line and particle endpoints. No geometry uploads while drifting.
const motion = `
  uniform float time;
  uniform float amplitude;
  attribute float phase;
  vec3 drift(float p) {
    return amplitude * sin(time * 0.6 + p + vec3(0., 2.1, 4.2));
  }
`

export function animationUniforms() {
  return {
    time: { value: 0 },
    amplitude: { value: 0 },
    pixelScale: { value: 1 },
    accent: { value: new THREE.Color() },
  }
}
type Uniforms = ReturnType<typeof animationUniforms>

export function beadMaterial(uniforms: Uniforms) {
  return new THREE.ShaderMaterial({
    fog: true,
    uniforms: { ...THREE.UniformsUtils.clone(THREE.UniformsLib.fog), ...uniforms },
    vertexShader: `
      ${motion}
      #include <fog_pars_vertex>
      varying vec3 tint;
      varying vec3 surface;
      varying vec3 viewDir;
      void main() {
        vec4 center = instanceMatrix * vec4(position, 1.);
        center.xyz += drift(phase);
        vec4 mvPosition = modelViewMatrix * center;
        tint = instanceColor;
        surface = normalMatrix * normal;
        viewDir = -mvPosition.xyz;
        gl_Position = projectionMatrix * mvPosition;
        #include <fog_vertex>
      }
    `,
    fragmentShader: `
      #include <fog_pars_fragment>
      varying vec3 tint;
      varying vec3 surface;
      varying vec3 viewDir;
      void main() {
        vec3 n = normalize(surface);
        vec3 eye = normalize(viewDir);
        float rim = pow(1. - max(0., dot(n, eye)), 2.5);
        vec3 key = normalize(vec3(-0.45, 0.65, 0.75));
        float light = max(0., dot(n, key));
        float sparkle = pow(max(0., dot(n, normalize(key + eye))), 32.);
        vec3 base = tint * (0.79 + 0.32 * light);
        vec3 pearl = sqrt(tint);
        gl_FragColor = vec4(mix(base, pearl, rim * 0.78) + pearl * sparkle * 0.32, 1.);
        #include <colorspace_fragment>
        #include <fog_fragment>
      }
    `,
  })
}

export function threadMaterial(uniforms: Uniforms, highlighted = false) {
  const material = new THREE.LineBasicMaterial({
    transparent: true,
    depthWrite: false,
    vertexColors: !highlighted,
    opacity: highlighted ? 0.9 : 0.28,
  })
  material.onBeforeCompile = (shader) => {
    Object.assign(shader.uniforms, uniforms)
    shader.vertexShader =
      motion +
      shader.vertexShader.replace('#include <begin_vertex>', 'vec3 transformed = position + drift(phase);')
  }
  return material
}

export function haloTexture() {
  const canvas = document.createElement('canvas')
  canvas.width = canvas.height = 64
  const context = canvas.getContext('2d')!
  const gradient = context.createRadialGradient(32, 32, 0, 32, 32, 32)
  gradient.addColorStop(0, 'rgba(255,255,255,1)')
  gradient.addColorStop(0.35, 'rgba(255,255,255,0.36)')
  gradient.addColorStop(1, 'rgba(255,255,255,0)')
  context.fillStyle = gradient
  context.fillRect(0, 0, 64, 64)
  return new THREE.CanvasTexture(canvas)
}

export function haloMaterial(uniforms: Uniforms, sprite: THREE.Texture) {
  return new THREE.ShaderMaterial({
    uniforms: { ...uniforms, sprite: { value: sprite } },
    transparent: true,
    blending: THREE.AdditiveBlending,
    depthWrite: false,
    vertexColors: true,
    vertexShader: `
      ${motion}
      uniform float pixelScale;
      attribute float radius;
      varying vec3 tint;
      void main() {
        vec4 mv = modelViewMatrix * vec4(position + drift(phase), 1.);
        gl_Position = projectionMatrix * mv;
        gl_PointSize = min(128., 7. * radius * pixelScale / max(1., -mv.z));
        if (radius == 0.) gl_Position = vec4(2., 2., 2., 1.);
        tint = color;
      }
    `,
    fragmentShader: `
      uniform sampler2D sprite;
      varying vec3 tint;
      void main() {
        gl_FragColor = vec4(tint, texture2D(sprite, gl_PointCoord).a * 0.24);
        #include <colorspace_fragment>
      }
    `,
  })
}

export function pulseMaterial(uniforms: Uniforms) {
  return new THREE.ShaderMaterial({
    uniforms,
    transparent: true,
    depthWrite: false,
    vertexShader: `
      ${motion}
      uniform float pixelScale;
      attribute vec3 destination;
      attribute float endPhase;
      void main() {
        float progress = fract(time * 0.44 + phase + endPhase);
        vec3 point = mix(position + drift(phase), destination + drift(endPhase), progress);
        vec4 mv = modelViewMatrix * vec4(point, 1.);
        gl_Position = projectionMatrix * mv;
        gl_PointSize = clamp(1.8 * pixelScale / max(1., -mv.z), 2.5, 8.);
      }
    `,
    fragmentShader: `
      uniform vec3 accent;
      void main() {
        float d = length(gl_PointCoord - 0.5);
        gl_FragColor = vec4(accent, 1. - smoothstep(0.25, 0.5, d));
        #include <colorspace_fragment>
      }
    `,
  })
}
