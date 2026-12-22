"""Catalan texts for this area, mirroring en/ai.py, keyed by the Spanish text."""

ai: dict[str, str] = {
    '(la IA ha fallado: {motivo})': '(la IA ha fallat: {motivo})',
    'El modelo responde, pero no con el JSON pedido. Prueba con otro modelo (mejor uno que siga instrucciones).': 'El model respon, però no amb el JSON demanat. Prova amb un altre model (millor un que segueixi instruccions).',
    'El modelo responde: «{title}» ({year}).': 'El model respon: «{title}» ({year}).',
    'El modelo se ha quedado sin tokens antes de contestar': "El model s'ha quedat sense tokens abans de contestar",
    'El nombre del modelo es demasiado largo': 'El nom del model és massa llarg',
    'El proveedor de IA no ha devuelto texto': "El proveïdor d'IA no ha retornat cap text",
    'Falta el modelo del proveedor de IA': "Falta el model del proveïdor d'IA",
    'Falta la URL del proveedor de IA': "Falta l'URL del proveïdor d'IA",
    'Indica la URL y el modelo del proveedor y guárdalos antes de probar': "Indica l'URL i el model del proveïdor i desa'ls abans de provar",
    'La URL del proveedor de IA debe empezar por http:// o https://, incluir un host válido y no llevar usuario ni contraseña': "L'URL del proveïdor d'IA ha de començar per http:// o https://, incloure un host vàlid i no portar usuari ni contrasenya",
    'La clave del proveedor de IA no es válida': "La clau del proveïdor d'IA no és vàlida",
    'Para activarlo, indica la URL y el modelo del proveedor': "Per activar-lo, indica l'URL i el model del proveïdor",
    'Sugerencias de IA: {n}; quedan {quedan} por preguntar.': "Suggeriments d'IA: {n}; en queden {quedan} per preguntar.",
    'Tipo de API de IA desconocido: {tipo}': "Tipus d'API d'IA desconegut: {tipo}",
}
