// @vitest-environment jsdom
/**
 * eMuwarez, TMDb and qBittorrent show their own logo, and no two icons in a page share an SVG id.
 */
import { afterEach, describe, expect, it } from 'vitest'
import { ServiceIcon } from '../ServiceIcon'
import { desmontar, montar } from './dom'

afterEach(desmontar)

describe('ServiceIcon', () => {
  it('draws the real logo of each service at the asked size', async () => {
    await montar(<div><ServiceIcon type="emu" size={18} /><ServiceIcon type="tmdb" size={18} /><ServiceIcon type="qbittorrent" size={18} /></div>)
    const imgs = [...document.querySelectorAll('img')]
    expect(imgs.map(i => i.alt)).toEqual(['eMuwarez', 'TMDb', 'qBittorrent'])
    expect(imgs.map(i => i.getAttribute('src')!.split('?')[0].split('/').pop())).toEqual(['emu.png', 'tmdb.svg', 'qbittorrent.svg'])
    expect(imgs.every(i => i.getAttribute('height') === '18' && i.getAttribute('width') === '18')).toBe(true)
  })

  it('no id in the page repeats, whatever icons are drawn', async () => {
    const types = ['radarr', 'sonarr', 'carpeta', 'emu', 'uploadrr', 'discord', 'telegram', 'qbittorrent', 'imghost', 'tmdb'] as const
    await montar(<div>{[...types, ...types].map((type, i) => <ServiceIcon key={i} type={type} />)}</div>)
    const ids = [...document.querySelectorAll('[id]')].map(e => e.id)
    expect(ids.length).toBe(new Set(ids).size)
  })
})
