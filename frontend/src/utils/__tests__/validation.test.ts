// The URL checks shared by every form that takes a base URL, and what may be shown of one.
import { describe, it, expect } from 'vitest'
import { withoutCredentials } from '../validation'

describe('withoutCredentials', () => {
  it('drops the user and password from a URL, also a password with an @ in it', () => {
    expect(withoutCredentials('http://admin:secreto@qbit:8080')).toBe('http://qbit:8080')
    expect(withoutCredentials('https://admin@qbit.local/path?x=1')).toBe('https://qbit.local/path?x=1')
    expect(withoutCredentials('http://u:p@ss@10.0.0.2:8080/')).toBe('http://10.0.0.2:8080/')
  })

  it('leaves a URL without credentials as it is, an @ in its path or query included', () => {
    expect(withoutCredentials('http://qbit:8080')).toBe('http://qbit:8080')
    expect(withoutCredentials('http://qbit:8080/a@b?c=d@e')).toBe('http://qbit:8080/a@b?c=d@e')
    expect(withoutCredentials('qbit.local')).toBe('qbit.local')
  })
})
