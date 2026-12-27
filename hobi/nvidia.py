import json
import re
import time
from email.utils import parsedate_to_datetime

import httpx

from .domain import Draft

ENDPOINT = "https://integrate.api.nvidia.com/v1/chat/completions"
INSTRUCTIONS = """Crea para Hobi un único reto diario en español cercano y sin culpa. Hazlo fácil y creativo.
Elige un solo pasatiempo de interests y copia su nombre exacto en hobby. Varía las ideas y técnicas.
Propón algo concreto que se pueda hacer ahora en 5 a 15 minutos, incluso el fin de semana.
Usa objetos que se tengan a mano, sin compras, redes, aplicaciones, desplazamientos ni depender del clima.
Da una alternativa sencilla si hace falta un material. Evita riesgos, datos privados y fotos de personas.
Título breve, descripción de una frase, lugar corto y duración entera. Escribe tres pasos claros y breves.
Redacta en segunda persona y en español latinoamericano natural. Comprueba que las acciones sean posibles en casa a cualquier hora.
Los dos primeros pasos son manuales, sin pantallas ni temporizadores. El resultado debe poder fotografiarse con la cámara simple de Hobi.
En Fotografía prepara una escena y toma la foto al final. Evita ajustes de cámara, filtros, otras apps o imágenes previas.
El tercer paso comienza con "Toma una foto de" y especifica qué resultado o detalle fotografiar ahora. Nunca uses la galería.
Responde solo con un objeto JSON sin Markdown, siguiendo este formato:
{"hobby":"...","title":"...","description":"...","minutes":10,"place":"...","steps":["...","...","..."]}"""


def delay(headers: httpx.Headers, now: float) -> float:
    value = headers.get("retry-after", "").strip()
    if re.fullmatch(r"[0-9]{1,10}", value):
        return int(value)
    try:
        seconds = parsedate_to_datetime(value).timestamp() - now
        if seconds > 0:
            return seconds
    except (ValueError, TypeError, OverflowError, OSError):
        pass
    duration = headers.get("x-ratelimit-reset-tokens", "").strip()
    if re.fullmatch(r"(?:[0-9]{1,9}(?:\.[0-9]+)?(?:ms|s|m|h))+", duration):
        units = {"ms": 0.001, "s": 1, "m": 60, "h": 3600}
        return (
            sum(
                float(n) * units[u]
                for n, u in re.findall(r"([0-9.]+)(ms|s|m|h)", duration)
            )
            or 60
        )
    return 60


async def read_draft(response: httpx.Response, keys: tuple[str, ...]) -> Draft:
    body = bytearray()
    if response.headers.get("content-encoding", "identity").lower() != "identity":
        raise ValueError("unexpected encoding")
    async for chunk in response.aiter_bytes():
        if len(body) + len(chunk) > 65536:
            raise ValueError("oversized response")
        body.extend(chunk)
    choice = json.loads(body)["choices"][0]
    content = (
        choice["message"]["content"].strip().removeprefix("```json").strip("` \n\r\t")
    )
    draft = Draft.model_validate_json(content)
    clean = draft.model_dump_json()
    if "nvapi-" in clean.lower() or any(key in clean for key in keys):
        raise ValueError("unsafe response")
    return draft


class Nvidia:
    def __init__(
        self,
        client: httpx.AsyncClient,
        keys: tuple[str, ...],
        models: tuple[str, ...],
        clock=time.time,
    ):
        self.client = client
        self.keys = keys
        self.models = models
        self.clock = clock
        self.preferred = 0
        self.until = dict.fromkeys(models, 0.0)

    async def generate(self, day: str, interests: list[str]) -> Draft:
        # No identity, free-form input, photos or completion history in this payload.
        messages = [
            {"role": "system", "content": INSTRUCTIONS},
            {
                "role": "user",
                "content": json.dumps(
                    {"day": day, "interests": interests}, ensure_ascii=False
                ),
            },
        ]
        for model in self.models:
            if self.until[model] > self.clock():
                continue
            payload = {
                "model": model,
                "stream": False,
                "temperature": 0.8,
                "max_tokens": 600,
                "messages": messages,
            }
            if model.startswith("nvidia/nemotron-3.5-"):
                payload.update(
                    chat_template_kwargs={"enable_thinking": False},
                    response_format={"type": "json_object"},
                )
            start = self.preferred
            for i in range(len(self.keys)):
                slot = (start + i) % len(self.keys)
                headers = {
                    "Authorization": "Bearer " + self.keys[slot],
                    "Accept-Encoding": "identity",
                }
                async with self.client.stream(
                    "POST",
                    ENDPOINT,
                    json=payload,
                    headers=headers,
                    follow_redirects=False,
                ) as response:
                    if response.status_code in (401, 403):
                        continue
                    if response.status_code == 429:
                        now = self.clock()
                        self.until[model] = max(
                            self.until[model], now + delay(response.headers, now)
                        )
                        break
                    if response.status_code != 200:
                        raise RuntimeError("generation failed")
                    self.preferred = slot
                    return await read_draft(response, self.keys)
            else:
                raise RuntimeError("authorization failed")
        raise RuntimeError("no available model")
