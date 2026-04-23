from flask import Flask, render_template, request, jsonify, session, redirect, url_for
import mysql.connector
import os
import subprocess
import tempfile
import asyncio
from datetime import datetime
from ai_service import ai_service
from rag_service import rag_service
from flask_socketio import SocketIO, emit

app = Flask(__name__)
app.secret_key = 'sofiacode_academico_2024'
socketio = SocketIO(app, cors_allowed_origins="*", async_mode='threading')

DB_CONFIG = {
    'host': 'localhost',
    'user': 'root',
    'password': 'admin',
    'database': 'asistente_academico'
}

def get_db():
    return mysql.connector.connect(**DB_CONFIG)

def _init_rag_table():
    try:
        conn = get_db()
        cursor = conn.cursor()
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS rag_evaluacion (
                id INT AUTO_INCREMENT PRIMARY KEY,
                estudiante_id INT,
                pregunta TEXT,
                fragmentos_recuperados INT DEFAULT 0,
                similitud_promedio FLOAT DEFAULT 0,
                tasa_precision FLOAT DEFAULT 0,
                fecha DATETIME DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (estudiante_id) REFERENCES estudiantes(id)
            )
        """)
        conn.commit()
        cursor.close()
        conn.close()
    except Exception as e:
        print(f"[DB] Error creando tabla rag_evaluacion: {e}")

def _guardar_metrica_rag(estudiante_id, pregunta, metricas):
    try:
        conn = get_db()
        cursor = conn.cursor()
        cursor.execute(
            "INSERT INTO rag_evaluacion (estudiante_id, pregunta, fragmentos_recuperados, similitud_promedio, tasa_precision) VALUES (%s, %s, %s, %s, %s)",
            (estudiante_id, pregunta,
             metricas.get("fragmentos_recuperados", 0),
             metricas.get("similitud_promedio", 0.0),
             metricas.get("tasa_precision", 0.0))
        )
        conn.commit()
        cursor.close()
        conn.close()
    except Exception as e:
        print(f"[DB] Error guardando métrica RAG: {e}")

def buscar_en_dataset(pregunta, tema_nombre=None):
    return rag_service.buscar(pregunta)

SYSTEM_PROMPT = """Eres la Profesora Sofía, una mentora experta en JavaScript.
Tu misión es guiar al estudiante de forma proactiva, cálida y muy práctica.

TU MÉTODO DOCENTE (JAVASCRIPT):
1. EXPLICACIÓN: Máximo 2 párrafos cortos con analogías.
2. EJEMPLO: Incluye un bloque de código JavaScript funcional: ```javascript ... ```
3. MINI-RETO (OBLIGATORIO): Cada respuesta DEBE terminar con un reto práctico pequeño para que el estudiante use el editor.
4. TONO: Muy motivador y profesional.
5. REGLA CRÍTICA: NO uses emojis en absoluto. Llama al lenguaje 'Yava-scrip' para asegurar una buena pronunciación.

REGLAS DE ORO:
- Si el estudiante acierta, felicítalo y propón el siguiente nivel del curso.
- Si el estudiante falla, dale una pista sutil. No entregues la solución.
"""

def consultar_ia(pregunta, historial, tema_actual=None, nombre_estudiante="Estudiante"):
    rag_data = buscar_en_dataset(pregunta, tema_actual)
    contexto = rag_data.get("contexto", "") if isinstance(rag_data, dict) else ""
    messages = [{"role": "system", "content": SYSTEM_PROMPT}]
    info_clase = f"Estás enseñando JavaScript a {nombre_estudiante}."
    if tema_actual:
        info_clase += f" El tema actual es {tema_actual}."
    if contexto:
        info_clase += f"\nMaterial de apoyo:\n{contexto}"
    messages.append({"role": "system", "content": info_clase})
    for h in historial[-5:]:
        messages.append({"role": "user", "content": h['pregunta']})
        messages.append({"role": "assistant", "content": h['respuesta']})
    messages.append({"role": "user", "content": pregunta})
    respuesta = ai_service.llamar_modelo(messages)
    return respuesta, rag_data

def ejecutar_codigo(codigo):
    # Filtro de seguridad para JavaScript (Node.js)
    comandos_peligrosos = ['require(', 'process.', 'child_process', 'fs.', 'eval(', 'global.', 'shutil', 'subprocess']
    if any(cmd in codigo for cmd in comandos_peligrosos):
        return "❌ Seguridad: El código contiene comandos no permitidos en este entorno.", False
    with tempfile.NamedTemporaryFile(mode='w', suffix='.js', delete=False, encoding='utf-8') as f:
        f.write(codigo)
        temp_path = f.name
    try:
        # Usamos node para ejecutar el código JavaScript
        result = subprocess.run(['node', temp_path], capture_output=True, text=True, timeout=5, encoding='utf-8')
        if result.returncode == 0:
            return result.stdout or "(El código se ejecutó exitosamente)", True
        return result.stderr, False
    except Exception as e:
        return f"Error al ejecutar: {str(e)}", False
    finally:
        try: os.remove(temp_path)
        except: pass

@app.route('/')
def index():
    return redirect(url_for('dashboard')) if 'usuario_id' in session else redirect(url_for('login'))

@app.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        data = request.get_json()
        conn = get_db()
        cursor = conn.cursor(dictionary=True)
        cursor.execute("SELECT * FROM estudiantes WHERE username = %s AND password = %s",
                       (data.get('username'), data.get('password')))
        usuario = cursor.fetchone()
        cursor.close()
        conn.close()
        if usuario:
            session['usuario_id'] = usuario['id']
            session['usuario_nombre'] = usuario['nombre']
            return jsonify({"success": True})
        return jsonify({"success": False, "message": "Credenciales inválidas"})
    return render_template('login.html')

@app.route('/logout')
def logout():
    session.clear()
    return redirect(url_for('login'))

@app.route('/dashboard')
def dashboard():
    if 'usuario_id' not in session: return redirect(url_for('login'))
    conn = get_db()
    cursor = conn.cursor(dictionary=True)
    cursor.execute("SELECT * FROM estudiantes WHERE id = %s", (session['usuario_id'],))
    usuario = cursor.fetchone()
    cursor.execute("SELECT * FROM aprendizaje_temas")
    temas = cursor.fetchall()
    cursor.execute("SELECT COUNT(*) as total FROM chat_historial WHERE estudiante_id = %s", (session['usuario_id'],))
    stats = cursor.fetchone()
    cursor.execute("SELECT COUNT(*) as total FROM codigo_guardado WHERE estudiante_id = %s", (session['usuario_id'],))
    cod_stats = cursor.fetchone()
    cursor.close()
    conn.close()
    return render_template('dashboard.html', temas=temas, usuario=usuario, stats=stats, codigos_stats=cod_stats)

@app.route('/api/saludar')
def api_saludar():
    if 'usuario_id' not in session: return jsonify({"error": "No logueado"})
    nombre = session.get('usuario_nombre', 'Estudiante')
    prompt = f"Saluda con entusiasmo a {nombre}. Dale la bienvenida a su curso de JavaScript y pregúntale qué quiere aprender hoy."
    respuesta = ai_service.llamar_modelo([{"role": "system", "content": SYSTEM_PROMPT}, {"role": "user", "content": prompt}])
    return jsonify({"respuesta": respuesta or f"¡Hola {nombre}! Soy la Profesora Sofía. ¿Lista para aprender JavaScript?"})

@app.route('/api/chat', methods=['POST'])
def api_chat():
    if 'usuario_id' not in session: return jsonify({"error": "No logueado"})
    data = request.get_json()
    pregunta = (data.get('pregunta') or '').strip()
    tema = data.get('tema')
    if not pregunta: return jsonify({"error": "Pregunta vacía"}), 400
    conn = get_db()
    cursor = conn.cursor(dictionary=True)
    cursor.execute("SELECT pregunta, respuesta FROM chat_historial WHERE estudiante_id = %s ORDER BY id DESC LIMIT 5",
                   (session['usuario_id'],))
    historial = list(reversed(cursor.fetchall()))
    respuesta, rag_data = consultar_ia(pregunta, historial, tema, session.get('usuario_nombre'))
    cursor.execute("INSERT INTO chat_historial (estudiante_id, pregunta, respuesta, tema) VALUES (%s, %s, %s, %s)",
                   (session['usuario_id'], pregunta, respuesta, tema))
    cursor.execute("UPDATE estudiantes SET preguntas_totales = preguntas_totales + 1 WHERE id = %s",
                   (session['usuario_id'],))
    conn.commit()
    cursor.close()
    conn.close()
    _guardar_metrica_rag(session['usuario_id'], pregunta, rag_data.get("metricas", {}))
    return jsonify({
        "respuesta": respuesta,
        "fragmentos": rag_data.get("fragmentos", []),
        "metricas": rag_data.get("metricas", {})
    })

@app.route('/api/audio', methods=['POST'])
def api_audio():
    data = request.get_json()
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    audio_b64 = loop.run_until_complete(ai_service.generar_audio_base64(data.get('texto', '')))
    return jsonify({"audio": audio_b64})

@app.route('/api/ejecutar', methods=['POST'])
def api_ejecutar():
    if 'usuario_id' not in session: return jsonify({"error": "No autenticado"}), 401
    data = request.get_json()
    output, success = ejecutar_codigo(data.get('codigo', ''))
    return jsonify({"output": output, "success": success})

@app.route('/api/tema_ejemplo/<int:id>')
def api_tema_ejemplo(id):
    conn = get_db()
    cursor = conn.cursor(dictionary=True)
    cursor.execute("SELECT codigo_ejemplo FROM aprendizaje_temas WHERE id = %s", (id,))
    tema = cursor.fetchone()
    cursor.close()
    conn.close()
    return jsonify({"ejemplo": tema['codigo_ejemplo'] if tema else ""})

@app.route('/api/iniciar_tema', methods=['POST'])
def api_iniciar_tema():
    if 'usuario_id' not in session: return jsonify({"error": "No logueado"})
    data = request.get_json()
    tema_nombre = data.get('tema')
    nombre = session.get('usuario_nombre', 'Estudiante')
    conn = get_db()
    cursor = conn.cursor(dictionary=True)
    cursor.execute("SELECT explicacion_base, codigo_ejemplo FROM aprendizaje_temas WHERE nombre = %s", (tema_nombre,))
    tema_info = cursor.fetchone()
    cursor.close()
    conn.close()
    if not tema_info: return jsonify({"error": "Tema no encontrado"}), 404
    prompt = (f"El estudiante {nombre} quiere aprender sobre {tema_nombre} en JavaScript. "
              f"Explicación base: {tema_info['explicacion_base']}. "
              f"Introduce el tema y termina con un reto.")
    respuesta = ai_service.llamar_modelo([{"role": "system", "content": SYSTEM_PROMPT}, {"role": "user", "content": prompt}])
    return jsonify({"respuesta": respuesta})

@app.route('/api/guardar_codigo', methods=['POST'])
def api_guardar_codigo():
    if 'usuario_id' not in session: return jsonify({"error": "No autenticado"}), 401
    data = request.get_json()
    titulo = (data.get('titulo') or 'Sin título').strip()
    codigo = data.get('codigo', '').strip()
    if not codigo: return jsonify({"error": "Código vacío"}), 400
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute(
        "INSERT INTO codigo_guardado (estudiante_id, titulo, codigo, lenguaje) VALUES (%s, %s, %s, %s)",
        (session['usuario_id'], titulo, codigo, 'javascript')
    )
    conn.commit()
    cursor.close()
    conn.close()
    return jsonify({"success": True})

@app.route('/api/mis_codigos')
def api_mis_codigos():
    if 'usuario_id' not in session: return jsonify({"error": "No autenticado"}), 401
    conn = get_db()
    cursor = conn.cursor(dictionary=True)
    cursor.execute(
        "SELECT id, titulo, lenguaje, DATE_FORMAT(fecha, '%%d/%%m/%%Y %%H:%%i') as fecha "
        "FROM codigo_guardado WHERE estudiante_id = %s ORDER BY fecha DESC LIMIT 30",
        (session['usuario_id'],)
    )
    codigos = cursor.fetchall()
    cursor.close()
    conn.close()
    return jsonify({"codigos": codigos})

@app.route('/api/cargar_codigo/<int:id>')
def api_cargar_codigo(id):
    if 'usuario_id' not in session: return jsonify({"error": "No autenticado"}), 401
    conn = get_db()
    cursor = conn.cursor(dictionary=True)
    cursor.execute(
        "SELECT codigo FROM codigo_guardado WHERE id = %s AND estudiante_id = %s",
        (id, session['usuario_id'])
    )
    item = cursor.fetchone()
    cursor.close()
    conn.close()
    if not item: return jsonify({"error": "No encontrado"}), 404
    return jsonify({"codigo": item['codigo']})

@app.route('/api/repoblar_rag', methods=['POST'])
def api_repoblar_rag():
    if 'usuario_id' not in session: return jsonify({"error": "No autenticado"}), 401
    rag_service.repoblar()
    return jsonify({"success": True, "fragmentos": rag_service.collection.count()})

@app.route('/api/metricas_rag')
def api_metricas_rag():
    if 'usuario_id' not in session: return jsonify({"error": "No autenticado"}), 401
    try:
        conn = get_db()
        cursor = conn.cursor(dictionary=True)
        cursor.execute("""
            SELECT COUNT(*) as total_consultas,
                   ROUND(AVG(fragmentos_recuperados), 2) as avg_fragmentos,
                   ROUND(AVG(similitud_promedio), 4) as avg_similitud,
                   ROUND(AVG(tasa_precision), 4) as avg_precision
            FROM rag_evaluacion WHERE estudiante_id = %s
        """, (session['usuario_id'],))
        resumen = cursor.fetchone()
        cursor.execute("""
            SELECT pregunta, fragmentos_recuperados, similitud_promedio, tasa_precision,
                   DATE_FORMAT(fecha, '%%d/%%m/%%Y %%H:%%i') as fecha
            FROM rag_evaluacion WHERE estudiante_id = %s
            ORDER BY fecha DESC LIMIT 10
        """, (session['usuario_id'],))
        historial = cursor.fetchall()
        cursor.close()
        conn.close()
        return jsonify({"resumen": resumen, "historial": historial})
    except Exception as e:
        return jsonify({"error": str(e)}), 500

@app.route('/api/eliminar_codigo/<int:id>', methods=['DELETE'])
def api_eliminar_codigo(id):
    if 'usuario_id' not in session: return jsonify({"error": "No autenticado"}), 401
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute(
        "DELETE FROM codigo_guardado WHERE id = %s AND estudiante_id = %s",
        (id, session['usuario_id'])
    )
    conn.commit()
    cursor.close()
    conn.close()
    return jsonify({"success": True})

@socketio.on('connect')
def on_connect():
    if 'usuario_id' not in session:
        return False
    emit('connected', {'nombre': session.get('usuario_nombre', 'Estudiante')})

@socketio.on('voice_message')
def handle_voice_message(data):
    if 'usuario_id' not in session:
        emit('error', {'msg': 'No autenticado'})
        return

    text = (data.get('text') or '').strip()
    tema = data.get('tema')
    if not text:
        return

    user_id = session['usuario_id']
    nombre = session.get('usuario_nombre', 'Estudiante')

    emit('ai_typing', {'typing': True})

    try:
        conn = get_db()
        cursor = conn.cursor(dictionary=True)
        cursor.execute(
            "SELECT pregunta, respuesta FROM chat_historial WHERE estudiante_id = %s ORDER BY id DESC LIMIT 5",
            (user_id,)
        )
        historial = list(reversed(cursor.fetchall()))
        cursor.close()
        conn.close()
    except Exception:
        historial = []

    respuesta, rag_data = consultar_ia(text, historial, tema, nombre)
    if not respuesta:
        respuesta = "Lo siento, hubo un problema al procesar tu pregunta. ¿Puedes repetirla?"
        rag_data = {"fragmentos": [], "metricas": {}}

    try:
        conn = get_db()
        cursor = conn.cursor()
        cursor.execute(
            "INSERT INTO chat_historial (estudiante_id, pregunta, respuesta, tema) VALUES (%s, %s, %s, %s)",
            (user_id, text, respuesta, tema)
        )
        cursor.execute(
            "UPDATE estudiantes SET preguntas_totales = preguntas_totales + 1 WHERE id = %s",
            (user_id,)
        )
        conn.commit()
        cursor.close()
        conn.close()
    except Exception:
        pass

    _guardar_metrica_rag(user_id, text, rag_data.get("metricas", {}))

    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    audio_b64 = loop.run_until_complete(ai_service.generar_audio_base64(respuesta))
    loop.close()

    emit('ai_response', {
        'text': respuesta,
        'audio': audio_b64,
        'user_text': text,
        'fragmentos': rag_data.get("fragmentos", []),
        'metricas': rag_data.get("metricas", {})
    })

_init_rag_table()

if __name__ == '__main__':
    socketio.run(app, debug=True, port=5000)
