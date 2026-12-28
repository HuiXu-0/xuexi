/**
 * 封面图上传（模型层）。
 *
 * 浏览器端先裁成 16:9、最长边 1280px 并压缩成 WebP（约 30–150KB），
 * 再以 multipart 上传到 `/api/uploads/cover`，返回可直接放进 cover_url 的地址。
 * 压缩失败或浏览器不支持 WebP 时退回原图（服务端仍会校验格式与 3MB 上限）。
 */
import { apiFetch } from './api.js'

const ALLOWED_TYPES = ['image/jpeg', 'image/png', 'image/webp']
const MAX_INPUT_BYTES = 8 * 1024 * 1024
const MAX_UPLOAD_BYTES = 3 * 1024 * 1024
const MAX_EDGE = 1280

function loadImage(file) {
  return new Promise((resolve, reject) => {
    const url = URL.createObjectURL(file)
    const img = new Image()
    img.onload = () => {
      URL.revokeObjectURL(url)
      resolve(img)
    }
    img.onerror = () => {
      URL.revokeObjectURL(url)
      reject(new Error('图片无法读取，请换一张 JPG / PNG / WebP 图片。'))
    }
    img.src = url
  })
}

function canvasToBlob(canvas, type, quality) {
  return new Promise((resolve) => canvas.toBlob((blob) => resolve(blob), type, quality))
}

async function compressCover(file) {
  const img = await loadImage(file)
  const ratio = Math.min(1, MAX_EDGE / Math.max(img.naturalWidth, img.naturalHeight))
  const width = Math.max(1, Math.round(img.naturalWidth * ratio))
  const height = Math.max(1, Math.round(img.naturalHeight * ratio))
  const canvas = document.createElement('canvas')
  canvas.width = width
  canvas.height = height
  const ctx = canvas.getContext('2d')
  if (!ctx) return file
  ctx.drawImage(img, 0, 0, width, height)
  const webp = await canvasToBlob(canvas, 'image/webp', 0.82)
  if (webp && webp.size > 0) {
    return new File([webp], 'cover.webp', { type: webp.type || 'image/webp' })
  }
  const jpeg = await canvasToBlob(canvas, 'image/jpeg', 0.85)
  if (jpeg && jpeg.size > 0) {
    return new File([jpeg], 'cover.jpg', { type: 'image/jpeg' })
  }
  return file
}

export async function uploadCoverImage(file) {
  if (!file) throw new Error('请选择要上传的图片。')
  if (!ALLOWED_TYPES.includes(file.type)) throw new Error('仅支持 JPG、PNG、WebP 图片。')
  if (file.size > MAX_INPUT_BYTES) throw new Error('图片不能超过 8MB，请换一张更小的图片。')
  const prepared = await compressCover(file)
  if (prepared.size > MAX_UPLOAD_BYTES) throw new Error('图片处理后仍超过 3MB，请换一张更小的图片。')
  const form = new FormData()
  form.append('file', prepared)
  const data = await apiFetch('/api/uploads/cover', { method: 'POST', body: form, timeout: 60000 })
  if (!data?.url) throw new Error('上传失败：服务端未返回图片地址。')
  return data.url
}
