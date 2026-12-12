// @vitest-environment jsdom
/**
 * Every SVG id an icon defines is its own: with a shared id every copy paints with the first one in the page, and
 * that one paints nothing while it sits in a hidden subtree (the side list, an area that is not open).
 */
import { afterEach, describe, expect, it } from 'vitest'
import { ServiceIcon } from '../ServiceIcon'
import { desmontar, montar } from './dom'

afterEach(desmontar)

describe('ServiceIcon', () => {
  it('gives each TMDb mark its own gradient id and paints with it', async () => {
    await montar(<div><ServiceIcon type="tmdb" /><ServiceIcon type="tmdb" size={18} /><ServiceIcon type="tmdb" /></div>)
    const svgs = [...document.querySelectorAll('svg')]
    expect(svgs).toHaveLength(3)
    const ids = svgs.map(s => s.querySelector('linearGradient')!.id)
    expect(new Set(ids).size).toBe(3)
    svgs.forEach((s, i) => expect(s.querySelector('rect')!.getAttribute('fill')).toBe(`url(#${ids[i]})`))
  })

  it('no id in the page repeats, whatever icons are drawn', async () => {
    const types = ['radarr', 'sonarr', 'carpeta', 'emu', 'uploadrr', 'discord', 'telegram', 'qbittorrent', 'imghost', 'tmdb'] as const
    await montar(<div>{[...types, ...types].map((type, i) => <ServiceIcon key={i} type={type} />)}</div>)
    const ids = [...document.querySelectorAll('[id]')].map(e => e.id)
    expect(ids.length).toBe(new Set(ids).size)
  })
})
