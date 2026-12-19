"""services/ai_assistant.py, integrations/ai_chat.py and the AI step of the manual-folder task."""

ai: dict[str, str] = {
    "(la IA ha fallado: {motivo})": "(the AI failed: {motivo})",
    "El modelo responde, pero no con el JSON pedido. Prueba con otro modelo (mejor uno que siga instrucciones).":
        "The model answers, but not with the JSON asked for. Try another model (preferably one that follows "
        "instructions).",
    "El modelo responde: «{title}» ({year}).": "The model answers: «{title}» ({year}).",
    "El modelo se ha quedado sin tokens antes de contestar": "The model ran out of tokens before answering",
    "El nombre del modelo es demasiado largo": "The model name is too long",
    "El proveedor de IA no ha devuelto texto": "The AI provider returned no text",
    "Falta el modelo del proveedor de IA": "The AI provider's model is missing",
    "Falta la URL del proveedor de IA": "The AI provider's URL is missing",
    "Indica la URL y el modelo del proveedor y guárdalos antes de probar":
        "Enter the provider's URL and model and save them before testing",
    "La URL del proveedor de IA debe empezar por http:// o https://, incluir un host válido y no llevar usuario ni contraseña":
        "The AI provider URL must start with http:// or https://, include a valid host and carry no username or "
        "password",
    "La clave del proveedor de IA no es válida": "The AI provider key is not valid",
    "Para activarlo, indica la URL y el modelo del proveedor": "To turn it on, enter the provider's URL and model",
    "Sugerencias de IA: {n}; quedan {quedan} por preguntar.": "AI suggestions: {n}; {quedan} left to ask.",
    "Tipo de API de IA desconocido: {tipo}": "Unknown AI API type: {tipo}",
}
