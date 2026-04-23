# SofiaCode — Asistente Académico con IA

Plataforma de tutoría inteligente para aprender **JavaScript**, con chat de texto, clase de voz en tiempo real y un motor **RAG** (Retrieval-Augmented Generation) que ancla las respuestas del modelo en un dataset propio almacenado en MySQL.

---

## Arquitectura general

```mermaid
graph TB
    subgraph Cliente["🖥️ Navegador (Chrome / Edge)"]
        UI[Dashboard HTML/JS]
        SR[Web Speech API\nReconocimiento de voz]
        AP[Audio Player\nReproducción TTS]
    end

    subgraph Servidor["🐍 Flask + Flask-SocketIO"]
        APP[app.py\nRutas HTTP + WebSocket]
        RAG[rag_service.py\nMotor RAG]
        AI[ai_service.py\nLLM + TTS]
    end

    subgraph Datos["🗄️ Capa de datos"]
        MYSQL[(MySQL\nasistente_academico)]
        CHROMA[(ChromaDB\nvectores de embeddings)]
        LM[LM Studio\nModelo local LLM]
        EDGE[Edge TTS\nVoz Microsoft]
    end

    UI -- HTTP REST --> APP
    UI -- WebSocket / Socket.IO --> APP
    SR -- texto transcrito --> APP
    APP -- respuesta + audio --> AP

    APP --> RAG
    APP --> AI
    RAG -- búsqueda semántica --> CHROMA
    RAG -- leer Q&A --> MYSQL
    AI -- prompt --> LM
    AI -- texto --> EDGE
```

---

## Stack tecnológico

| Capa | Tecnología |
|---|---|
| Backend | Python 3.12 + Flask 3.1 |
| Tiempo real | Flask-SocketIO 5.5 |
| Base de datos | MySQL 8 |
| Embeddings | sentence-transformers `paraphrase-multilingual-MiniLM-L12-v2` |
| Base vectorial | ChromaDB (persistente en disco) |
| Modelo LLM | LM Studio (local) — `gemma-3-4b-it-qat` |
| Voz (TTS) | Edge TTS — voz `es-MX-DaliaNeural` |
| Frontend | HTML5 + Vanilla JS + Bootstrap 5 |
| Editor de código | Ace Editor (modo JavaScript) |

---

## Motor RAG — cómo funciona

> RAG (Retrieval-Augmented Generation) hace que el modelo **no responda solo con lo que sabe de su entrenamiento**, sino usando información real extraída de tu propia base de datos.

### Flujo completo cuando el alumno hace una pregunta

```mermaid
sequenceDiagram
    actor Alumno
    participant App as app.py
    participant RAG as rag_service.py
    participant Chroma as ChromaDB
    participant MySQL as MySQL
    participant LLM as LM Studio (LLM)

    Alumno->>App: "¿cómo guardo datos en JavaScript?"

    Note over App,RAG: Paso 1 — Recuperación semántica (RAG)
    App->>RAG: buscar("¿cómo guardo datos en JavaScript?")
    RAG->>RAG: Genera embedding de la pregunta\n[0.23, -0.87, 0.41, ...]
    RAG->>Chroma: query(embedding, top_k=4)
    Chroma-->>RAG: fragmentos más similares por coseno:\n"qué es una variable"\n"diferencia let const var"\n"tipos de datos"
    RAG-->>App: contexto relevante

    Note over App,LLM: Paso 2 — Generación aumentada
    App->>MySQL: últimas 5 preguntas del historial
    MySQL-->>App: historial de conversación
    App->>LLM: prompt = SYSTEM_PROMPT\n+ contexto RAG\n+ historial\n+ pregunta del alumno
    LLM-->>App: respuesta generada

    App-->>Alumno: respuesta + audio TTS
```

### Sin RAG vs Con RAG

```mermaid
flowchart LR
    subgraph sinRAG["❌ Sin RAG"]
        P1[Pregunta del alumno] --> M1[Modelo LLM\nsolo con entrenamiento]
        M1 --> R1[Puede alucinar\nRespuesta genérica]
    end

    subgraph conRAG["✅ Con RAG"]
        P2[Pregunta del alumno] --> E[Embedding\nvector numérico]
        E --> B[ChromaDB\nbúsqueda por similitud coseno]
        B --> C[Top 4 fragmentos\nrelevantes de MySQL]
        C --> M2[Modelo LLM\n+ contexto real]
        M2 --> R2[Respuesta precisa\nanclada en tu dataset]
    end
```

### Dónde se activa el RAG en el código

El RAG se invoca en **dos puntos exactos** — siempre que el modelo necesita responder al alumno:

```mermaid
flowchart TD
    A1[POST /api/chat\nChat de texto] --> CI
    A2[WebSocket: voice_message\nClase de voz] --> CI

    CI["consultar_ia(pregunta)"] --> BD["buscar_en_dataset(pregunta)"]
    BD --> RS["rag_service.buscar(pregunta)\n🔍 Búsqueda semántica en ChromaDB"]
    RS --> CTX[Contexto recuperado]
    CTX --> PROMPT[Prompt enriquecido\npara el LLM]

    style RS fill:#1f6feb,color:#fff
    style CTX fill:#238636,color:#fff
```

> El saludo inicial (`/api/saludar`) y la selección de tema (`/api/iniciar_tema`) **no usan RAG** porque no requieren buscar en el dataset — usan directamente el system prompt o la explicación del tema.

---

## Flujo de la clase de voz (WebSocket)

```mermaid
sequenceDiagram
    actor Alumno
    participant Browser as Navegador
    participant Socket as Flask-SocketIO
    participant App as app.py
    participant TTS as Edge TTS

    Alumno->>Browser: Presiona "Empezar la clase"
    Browser->>Socket: connect()
    Socket-->>Browser: connected ✓

    loop Interacción alumno ↔ Profesora Sofía
        Alumno->>Browser: Presiona micrófono y habla
        Browser->>Browser: Web Speech API\ntranscribe voz → texto
        Browser->>Socket: emit("voice_message", {text, tema})

        Socket->>App: handle_voice_message()
        App->>App: RAG + historial + consultar_ia()
        App->>TTS: generar_audio_base64(respuesta)
        TTS-->>App: audio MP3 en base64

        App->>Socket: emit("ai_response", {text, audio})
        Socket-->>Browser: recibe respuesta
        Browser->>Browser: reproduce audio\nmuestra transcripción
    end

    Alumno->>Browser: Presiona "Terminar"
    Browser->>Socket: disconnect()
```

---

## Base de datos MySQL

```mermaid
erDiagram
    estudiantes {
        int id PK
        varchar nombre
        varchar email
        varchar username
        varchar password
        varchar nivel
        int preguntas_totales
        datetime fecha_registro
    }

    aprendizaje_temas {
        int id PK
        varchar nombre
        varchar icono
        varchar nivel
        text explicacion_base
        text codigo_ejemplo
    }

    aprendizaje_dataset {
        int id PK
        int tema_id FK
        text pregunta_frecuente
        text respuesta_maestra
    }

    chat_historial {
        int id PK
        int estudiante_id FK
        text pregunta
        text respuesta
        varchar tema
        datetime fecha
    }

    codigo_guardado {
        int id PK
        int estudiante_id FK
        varchar titulo
        text codigo
        varchar lenguaje
        datetime fecha
    }

    estudiantes ||--o{ chat_historial : "tiene"
    estudiantes ||--o{ codigo_guardado : "guarda"
    aprendizaje_temas ||--o{ aprendizaje_dataset : "contiene"
```

### Dataset cargado

- **8 temas** de JavaScript (Básico → Intermedio → Avanzado)
- **55 pares Q&A** distribuidos por tema
- **8 explicaciones de temas** como contexto adicional
- **Total: 63 fragmentos vectorizados** en ChromaDB

---

## Estructura del proyecto

```
asistenciaacademica/
├── app.py                  # Servidor Flask — rutas HTTP + WebSocket
├── ai_service.py           # Cliente LLM (LM Studio) + TTS (Edge TTS)
├── rag_service.py          # Motor RAG — embeddings + ChromaDB
├── requirements.txt        # Dependencias Python
├── chroma_db/              # Vectores persistidos (generado automático)
│   └── chroma.sqlite3
├── static/
│   └── code.png            # Logo
└── templates/
    ├── login.html
    └── dashboard.html      # UI principal (chat + editor + clase de voz)
```

---

## Instalación y ejecución

### Requisitos previos

- Python 3.12+
- MySQL 8 con la base de datos `asistente_academico`
- Node.js (para ejecutar código JavaScript en el editor)
- LM Studio corriendo en `localhost:1234` con el modelo `gemma-3-4b-it-qat`
- Chrome o Edge (para el reconocimiento de voz)

### Pasos

```bash
# 1. Instalar dependencias
pip install -r requirements.txt

# 2. Arrancar el servidor
python app.py
```

> La primera vez que arranque, el RAG descargará el modelo de embeddings (~420 MB desde HuggingFace) y generará los vectores automáticamente. Las siguientes veces carga en menos de 2 segundos.

Abrir en el navegador: **http://localhost:5000**

---

## API endpoints

| Método | Ruta | Descripción | Usa RAG |
|---|---|---|---|
| GET | `/` | Redirección según sesión | — |
| GET/POST | `/login` | Autenticación | — |
| GET | `/logout` | Cerrar sesión | — |
| GET | `/dashboard` | Panel principal | — |
| GET | `/api/saludar` | Saludo inicial del profesor | No |
| POST | `/api/chat` | Mensaje de chat de texto | **Sí** |
| POST | `/api/audio` | Generar audio TTS | — |
| POST | `/api/ejecutar` | Ejecutar código JavaScript | — |
| GET | `/api/tema_ejemplo/<id>` | Cargar ejemplo de un tema | — |
| POST | `/api/iniciar_tema` | Profesor inicia clase de un tema | No |
| POST | `/api/guardar_codigo` | Guardar código del editor | — |
| GET | `/api/mis_codigos` | Listar códigos guardados | — |
| GET | `/api/cargar_codigo/<id>` | Cargar un código por ID | — |
| DELETE | `/api/eliminar_codigo/<id>` | Eliminar un código guardado | — |
| POST | `/api/repoblar_rag` | Reconstruir ChromaDB desde MySQL | — |
| WS | `voice_message` | Mensaje de voz (WebSocket) | **Sí** |

---

## Cómo funciona el RAG internamente

```mermaid
flowchart LR
    subgraph Carga["Carga inicial (una sola vez)"]
        M[(MySQL\n55 Q&A + 8 temas)] --> ST[sentence-transformers\ngenera 63 embeddings]
        ST --> CH[(ChromaDB\nchroma.sqlite3)]
    end

    subgraph Consulta["Cada pregunta del alumno"]
        Q[Pregunta] --> QE[Embedding\nde la pregunta]
        QE --> SIM[Similitud coseno\ncontra los 63 vectores]
        SIM --> TOP[Top 4 fragmentos\nmás relevantes]
        TOP --> CTX[Contexto\nal prompt]
    end

    CH --> SIM
```

El umbral mínimo de similitud es **0.35** — fragmentos menos relevantes se descartan para no contaminar el prompt con información irrelevante.

---

## Diagrama de Arquitectura Ampliado

El siguiente diagrama muestra todas las capas del sistema, incluyendo la capa de evaluación RAG añadida en la última versión:

```mermaid
graph TB
    subgraph Cliente["Navegador (Chrome / Edge)"]
        direction LR
        UI[Dashboard\nHTML + JS]
        SR[Web Speech API\nSTT]
        AP[Audio Player\nTTS playback]
    end

    subgraph Servidor["Flask 3.1 + Flask-SocketIO"]
        direction TB
        APP[app.py\nRutas HTTP + WebSocket]

        subgraph RAGEngine["Motor RAG — rag_service.py"]
            CHK[_chunk_text\nCHUNK_SIZE=300 / OVERLAP=50]
            EMB[SentenceTransformer\nparaphrase-multilingual-MiniLM-L12-v2]
            QRY[buscar\nTOP_K=4 / threshold=0.35]
        end

        subgraph AIEngine["Motor IA — ai_service.py"]
            LLM_C[llamar_modelo\nHTTP → LM Studio]
            TTS_C[generar_audio_base64\nedge-tts]
        end

        MET[Métricas RAG\n_guardar_metrica_rag]
    end

    subgraph Datos["Capa de datos"]
        MYSQL[(MySQL\nasistente_academico)]
        CHROMA[(ChromaDB\nchroma.sqlite3)]
        RAG_TB[(rag_evaluacion\nmétricas por consulta)]
        LM[LM Studio\ngemma-3-4b-it-qat]
        EDGE[Edge TTS\nes-MX-DaliaNeural]
    end

    UI -- REST /api/chat --> APP
    UI -- WebSocket voice_message --> APP
    SR -- texto transcrito --> APP
    APP -- respuesta + audio --> AP

    APP --> RAGEngine
    APP --> AIEngine
    APP --> MET

    CHK --> EMB
    EMB --> CHROMA
    QRY --> CHROMA

    RAGEngine -- contexto --> APP
    AIEngine -- respuesta --> APP
    MET --> RAG_TB

    RAGEngine -- ingesta inicial --> MYSQL
    APP -- historial --> MYSQL
    LLM_C --> LM
    TTS_C --> EDGE
```

### Flujo de datos por consulta

```mermaid
sequenceDiagram
    actor A as Alumno
    participant APP as app.py
    participant RAG as rag_service
    participant CH as ChromaDB
    participant LM as LM Studio
    participant DB as MySQL

    A->>APP: pregunta (chat o voz)
    APP->>DB: SELECT últimas 5 del historial
    DB-->>APP: historial[]

    APP->>RAG: buscar(pregunta)
    RAG->>RAG: encode(pregunta) → vector
    RAG->>CH: query(vector, n=4)
    CH-->>RAG: top-4 chunks + distancias
    RAG-->>APP: {contexto, fragmentos[], metricas{}}

    APP->>LM: SYSTEM_PROMPT + contexto RAG + historial + pregunta
    LM-->>APP: respuesta generada

    APP->>DB: INSERT chat_historial
    APP->>DB: INSERT rag_evaluacion (3 métricas)
    APP-->>A: {respuesta, fragmentos[], metricas{}}
```

---

## Reporte Técnico

### 1. Dataset

El dataset fue construido específicamente para el dominio de JavaScript y está almacenado en MySQL en dos tablas relacionadas.

#### Estructura

| Tabla | Registros | Descripción |
|---|---|---|
| `aprendizaje_temas` | 8 | Temas del curso con nombre, ícono, nivel y explicación base |
| `aprendizaje_dataset` | 55 | Pares pregunta frecuente → respuesta maestra |

#### Distribución por nivel

| Nivel | Temas | Q&A aprox. |
|---|---|---|
| Básico | Variables, Tipos de Datos, Operadores, Condicionales | 28 |
| Intermedio | Funciones, Arrays, Objetos | 20 |
| Avanzado | DOM, Eventos | 7 |

#### Construcción del índice vectorial

```
55 Q&A  →  _chunk_text()  →  55–60 chunks  ─┐
 8 temas →  _chunk_text()  →   8 chunks     ─┴→  ChromaDB  (≈63 vectores)
```

Cada par Q&A se concatena como `"pregunta. respuesta"` antes de ser fragmentado. Los textos cortos (≤ 300 caracteres) producen un único chunk; los más largos generan chunks con solapamiento de 50 caracteres.

#### Ejemplo de registro

```
Pregunta: ¿Cuál es la diferencia entre let, const y var?
Respuesta: let y const tienen scope de bloque mientras que var tiene scope de función.
           const no puede ser reasignada, let sí. Se recomienda usar const por defecto
           y let cuando necesites reasignar. Evita var en código moderno.
Tema: Variables
Fuente: Q&A — Variables
```

---

### 2. Decisiones Técnicas

#### 2.1 Modelo de embeddings — `paraphrase-multilingual-MiniLM-L12-v2`

| Criterio | Decisión |
|---|---|
| Idioma | Multilingüe: soporta español de forma nativa sin ajuste fino |
| Tamaño | ~420 MB — ejecutable en CPU sin GPU |
| Rendimiento | 12 capas transformer, dimensión 384, buena calidad semántica para Q&A cortos |
| Alternativas descartadas | `all-MiniLM-L6-v2` (solo inglés), `text-embedding-ada-002` (requiere API de pago) |

#### 2.2 Base vectorial — ChromaDB

| Criterio | Decisión |
|---|---|
| Modo | `PersistentClient` en disco (`./chroma_db`) — no requiere servidor separado |
| Métrica | Coseno (`hnsw:space: cosine`) — invariante a la magnitud del vector |
| Escala | Suficiente para ≤ 10 000 chunks sin degradación perceptible |
| Alternativas descartadas | Pinecone (requiere cuenta cloud), Weaviate (overhead de Docker), FAISS (sin persistencia nativa) |

#### 2.3 Parámetros de chunking

```
CHUNK_SIZE    = 300   caracteres
CHUNK_OVERLAP = 50    caracteres
```

- **300 chars**: suficiente para incluir una pregunta y su respuesta corta en un solo chunk, sin superar el límite de tokens del modelo de embeddings.
- **50 chars de solapamiento**: preserva el contexto entre chunks cuando una respuesta excede los 300 caracteres, evitando cortes abruptos en oraciones.

#### 2.4 Umbral y top-K

```
SIMILARITY_THRESHOLD = 0.35
TOP_K                = 4
```

- **0.35** fue seleccionado empíricamente: en español las similitudes semánticas tienden a ser más bajas que en inglés para el mismo modelo; un umbral de 0.5 descartaba fragmentos genuinamente relevantes.
- **TOP_K = 4** limita el contexto inyectado al prompt a ~4 respuestas cortas, lo que no satura el ventana de contexto del LLM local (Gemma 3 4B, 4096 tokens).

#### 2.5 LLM local — LM Studio con Gemma 3 4B

Elegido por privacidad de datos (todo corre en local), sin costo por token y sin latencia de red. El modelo es suficiente para respuestas educativas de dominio acotado.

#### 2.6 TTS — Edge TTS `es-MX-DaliaNeural`

Gratuito, sin API key, voz natural en español de México. Se genera en el servidor como MP3 en base64 y se reproduce directamente en el navegador, evitando archivos temporales.

---

### 3. Métricas RAG

Por cada consulta al motor RAG se calculan tres métricas y se persisten en la tabla `rag_evaluacion`.

#### 3.1 Definición

| Métrica | Fórmula | Interpretación |
|---|---|---|
| `fragmentos_recuperados` | Conteo de chunks con similitud ≥ 0.35 | Cuánto contexto relevante existe en el dataset para esta pregunta |
| `similitud_promedio` | `Σ similitud_i / TOP_K` (sobre todos los candidatos, no solo los válidos) | Qué tan cerca semánticamente está el dataset de la pregunta formulada |
| `tasa_precision` | `fragmentos_recuperados / TOP_K` | Proporción de candidatos que superaron el umbral de calidad |

#### 3.2 Tabla de persistencia

```sql
CREATE TABLE rag_evaluacion (
    id                     INT AUTO_INCREMENT PRIMARY KEY,
    estudiante_id          INT,
    pregunta               TEXT,
    fragmentos_recuperados INT     DEFAULT 0,
    similitud_promedio     FLOAT   DEFAULT 0,
    tasa_precision         FLOAT   DEFAULT 0,
    fecha                  DATETIME DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (estudiante_id) REFERENCES estudiantes(id)
);
```

#### 3.3 Endpoint de consulta

```
GET /api/metricas_rag
```

Devuelve:

```json
{
  "resumen": {
    "total_consultas": 42,
    "avg_fragmentos": 2.8,
    "avg_similitud": 0.5123,
    "avg_precision": 0.7000
  },
  "historial": [
    {
      "pregunta": "¿qué es una función flecha?",
      "fragmentos_recuperados": 3,
      "similitud_promedio": 0.6241,
      "tasa_precision": 0.75,
      "fecha": "22/04/2026 14:32"
    }
  ]
}
```

#### 3.4 Visualización en la UI

Cada respuesta de la Profesora Sofía muestra un botón colapsable **"Ver fuentes RAG (N) · similitud X"** que despliega las tarjetas de los fragmentos recuperados, con la fuente y un badge de color según la similitud:

| Color | Rango | Significado |
|---|---|---|
| Verde | ≥ 0.65 | Alta relevancia semántica |
| Amarillo | 0.45 – 0.64 | Relevancia moderada |
| Rojo | < 0.45 | Relevancia baja (pero superó el umbral) |

---

### 4. Comparaciones

#### 4.1 Sin RAG vs Con RAG

| Aspecto | Sin RAG | Con RAG |
|---|---|---|
| Fuente del conocimiento | Solo pesos del LLM (entrenamiento previo) | Dataset propio en MySQL + LLM |
| Riesgo de alucinación | Alto — el modelo inventa si no sabe | Bajo — respuesta anclada en fragmentos reales |
| Respuestas sobre JS específico | Genéricas | Basadas en el contenido del curso |
| Latencia adicional | 0 ms | ~50–150 ms (embedding + búsqueda vectorial) |
| Actualizable sin reentrenar | No | Sí — `/api/repoblar_rag` reconstruye el índice |

#### 4.2 Efecto del umbral de similitud

```mermaid
xychart-beta
    title "Fragmentos recuperados según umbral (pregunta: ¿qué es una variable?)"
    x-axis ["0.20", "0.35", "0.50", "0.65", "0.80"]
    y-axis "Fragmentos recuperados" 0 --> 4
    bar [4, 3, 2, 1, 0]
```

| Umbral | Fragmentos | Observación |
|---|---|---|
| 0.20 | 4/4 | Incluye fragmentos irrelevantes, contamina el prompt |
| **0.35** | **3/4** | **Balance óptimo para el dataset actual** |
| 0.50 | 2/4 | Pierde algunos fragmentos relevantes en español |
| 0.65 | 1/4 | Muy estricto, frecuentemente devuelve contexto vacío |
| 0.80 | 0/4 | El LLM opera sin contexto RAG |

#### 4.3 Modelos de embeddings comparados

| Modelo | Idioma | Tamaño | Similitud típica (ES) | Velocidad |
|---|---|---|---|---|
| `paraphrase-multilingual-MiniLM-L12-v2` | Multilingüe | 420 MB | 0.45 – 0.72 | ~80 ms/batch |
| `all-MiniLM-L6-v2` | Solo inglés | 80 MB | 0.20 – 0.38 | ~30 ms/batch |
| `paraphrase-multilingual-mpnet-base-v2` | Multilingüe | 970 MB | 0.50 – 0.78 | ~200 ms/batch |

El modelo seleccionado ofrece el mejor balance entre calidad semántica en español y recursos requeridos.

---

### 5. Limitaciones

| Limitación | Descripción | Posible mejora |
|---|---|---|
| **Dataset acotado** | Solo cubre JavaScript básico/intermedio. Preguntas fuera del temario activan el LLM sin contexto RAG relevante | Ampliar el dataset con más temas y niveles |
| **Chunking por caracteres** | Puede cortar a mitad de una oración. Un splitter semántico por oraciones sería más preciso | Usar `nltk.sent_tokenize` o `spaCy` para splits en límites de oración |
| **LLM local limitado** | Gemma 3 4B puede generar respuestas inconsistentes en preguntas complejas | Conectar a un modelo mayor (GPT-4o, Claude) vía API cuando se requiera más calidad |
| **Web Speech API** | Solo funciona en Chrome y Edge. Safari y Firefox no lo soportan | Integrar Whisper (OpenAI) para transcripción universal |
| **Sin HTTPS** | Las cookies de sesión y el WebSocket no están cifrados. Solo apto para desarrollo local | Desplegar detrás de nginx con certificado TLS |
| **Repoblado manual** | El índice ChromaDB no se actualiza automáticamente al insertar nuevas Q&A en MySQL | Agregar un trigger MySQL o un endpoint de actualización incremental |
| **Métricas sin ground truth** | Las 3 métricas son proxy automáticos. No hay evaluación humana de si la respuesta fue realmente buena | Añadir un botón de feedback ("útil / no útil") por mensaje y cruzarlo con las métricas RAG |
| **Contraseñas en texto plano** | La tabla `estudiantes` guarda contraseñas sin hash | Usar `bcrypt` antes de producción |
