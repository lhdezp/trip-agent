# Truck Load Analyzer — Idea del proyecto

## 1. Objetivo

Desarrollar una aplicación que analice ofertas de transporte de carga de Estados Unidos a partir de capturas de pantalla de plataformas Load Board.

El usuario proporciona:

- Una captura de la oferta de carga.
- Su ubicación actual.

El consumo de combustible se estima con un rendimiento fijo de 5 MPG.

La aplicación extrae la información de la carga, obtiene datos geográficos, calcula rutas y costes, consulta información del combustible, del mercado y del clima, y finalmente genera un análisis que ayude al transportista a decidir si debe aceptar, negociar o rechazar la oferta.

El resultado debe incluir precios sugeridos para negociar con el broker, argumentos en inglés, riesgos y una indicación de la calidad de los datos utilizados.

## 2. Interfaces de entrada y formato de respuesta

La aplicación tendrá dos interfaces:

### API REST

Recibirá la captura y la ubicación actual. La ubicación se enviará como coordenadas o como información de ubicación que la aplicación pueda resolver.

La respuesta será un JSON estructurado con todas las secciones del análisis.

### Bot de Telegram

Recibirá la captura. La ubicación se obtendrá cuando el usuario comparta su ubicación mediante Telegram o se utilizará una ubicación que haya proporcionado previamente.

La respuesta será un mensaje de texto plano, listo para presentarse directamente en Telegram.

### Selección del formato

El tipo de respuesta se determinará al comienzo del flujo, según la interfaz que haya iniciado la solicitud:

- REST: respuesta JSON.
- Telegram: respuesta en texto plano.

El formato final no debe depender de una decisión posterior de Gemini. Los datos intermedios se manejarán de forma estructurada para que puedan utilizarse en ambos formatos.

## 3. Flujo de procesamiento

El flujo se implementará con **LangGraph**. Cada etapa de recopilación, cálculo o generación será un nodo del flujo y utilizará una herramienta (`tool`) asociada a la integración o funcionalidad que corresponda.

Las herramientas contendrán las llamadas a los proveedores externos y los cálculos necesarios. Los nodos coordinarán su ejecución y pasarán los resultados a la siguiente etapa.

### Paso 1 — Extraer los datos de la carga

**Proveedor: Google Gemini (visión)**

Gemini recibirá la captura de pantalla y extraerá los datos que pueda identificar.

La respuesta de esta etapa siempre será un JSON estructurado. Los campos pueden variar según la información visible en la captura, pero **el origen y el destino son datos obligatorios** para continuar con el análisis geográfico.

Datos que se intentarán extraer:

- Millas cargadas, vacías y totales, si aparecen en la oferta.
- Paradas: tipo (pickup/delivery), ciudad, estado, ZIP y ventana de tiempo.
- Peso (lbs) y cantidad de piezas.
- Tipo de equipo o camión.
- Requisito de conductor individual o equipo (solo/team).
- Indicador DIRECT.
- Requisitos de liftgate y pallet jack.
- Cantidad de pickups y drops.
- Precio publicado.
- Broker.
- Post ID.
- Notas u otras condiciones relevantes.

Los campos que no aparezcan o no puedan identificarse no se inventarán: se marcarán como desconocidos o no disponibles.

Si Gemini no puede identificar el origen o el destino, el flujo no debe continuar con cálculos que dependan de esos datos. Debe devolver un error de entrada claro.

### Paso 2 — Geolocalizar los puntos

**Proveedor: Geoapify (geocodificación)**

Se obtendrán las coordenadas geográficas (latitud y longitud) de:

- La ubicación actual del camión.
- El origen de la carga (pickup).
- El destino de la carga (delivery).

Para la geolocalización se utilizarán los datos disponibles de ciudad, estado y ZIP extraídos de la captura, además de la ubicación actual recibida por la interfaz.

Si una ubicación no se puede resolver de forma fiable, se registrará como dato no disponible y no se utilizarán coordenadas inventadas.

### Paso 3 — Calcular rutas, distancias y peajes

**Proveedor: Geoapify (rutas)**

Con las coordenadas obtenidas se calcularán las distancias por carretera y, cuando el servicio lo permita, los peajes correspondientes.

Como mínimo, se necesitan estos trayectos:

- Ubicación actual del camión → origen de la carga: millas vacías hasta el pickup.
- Origen de la carga → destino de la carga: distancia del transporte.

Se utilizarán las distancias por carretera devueltas por el servicio para los cálculos de costes y tiempos, no la distancia en línea recta.

Si Geoapify no devuelve una ruta, el sistema podrá calcular una distancia aproximada mediante Haversine como respaldo. Esta estimación debe identificarse claramente como aproximada y no debe presentarse como distancia por carretera ni utilizarse para afirmar que se conocen los peajes.

### Paso 4 — Consultar combustible y mercado

**Proveedores: EIA y Freight Data Watch**

Se recopilará la información necesaria para evaluar los costes de combustible y las condiciones del mercado relacionadas con la carga.

**EIA — Diésel**

- Consultar el precio del diésel disponible para los estados relevantes del recorrido, especialmente origen y destino.
- Utilizar el precio correspondiente para calcular el coste estimado de combustible.
- Identificar el período y la cobertura geográfica del dato recibido.
- Si no existe un dato estatal disponible, no presentarlo como si lo fuera; indicar la cobertura real del dato utilizado.

**Freight Data Watch — Mercado**

Consultar los indicadores disponibles que sean relevantes para la carga y sus ubicaciones, incluyendo, cuando la API los proporcione:

- Tarifas o referencias de mercado.
- Tendencia de demanda.
- Disponibilidad de cargas.
- Volumen o indicadores de oferta de cargas.
- Información de zonas o rutas relevantes.
- Datos por tipo de equipo, cuando estén disponibles.

Se utilizarán los datos disponibles para evaluar tanto la zona de origen como la zona de entrega. No se supondrá que existe una tarifa específica por ruta o por estado si el proveedor no la ofrece.

### Paso 5 — Consultar el clima

**Proveedor: NOAA / National Weather Service (NWS)**

Se consultarán las alertas meteorológicas activas que puedan afectar al trayecto entre el origen y el destino.

El resultado incluirá, cuando esté disponible:

- Tipo de alerta.
- Área afectada.
- Vigencia de la alerta.
- Descripción o riesgo asociado.

Las alertas deben relacionarse con el recorrido siempre que sea posible. Si no se puede determinar si una alerta afecta a la ruta, se presentará como información de la zona consultada y no como una afectación confirmada del trayecto.

### Paso 6 — Calcular los valores operativos y económicos

**Responsable: Python (herramientas de cálculo del proyecto)**

Los cálculos numéricos se realizarán mediante Python, utilizando los datos extraídos y recopilados en los pasos anteriores.

Como mínimo, se calcularán los valores necesarios para el análisis:

- Millas vacías hasta el pickup.
- Millas cargadas de la ruta.
- Millas totales consideradas para la operación.
- Coste estimado de combustible, usando un rendimiento fijo de 5 MPG y el precio de diésel disponible.
- Coste de peajes, si el proveedor devuelve ese dato.
- Tiempo estimado de recorrido, cuando existan datos suficientes.
- Valores de precio por milla total y por milla cargada para los precios que se evalúen.

Los cálculos deben distinguir entre datos reales proporcionados por servicios, datos extraídos de la captura, datos estimados y datos que no están disponibles.

No se debe sustituir un dato faltante por un valor inventado. Si un cálculo no puede realizarse por falta de información, se marcará como no disponible y se explicará su impacto en la calidad del análisis.

### Paso 7 — Generar el análisis final

**Proveedor: Google Gemini**

Gemini recibirá:

- Los datos de la carga extraídos en el paso 1.
- La ubicación actual y las coordenadas obtenidas.
- Las rutas, distancias y peajes disponibles.
- Los precios de diésel.
- Los indicadores de mercado.
- Las alertas meteorológicas.
- Los resultados de los cálculos realizados mediante Python.
- El formato de respuesta solicitado por la interfaz.

A partir de esta información, Gemini elaborará la evaluación, las recomendaciones y la presentación final.

Gemini no debe inventar datos de proveedores ni modificar los resultados numéricos calculados por Python. Su función será interpretar la información, evaluar condiciones y riesgos, formular recomendaciones y redactar el resultado.

## 4. Datos de salida

El análisis final tendrá las siguientes secciones.

### 4.1. Datos de la carga

- Millas cargadas, vacías y totales.
- Paradas: tipo (pickup/delivery), ciudad, estado, ZIP y ventana de tiempo.
- Peso en libras y cantidad de piezas.
- Tipo de camión o equipo.
- Tipo de conductor requerido (solo/team).
- Indicador DIRECT.
- Requisitos de liftgate y pallet jack.
- Cantidad de pickups y drops.
- Precio publicado.
- Broker.
- Post ID.
- Notas y condiciones relevantes.

Se indicará cuando un dato no esté presente en la captura o no haya podido extraerse.

### 4.2. Negociación

- Tres niveles de precio sugerido, identificados como verde ("Empieza aquí"), amarillo ("Buen precio") y rojo ("No bajes de aquí").
- Precio por milla total.
- Precio por milla cargada.
- Precio recomendado para solicitar al broker.
- Frases en inglés para justificar la solicitud de un mejor precio.

Cada nivel de precio se calcula como `rate × millas totales` usando rates por defecto de 2.50, 2.25 y 2.00 USD por milla, más los cargos extra: 75 USD por parada adicional a la primera recogida y entrega, y 100 USD por liftgate. Los datos de mercado se muestran al usuario como referencia, pero no entran en el cálculo ni modifican los precios.

### 4.3. Análisis mediante semáforo

Se evaluarán los factores disponibles y se mostrarán con indicadores verde, amarillo o rojo:

- Millas cargadas y vacías.
- Precio del diésel y coste estimado de combustible.
- Peajes.
- Peso: ligero, normal o pesado.
- Tiempo estimado y posibilidad de llegar a la cita.
- Paradas extra y su costo.
- Condiciones del mercado en la zona de entrega (solo contexto visual).
- Extras y requisitos especiales.
- Condición DIRECT.
- Otros riesgos operativos relevantes.

También se mostrarán alertas específicas cuando correspondan:

- Se requiere TEAM.
- La zona de entrega presenta baja disponibilidad de cargas.
- La cita ya venció.
- Existe riesgo de no llegar a la ventana de tiempo.
- Hay otros requisitos o condiciones que puedan afectar la operación.

El semáforo debe explicar brevemente el motivo de cada indicador. No se asignará un estado favorable o desfavorable cuando no existan datos suficientes para evaluarlo.

### 4.4. Clima y tráfico

- Alertas meteorológicas activas que puedan afectar la ruta.
- Descripción del riesgo y vigencia, cuando estén disponibles.
- Enlace para consultar el tráfico en vivo y la ruta en un servicio de mapas.

El enlace de tráfico será una referencia externa para que el usuario pueda consultar las condiciones actuales. No se asumirá que el sistema dispone de datos de tráfico en tiempo real si no se ha integrado un proveedor que los suministre.

### 4.5. Calidad de datos

Se incluirá un apartado `data_quality` que indique:

- Qué fuentes o servicios fallaron.
- Qué información no pudo obtenerse.
- Qué cálculos o partes del análisis se vieron afectados.
- Si se utilizó algún dato aproximado o alternativo.

La calidad de datos permitirá al usuario saber qué partes del análisis son fiables y cuáles deben tomarse con precaución.

## 5. Entrega de resultados

El flujo terminará preparando la respuesta según la interfaz que inició la solicitud:

- **API REST:** devolverá un JSON estructurado con las secciones de datos de carga, negociación, semáforo, clima/tráfico y calidad de datos.
- **Telegram:** devolverá un texto plano, organizado y legible, con las mismas secciones y la información relevante para el usuario.

Ambas respuestas deben representar el mismo análisis. Solo cambiará el formato de presentación.

## 6. Arquitectura y organización del flujo

El proyecto utilizará Python y LangGraph para coordinar el proceso.

- Cada etapa del flujo será un nodo de LangGraph.
- Cada nodo utilizará la herramienta correspondiente para realizar su tarea.
- Las herramientas encapsularán las llamadas a Gemini, Geoapify, EIA, Freight Data Watch, NWS y los cálculos Python.
- La API REST y el bot de Telegram serán interfaces de entrada y salida; no contendrán reglas de negocio ni cálculos.
- Ambas interfaces iniciarán el mismo flujo central y le indicarán el formato de respuesta requerido.

El flujo tendrá dos intervenciones de Gemini claramente diferenciadas:

1. **Extracción:** recibe la imagen y devuelve los datos identificados en JSON.
2. **Análisis final:** recibe los datos extraídos, los datos externos y los cálculos Python, y genera el resultado solicitado.

## 7. Persistencia

En esta primera versión no se almacenarán las cargas analizadas ni se mantendrá un historial de resultados. La aplicación procesará cada solicitud y devolverá su respuesta.

## 8. Criterios generales

- No inventar información que no aparezca en la captura o que no haya sido proporcionada por los servicios.
- Diferenciar datos extraídos, datos externos, cálculos y estimaciones.
- No presentar una distancia Haversine como distancia real por carretera.
- No presentar datos de mercado nacionales o generales como si fueran específicos de una ruta.
- Informar los fallos de proveedores y su impacto en el resultado.
- Mantener un único flujo de análisis compartido por REST y Telegram.
- Mantener los cálculos numéricos en Python y utilizar Gemini para la extracción, interpretación, evaluación y redacción.
