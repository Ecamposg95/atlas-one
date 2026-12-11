"""
DOMAIN: Centro de impresión — qué impresoras tiene cada computadora y su papel.

Cada PC de tienda es una *estación* (identificada por el `X-Device-ID` que el
navegador ya manda). La estación guarda sus impresoras por rol (tickets,
etiquetas) con la cola del agente local y la especificación del papel. Vive en
el servidor para que no se pierda al borrar el navegador y para que la oficina
pueda configurarla a distancia.

Diseño: docs/impresion/centro-de-impresion.md
"""
