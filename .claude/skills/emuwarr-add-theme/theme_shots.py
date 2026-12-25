"""Screenshots of the app in one theme, and the text that doesn't reach 4.5:1 on what is behind it. See SKILL.md."""
import json
import os
from pathlib import Path

from tests.browser.test_journeys import TITLE, expect, section, upload_row, upload_the_movie

# Composites the flat colours and the first stop of each gradient behind every visible text. Pictures aren't read.
LOW_CONTRAST = r"""() => {
  const low = {}, context = Object.assign(document.createElement('canvas'), { width: 1, height: 1 })
    .getContext('2d', { willReadFrequently: true })
  const rgba = color => {
    context.clearRect(0, 0, 1, 1); context.fillStyle = color; context.fillRect(0, 0, 1, 1)
    const d = context.getImageData(0, 0, 1, 1).data
    return [d[0], d[1], d[2], d[3] / 255]
  }
  const over = (top, under) => [0, 1, 2].map(i => top[i] * top[3] + under[i] * (1 - top[3]))
  const light = c => {
    const [r, g, b] = c.map(v => v / 255).map(v => v <= .03928 ? v / 12.92 : ((v + .055) / 1.055) ** 2.4)
    return .2126 * r + .7152 * g + .0722 * b
  }
  const texts = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT)
  while (texts.nextNode()) {
    const text = texts.currentNode.textContent.trim(), element = texts.currentNode.parentElement
    const box = element.getBoundingClientRect(), style = getComputedStyle(element)
    if (!text || !box.width || !box.height || style.visibility === 'hidden') continue
    const layers = []
    let opacity = 1
    for (let e = element; e; e = e.parentElement) {
      const s = getComputedStyle(e), stop = s.backgroundImage.match(/(rgba?|color|oklab)\([^()]*\)/)
      opacity *= +s.opacity
      if (s.backgroundImage.startsWith('linear') && stop) layers.push(rgba(stop[0]))
      layers.push(rgba(s.backgroundColor))
    }
    if (opacity < .9) continue  // disabled: WCAG leaves it out
    const back = layers.reverse().reduce((under, layer) => over(layer, under), [255, 255, 255])
    const [a, b] = [light(over(rgba(style.color), back)), light(back)].sort((x, y) => y - x)
    const ratio = (a + .05) / (b + .05)
    if (ratio < 4.5) low[`${element.className} | ${text.slice(0, 40)}`] =
      `${ratio.toFixed(2)}: ${style.color} on ${back.map(Math.round)}`
  }
  return low
}"""


def test_theme(installed):
    page, theme, out = installed.page, os.environ["THEME"], Path(os.environ["OUT"])
    out.mkdir(parents=True, exist_ok=True)
    low: dict[str, dict[str, str]] = {}

    def shot(name: str) -> None:
        page.wait_for_timeout(700)  # transitions and late data
        page.screenshot(path=out / f"{theme}-{name}.png")
        low[name] = page.evaluate(LOW_CONTRAST)

    page.evaluate("theme => localStorage.setItem('uploadrr.theme', theme)", theme)
    page.reload()
    upload_the_movie(page, lambda _page: shot(f"upload-{len(low) + 1}"))
    expect(upload_row(page)).to_contain_text("Completado")
    shot("uploads")
    upload_row(page).get_by_text(TITLE).click()
    expect(page.get_by_role("link", name="Ver en eMuwarez")).to_be_visible()
    shot("upload-done")
    for name in ("Panel", "Biblioteca", "Peticiones", "Estadísticas", "Tareas", "Instancias", "Logs"):
        section(page, name)
        shot(name)
    page.goto(f"{installed.url}/settings/interfaz")
    shot("settings")
    for width, height in ((390, 844), (2460, 1300)):
        page.set_viewport_size({"width": width, "height": height})
        section(page, "Biblioteca")
        shot(f"library-{width}")
    (out / f"{theme}.json").write_text(json.dumps(low, indent=1, ensure_ascii=False), encoding="utf-8")
