// @vitest-environment jsdom
// «Copiar diagnóstico» y «Descargar registro»: qué se pide al servidor (con «Ocultar» o sin) y qué se le dice al usuario.
import { act } from 'react'
import { afterEach, describe, expect, it, vi } from 'vitest'

vi.mock('../../api/maintenance', () => ({ getInformeDeFallo: vi.fn() }))
vi.mock('../../api/uploads', () => ({ descargarRegistro: vi.fn() }))
vi.mock('../../utils/portapapeles', () => ({ copiarTexto: vi.fn() }))

import { getInformeDeFallo } from '../../api/maintenance'
import { descargarRegistro } from '../../api/uploads'
import { copiarTexto } from '../../utils/portapapeles'
import { InformeDeFallo } from '../InformeDeFallo'
import { boton, desmontar, esperar, montar, pulsar, texto } from './dom'

const informe = vi.mocked(getInformeDeFallo)
const descargar = vi.mocked(descargarRegistro)
const copiar = vi.mocked(copiarTexto)

afterEach(async () => {
  await desmontar()
  vi.resetAllMocks()
})

const casilla = () => document.querySelector<HTMLInputElement>('input[type="checkbox"]')!

describe('InformeDeFallo', () => {
  it('copia el diagnóstico con «Ocultar» marcado de entrada', async () => {
    informe.mockResolvedValue('eMuwarr 2.3.0\n')
    copiar.mockResolvedValue(true)
    await montar(<InformeDeFallo jobId={7} />)
    expect(casilla().checked).toBe(true)
    expect(boton('Descargar registro')).toBeUndefined()
    await pulsar(boton('Copiar diagnóstico'))
    await esperar(() => texto().includes('Diagnóstico copiado'))
    expect(informe).toHaveBeenCalledWith({ jobId: 7, ocultar: true })
    expect(copiar).toHaveBeenCalledWith('eMuwarr 2.3.0\n')
  })

  it('sin «Ocultar» descarga el registro entero de la subida', async () => {
    descargar.mockResolvedValue()
    await montar(<InformeDeFallo jobId={7} conDescarga conCopia={false} />)
    expect(boton('Copiar diagnóstico')).toBeUndefined()
    await act(async () => { casilla().click() })
    await pulsar(boton('Descargar registro'))
    await esperar(() => texto().includes('Registro descargado'))
    expect(descargar).toHaveBeenCalledWith(7, false)
  })

  it('dice por qué no ha podido copiar', async () => {
    informe.mockResolvedValue('x')
    copiar.mockResolvedValue(false)
    await montar(<InformeDeFallo />)
    await pulsar(boton('Copiar diagnóstico'))
    const aviso = await esperar(() => document.querySelector('[role="alert"]'))
    expect(aviso.textContent).toBe('El navegador no ha dejado copiar')
    expect(informe).toHaveBeenCalledWith({ jobId: undefined, ocultar: true })
  })

  it('un error del servidor sale tal cual', async () => {
    informe.mockRejectedValue(new Error('Job no encontrado.'))
    await montar(<InformeDeFallo jobId={9} />)
    await pulsar(boton('Copiar diagnóstico'))
    await esperar(() => document.querySelector('[role="alert"]')?.textContent === 'Job no encontrado.')
    expect(copiar).not.toHaveBeenCalled()
  })
})
