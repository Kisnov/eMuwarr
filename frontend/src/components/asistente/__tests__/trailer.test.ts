import { describe, expect, it } from 'vitest'
import { youtubeId } from '../trailer'

const ID = 'dQw4w9WgXcQ'

describe('youtubeId', () => {
  it.each([
    ID, `https://www.youtube.com/watch?v=${ID}`, `https://youtu.be/${ID}?si=x`, `youtube.com/shorts/${ID}`,
    `https://www.youtube.com/watch?feature=share&v=${ID}`, `  https://m.youtube.com/embed/${ID}  `,
  ])('saca el id de %s', texto => {
    expect(youtubeId(texto)).toBe(ID)
  })

  it.each(['', 'trailer', 'https://vimeo.com/123', `https://evil.example/watch?v=${ID}`, `${ID}X`,
    'https://www.youtube.com/watch?v=corto', `https://www.youtube.com/watch?v=${ID}%58`])('rechaza %s', texto => {
    expect(youtubeId(texto)).toBeNull()
  })
})
