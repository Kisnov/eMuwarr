// The URL checks shared by every form that takes a base URL, and what may be shown of one.
import { describe, it, expect } from 'vitest'
import { urlOrigin } from '../validation'

describe('urlOrigin', () => {
  it('keeps only scheme, host and port: no user, password, path or query', () => {
    expect(urlOrigin('http://admin:secreto@qbit:8080')).toBe('http://qbit:8080')
    expect(urlOrigin('https://admin@qbit.local/path?x=1')).toBe('https://qbit.local')
    expect(urlOrigin('http://u:p@ss@10.0.0.2:8080/')).toBe('http://10.0.0.2:8080')
    expect(urlOrigin('https://qbit.local/path?token=ejemplo')).toBe('https://qbit.local')
  })

  it('leaves a bare origin as it is', () => {
    expect(urlOrigin('http://qbit:8080')).toBe('http://qbit:8080')
    expect(urlOrigin('qbit.local')).toBe('qbit.local')
    expect(urlOrigin('192.168.1.5:8080')).toBe('192.168.1.5:8080')
    expect(urlOrigin('https://servidor.españa.test:8080/qbt')).toBe('https://servidor.españa.test:8080')
    expect(urlOrigin('https://भारत.test/qbt')).toBe('https://भारत.test')
    expect(urlOrigin('')).toBe('')
  })

  it('cuts a draft without a scheme the same way: no user, password, path or query', () => {
    expect(urlOrigin('qbit.local?token=ejemplo')).toBe('qbit.local')
    expect(urlOrigin('admin:secreto@qbit:8080/qbt')).toBe('qbit:8080')
    expect(urlOrigin('qbit.local#token=ejemplo')).toBe('qbit.local')
  })

  it('gives no origin when the cut would leave part of a password (a / inside it)', () => {
    expect(urlOrigin('http://admin:pa/ss@host')).toBeNull()
    expect(urlOrigin('admin:pa/ss@host')).toBeNull()
    expect(urlOrigin('http://[::1]:8080/x')).toBe('http://[::1]:8080')
  })

  it('gives no origin when an @ comes after the cut: a password part could pass for a port', () => {
    expect(urlOrigin('http://admin:123/secret@host')).toBeNull()
    expect(urlOrigin('admin:123/secret@host')).toBeNull()
    expect(urlOrigin('http://admin:123?x@host')).toBeNull()
    expect(urlOrigin('http://qbit:8080/a@b')).toBeNull()
  })
})
