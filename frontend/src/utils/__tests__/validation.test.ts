// The URL checks shared by every form that takes a base URL, and what may be shown of one.
import { describe, it, expect } from 'vitest'
import { urlOrigin } from '../validation'

describe('urlOrigin', () => {
  it('keeps only scheme, host and port: no user, password, path or query', () => {
    expect(urlOrigin('http://admin:secreto@qbit:8080')).toBe('http://qbit:8080')
    expect(urlOrigin('https://admin@qbit.local/path?x=1')).toBe('https://qbit.local')
    expect(urlOrigin('http://u:p@ss@10.0.0.2:8080/')).toBe('http://10.0.0.2:8080')
    expect(urlOrigin('https://qbit.local/path?token=ejemplo')).toBe('https://qbit.local')
    expect(urlOrigin('http://qbit:8080/a@b?c=d@e')).toBe('http://qbit:8080')
  })

  it('leaves a bare origin, or text without a scheme, as it is', () => {
    expect(urlOrigin('http://qbit:8080')).toBe('http://qbit:8080')
    expect(urlOrigin('qbit.local')).toBe('qbit.local')
  })
})
