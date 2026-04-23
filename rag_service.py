import chromadb
from sentence_transformers import SentenceTransformer
import mysql.connector

DB_CONFIG = {
    'host': 'localhost',
    'user': 'root',
    'password': 'admin',
    'database': 'asistente_academico'
}

CHUNK_SIZE       = 300   # caracteres máximos por chunk
CHUNK_OVERLAP    = 50    # solapamiento entre chunks consecutivos
SIMILARITY_THRESHOLD = 0.35
TOP_K            = 4


# ── Chunking ──────────────────────────────────────────────────────────────────
def _chunk_text(texto: str, fuente_id: str, metadata_base: dict) -> list:
    """
    Divide un texto en chunks con solapamiento.
    Textos cortos (≤ CHUNK_SIZE) se devuelven como un único chunk.
    """
    texto = texto.strip()
    if len(texto) <= CHUNK_SIZE:
        return [{"text": texto,
                 "id":   f"{fuente_id}_c0",
                 "meta": {**metadata_base, "chunk_index": 0, "total_chunks": 1}}]

    chunks = []
    start, idx = 0, 0
    while start < len(texto):
        end   = start + CHUNK_SIZE
        chunk = texto[start:end].strip()
        if chunk:
            chunks.append({
                "text": chunk,
                "id":   f"{fuente_id}_c{idx}",
                "meta": {**metadata_base, "chunk_index": idx}
            })
        start += CHUNK_SIZE - CHUNK_OVERLAP
        idx   += 1

    # añadir total_chunks a cada meta
    for c in chunks:
        c["meta"]["total_chunks"] = len(chunks)

    return chunks


# ── Servicio RAG ──────────────────────────────────────────────────────────────
class RAGService:
    def __init__(self):
        print("[RAG] Cargando modelo de embeddings...")
        self.model = SentenceTransformer('paraphrase-multilingual-MiniLM-L12-v2')

        self.client = chromadb.PersistentClient(path="./chroma_db")
        self.collection = self.client.get_or_create_collection(
            name="dataset_js",
            metadata={"hnsw:space": "cosine"}
        )

        if self.collection.count() == 0:
            print("[RAG] Base vectorial vacía — ejecutando pipeline completo...")
            self._pipeline()
        else:
            print(f"[RAG] Listo. {self.collection.count()} chunks indexados.")

    # ── Pipeline: ingesta → chunking → embeddings → indexación ───────────────
    def _pipeline(self):
        try:
            conn   = mysql.connector.connect(**DB_CONFIG)
            cursor = conn.cursor(dictionary=True)

            # 1. INGESTA desde MySQL
            cursor.execute("""
                SELECT d.id, d.pregunta_frecuente, d.respuesta_maestra,
                       t.nombre AS tema
                FROM aprendizaje_dataset d
                JOIN aprendizaje_temas t ON d.tema_id = t.id
            """)
            qa_rows = cursor.fetchall()

            cursor.execute("SELECT id, nombre, explicacion_base FROM aprendizaje_temas")
            temas = cursor.fetchall()

            cursor.close()
            conn.close()

            all_chunks = []

            # 2. CHUNKING de pares Q&A
            for row in qa_rows:
                texto = f"{row['pregunta_frecuente']}. {row['respuesta_maestra']}"
                meta  = {
                    "pregunta": row['pregunta_frecuente'],
                    "respuesta": row['respuesta_maestra'],
                    "tema": row['tema'],
                    "fuente": f"Q&A — {row['tema']}",
                    "tipo": "qa"
                }
                all_chunks.extend(_chunk_text(texto, f"qa_{row['id']}", meta))

            # 2. CHUNKING de explicaciones de temas
            for t in temas:
                texto = f"{t['nombre']}. {t['explicacion_base']}"
                meta  = {
                    "pregunta": t['nombre'],
                    "respuesta": t['explicacion_base'],
                    "tema": t['nombre'],
                    "fuente": f"Tema — {t['nombre']}",
                    "tipo": "tema"
                }
                all_chunks.extend(_chunk_text(texto, f"tema_{t['id']}", meta))

            print(f"[RAG] {len(all_chunks)} chunks generados.")

            documents = [c["text"]  for c in all_chunks]
            metadatas = [c["meta"]  for c in all_chunks]
            ids       = [c["id"]    for c in all_chunks]

            # 3. EMBEDDINGS
            print("[RAG] Generando embeddings...")
            embeddings = self.model.encode(documents, show_progress_bar=True)

            # 4. INDEXACIÓN en ChromaDB
            self.collection.add(
                embeddings=embeddings.tolist(),
                documents=documents,
                metadatas=metadatas,
                ids=ids
            )
            print(f"[RAG] Pipeline completo. {len(all_chunks)} chunks indexados.")

        except Exception as e:
            print(f"[RAG] Error en pipeline: {e}")

    # ── Búsqueda semántica con métricas ───────────────────────────────────────
    def buscar(self, pregunta: str) -> dict:
        """
        Retorna un dict con:
          - contexto    : string para inyectar al prompt
          - fragmentos  : lista [{pregunta, respuesta, tema, fuente, similitud}]
          - metricas    : {fragmentos_recuperados, similitud_promedio, tasa_precision}
        """
        vacio = {
            "contexto": "",
            "fragmentos": [],
            "metricas": {
                "fragmentos_recuperados": 0,
                "similitud_promedio": 0.0,
                "tasa_precision": 0.0
            }
        }

        try:
            total = self.collection.count()
            if total == 0:
                return vacio

            # Embedding de la pregunta
            embedding = self.model.encode([pregunta])

            results = self.collection.query(
                query_embeddings=embedding.tolist(),
                n_results=min(TOP_K, total),
                include=["metadatas", "distances", "documents"]
            )

            if not results["metadatas"] or not results["metadatas"][0]:
                return vacio

            fragmentos_validos = []
            todas_similitudes  = []
            contexto = ""

            for meta, distancia in zip(results["metadatas"][0],
                                       results["distances"][0]):
                similitud = round(1 - distancia, 4)
                todas_similitudes.append(similitud)

                if similitud >= SIMILARITY_THRESHOLD:
                    fragmentos_validos.append({
                        "pregunta":  meta.get("pregunta", ""),
                        "respuesta": meta.get("respuesta", ""),
                        "tema":      meta.get("tema", ""),
                        "fuente":    meta.get("fuente", "Dataset"),
                        "tipo":      meta.get("tipo", "qa"),
                        "similitud": similitud
                    })
                    contexto += (
                        f"\nPregunta relacionada: \"{meta['pregunta']}\"\n"
                        f"Respuesta de referencia: {meta['respuesta']}\n"
                    )

            # ── 3 Métricas de evaluación ──────────────────────────────────
            n = len(fragmentos_validos)
            metricas = {
                # Métrica 1: cuántos fragmentos superaron el umbral
                "fragmentos_recuperados": n,
                # Métrica 2: similitud promedio de los top-k candidatos
                "similitud_promedio": round(
                    sum(todas_similitudes) / len(todas_similitudes), 4
                ) if todas_similitudes else 0.0,
                # Métrica 3: proporción de candidatos que pasaron el umbral
                "tasa_precision": round(n / TOP_K, 4)
            }

            return {
                "contexto":   contexto,
                "fragmentos": fragmentos_validos,
                "metricas":   metricas
            }

        except Exception as e:
            print(f"[RAG] Error en búsqueda: {e}")
            return vacio

    # ── Reconstrucción manual ─────────────────────────────────────────────────
    def repoblar(self):
        try:
            self.client.delete_collection("dataset_js")
            self.collection = self.client.get_or_create_collection(
                name="dataset_js",
                metadata={"hnsw:space": "cosine"}
            )
            self._pipeline()
        except Exception as e:
            print(f"[RAG] Error al repoblar: {e}")


rag_service = RAGService()
