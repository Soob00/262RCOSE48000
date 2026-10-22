import type { LoadedImage, ReviewBox } from '../types'
import { toExportRect } from './coords'

/**
 * 보안 핵심 모듈 — 마스킹된 이미지를 만든다.
 *
 * 규칙:
 *  1. 마스크는 불투명 단색 fillRect 만 사용한다. 블러/픽셀화/모자이크는 복원 가능하므로 구현하지 않는다.
 *  2. 항상 원본 해상도의 "새" 오프스크린 캔버스에 디코드된 픽셀을 그린 뒤 PNG 로 다시 인코딩한다.
 *     원본 파일 바이트(blob)는 절대 재사용하거나 그대로 전달하지 않는다.
 *     → EXIF 등 메타데이터, 파일 끝에 남은 잘린 데이터(aCropalypse 류)가 결과물에 남을 수 없다.
 */

const OPAQUE_HEX = /^#[0-9a-f]{6}$/i

export function renderMaskedCanvas(
  image: Pick<LoadedImage, 'bitmap' | 'width' | 'height'>,
  boxes: readonly ReviewBox[],
  maskColor: string,
): HTMLCanvasElement {
  if (!OPAQUE_HEX.test(maskColor)) {
    throw new Error('마스크 색상은 불투명한 #rrggbb 단색이어야 합니다.')
  }
  const canvas = document.createElement('canvas')
  canvas.width = image.width
  canvas.height = image.height
  const ctx = canvas.getContext('2d')
  if (!ctx) throw new Error('캔버스를 생성할 수 없습니다.')

  ctx.setTransform(1, 0, 0, 1, 0, 0)
  ctx.globalAlpha = 1
  ctx.globalCompositeOperation = 'source-over'
  ctx.filter = 'none'
  ctx.imageSmoothingEnabled = false
  ctx.drawImage(image.bitmap, 0, 0, image.width, image.height)

  ctx.fillStyle = maskColor
  const size = { width: image.width, height: image.height }
  for (const box of boxes) {
    if (!box.masked) continue
    // 정수 픽셀로 바깥쪽 반올림 → 가장자리에 반투명(안티앨리어싱) 픽셀이 남지 않는다.
    const r = toExportRect(box.rect, size)
    if (r) ctx.fillRect(r.x, r.y, r.w, r.h)
  }
  return canvas
}

export async function exportMaskedPng(
  image: Pick<LoadedImage, 'bitmap' | 'width' | 'height'>,
  boxes: readonly ReviewBox[],
  maskColor: string,
): Promise<Blob> {
  const canvas = renderMaskedCanvas(image, boxes, maskColor)
  return new Promise<Blob>((resolve, reject) => {
    canvas.toBlob((blob) => {
      if (blob) resolve(blob)
      else reject(new Error('PNG 인코딩에 실패했습니다.'))
    }, 'image/png')
  })
}

export function exportFilename(now = new Date()): string {
  const p = (n: number) => String(n).padStart(2, '0')
  const stamp = `${now.getFullYear()}${p(now.getMonth() + 1)}${p(now.getDate())}-${p(now.getHours())}${p(now.getMinutes())}${p(now.getSeconds())}`
  return `pixelclean-masked-${stamp}.png`
}

export function downloadBlob(blob: Blob, filename: string): void {
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = filename
  a.rel = 'noopener'
  document.body.appendChild(a)
  a.click()
  a.remove()
  // 다운로드가 시작된 뒤 URL 을 해제한다.
  window.setTimeout(() => URL.revokeObjectURL(url), 10_000)
}

export function canCopyImage(): boolean {
  return typeof ClipboardItem !== 'undefined' && !!navigator.clipboard && typeof navigator.clipboard.write === 'function'
}

export async function copyBlobToClipboard(blob: Promise<Blob>): Promise<void> {
  if (!canCopyImage()) {
    throw new Error('이 브라우저는 이미지 클립보드 복사를 지원하지 않습니다. (HTTPS 또는 localhost 필요)')
  }
  // Promise 를 그대로 넘겨 사용자 제스처(활성화)가 유지되도록 한다.
  await navigator.clipboard.write([new ClipboardItem({ 'image/png': blob })])
}
