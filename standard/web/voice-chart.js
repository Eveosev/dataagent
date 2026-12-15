// Rasterize only this app's SVG, cropped to the chart viewport. No screen capture,
// camera, HTML, input controls, source rows or the rest of the desktop.
export async function captureChart() {
  const plot = document.querySelector('.da-result .da-chart')
  const svg = plot?.querySelector('svg.da-plot')
  if (!svg || !plot.clientWidth || !plot.clientHeight) throw new Error()
  const copy = svg.cloneNode(true)
  const original = [...svg.querySelectorAll('*')]
  copy.querySelectorAll('*').forEach((el, i) => {
    const style = getComputedStyle(original[i])
    for (const key of ['fill', 'stroke', 'stroke-width', 'font-size', 'opacity'])
      el.setAttribute(key, style.getPropertyValue(key))
    el.removeAttribute('aria-label')
  })
  copy.setAttribute('xmlns', 'http://www.w3.org/2000/svg')
  copy.setAttribute('width', plot.clientWidth)
  copy.setAttribute('height', plot.clientHeight)
  copy.setAttribute(
    'viewBox',
    [plot.scrollLeft, plot.scrollTop, plot.clientWidth, plot.clientHeight].join(' '),
  )
  const img = new Image()
  img.src =
    'data:image/svg+xml;charset=utf-8,' + encodeURIComponent(new XMLSerializer().serializeToString(copy))
  await img.decode()
  const canvas = document.createElement('canvas')
  const zoom = Math.min(1, 880 / img.width, 520 / img.height)
  canvas.width = img.width * zoom
  canvas.height = img.height * zoom + 44
  const ctx = canvas.getContext('2d')
  ctx.fillStyle = 'white'
  ctx.fillRect(0, 0, canvas.width, canvas.height)
  ctx.font = 'bold 17px sans-serif'
  ctx.fillStyle = '#193451'
  ctx.fillText(document.querySelector('.da-result h1').textContent, 12, 28, canvas.width - 24)
  ctx.drawImage(img, 0, 44, canvas.width, canvas.height - 44)
  return canvas.toDataURL('image/jpeg', 0.82).split(',')[1]
}
