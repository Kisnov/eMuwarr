import { describe, expect, it } from 'vitest'
import { testResultLabel, UPLOADS_FOLDER_NOT_SEEN } from '../integrationResult'

describe('testResultLabel', () => {
  it('qBittorrent que conecta sin ver la carpeta de subidas dice el mensaje entero como aviso', () => {
    expect(testResultLabel({
      ok: true, service: 'qbittorrent', status: UPLOADS_FOLDER_NOT_SEEN, message: 'Conecta, pero…', details: { version: '5.1.0' },
    })).toBe('⚠ Conecta, pero…')
  })
  it('conectado, con su versión', () => {
    expect(testResultLabel({ ok: true, service: 'qbittorrent', status: 'connected', message: '', details: { version: '5.1.0' } }))
      .toBe('✓ Conectado (v5.1.0)')
    // qBittorrent sends its own «v».
    expect(testResultLabel({ ok: true, service: 'qbittorrent', status: 'connected', message: '', details: { version: 'v5.0.3' } }))
      .toBe('✓ Conectado (v5.0.3)')
  })
})
